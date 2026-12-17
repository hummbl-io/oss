"""Tests for cross-process WAL runtime state: circuits, quotas, single-flight cache, miss staging."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from hummbl_bib.state import RuntimeStateStore


def test_shared_circuit_breaker_and_daily_quotas(tmp_path: Path) -> None:
    state = RuntimeStateStore(tmp_path / "state.sqlite")
    assert not state.is_circuit_open("crossref")

    state.record_provider_failure("crossref", "http_503", failure_threshold=2, cooldown_seconds=30.0, now=100.0)
    assert not state.is_circuit_open("crossref", now=101.0)
    st = state.record_provider_failure("crossref", "http_503", failure_threshold=2, cooldown_seconds=30.0, now=102.0)
    assert st == "OPEN"
    assert state.is_circuit_open("crossref", now=110.0)
    # Cooldown elapsed -> half-open allowed
    assert not state.is_circuit_open("crossref", now=135.0)

    state.record_provider_success("crossref")
    assert not state.is_circuit_open("crossref", now=136.0)

    # Quotas
    assert state.check_and_consume_quota("openalex", daily_request_limit=2, daily_credit_limit=0.002, credits=0.001, utc_day="2026-12-16")
    assert state.check_and_consume_quota("openalex", daily_request_limit=2, daily_credit_limit=0.002, credits=0.001, utc_day="2026-12-16")
    assert not state.check_and_consume_quota("openalex", daily_request_limit=2, daily_credit_limit=0.002, credits=0.001, utc_day="2026-12-16")


def test_single_flight_coalescing_stale_takeover_and_no_5xx_poisoning(tmp_path: Path) -> None:
    state = RuntimeStateStore(tmp_path / "state.sqlite")
    calls = 0

    def _slow_fetch():
        nonlocal calls
        calls += 1
        time.sleep(0.15)
        return (200, {"title": "Coalesced"})

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: state.single_flight_fetch("k1", _slow_fetch), range(6)))

    assert calls == 1
    assert all(r[0] == 200 and r[1]["title"] == "Coalesced" for r in results)

    # 503 response must NOT poison cache
    s1, _, c1 = state.single_flight_fetch("err_key", lambda: (503, {"error": "down"}))
    assert s1 == 503 and c1 is False
    s2, p2, c2 = state.single_flight_fetch("err_key", lambda: (200, {"ok": True}))
    assert s2 == 200 and p2 == {"ok": True} and c2 is False

    # Stale crashed lease takeover
    conn = state._connect()
    conn.execute("BEGIN IMMEDIATE;")
    conn.execute(
        "INSERT INTO inflight_leases(cache_key, owner_pid, started_at, expires_at) VALUES ('stale_k', 999999, 1.0, 2.0);"
    )
    conn.execute("COMMIT;")
    conn.close()

    s3, p3, _ = state.single_flight_fetch("stale_k", lambda: (200, {"recovered": True}))
    assert s3 == 200 and p3 == {"recovered": True}


def test_abstract_free_miss_staging_and_promotion_thresholds(tmp_path: Path) -> None:
    state = RuntimeStateStore(tmp_path / "state.sqlite", max_miss_rows=5)

    # Single session non-gap miss -> NOT exported when min_sessions=2
    state.record_miss("doi:10.1000/one", "10.1000/one", "Paper One", "Venue A", 2025, "openalex", session_id="s1")
    assert state.export_misses(min_sessions=2) == []

    # Second distinct session -> exported
    state.record_miss("doi:10.1000/one", "10.1000/one", "Paper One", "Venue A", 2025, "openalex", session_id="s2")
    # Single session research_brief_gap -> exported
    state.record_miss(
        "doi:10.1000/gap",
        "10.1000/gap",
        "Gap Paper",
        "Venue B",
        2026,
        "crossref",
        session_id="s1",
        research_brief_gap=True,
        operator_tag="IN12",
    )

    exported = state.export_misses(min_sessions=2)
    keys = [e.normalized_key for e in exported]
    assert keys == ["doi:10.1000/gap", "doi:10.1000/one"]
    # Verify strictly abstract-free schema
    assert "abstract" not in exported[0].to_dict()
