"""Hardening regression tests for AuditLog retention, HMAC, prefix, and async index."""

from __future__ import annotations

import gzip
import hmac
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import pytest

from hummbl_governance._types import AuditEntry
from hummbl_governance.audit_log import (
    E_AUDIT_IMMUTABLE,
    E_AUDIT_INCOMPLETE,
    E_AUDIT_SIGNATURE_INVALID,
    AuditLog,
)


def test_file_prefix_blocks_path_traversal(tmp_path: Path) -> None:
    for bad in ("../escape", "a/b", "a\\b", ".hidden", "-flag", ""):
        with pytest.raises(ValueError, match="Invalid file_prefix"):
            AuditLog(base_dir=tmp_path, file_prefix=bad)


def test_enforce_retention_handles_hyphenated_prefix_and_gz_files(tmp_path: Path) -> None:
    log = AuditLog(
        base_dir=tmp_path,
        retention_days=30,
        file_prefix="my-service-audit",
        require_signature=False,
    )
    old_plain = tmp_path / "my-service-audit-2020-01-01.jsonl"
    old_plain.write_text("", encoding="utf-8")
    old_gz = tmp_path / "my-service-audit-2020-01-02.jsonl.gz"
    with gzip.open(old_gz, "wt", encoding="utf-8") as fh:
        fh.write("")
    fresh = tmp_path / "my-service-audit-2099-01-01.jsonl"
    fresh.write_text("", encoding="utf-8")

    deleted = log.enforce_retention()
    assert deleted == 2
    assert not old_plain.exists()
    assert not old_gz.exists()
    assert fresh.exists()


def test_non_ascii_signature_rejected_cleanly_without_type_error(tmp_path: Path) -> None:
    log = AuditLog(base_dir=tmp_path, hmac_key=b"test-secret")
    ok, err = log.append(
        intent_id="i1",
        task_id="t1",
        tuple_type="SYSTEM",
        tuple_data={"k": "v"},
        signature="\u00e9-non-ascii",
    )
    assert ok is False
    assert err == E_AUDIT_SIGNATURE_INVALID

    entry = AuditEntry(
        timestamp="2026-12-04T00:00:00Z",
        entry_id="e1",
        intent_id="i1",
        task_id="t1",
        tuple_type="SYSTEM",
        tuple_data={"k": "v"},
        signature="\u00e9-non-ascii",
    )
    assert log.verify_entry(entry) is False


def test_async_flush_updates_entry_index(tmp_path: Path) -> None:
    log = AuditLog(base_dir=tmp_path, enable_async=True, require_signature=False)
    # Prime the lazy index before appending
    assert log.query_by_entry_id("nonexistent") is None

    ok, err = log.append(
        intent_id="i1",
        task_id="t1",
        tuple_type="SYSTEM",
        tuple_data={"k": "v"},
    )
    assert ok is True and err is None
    log.close()

    entries = list(log.query_by_intent("i1"))
    assert len(entries) == 1
    assert log.query_by_entry_id(entries[0].entry_id) is not None


def test_auto_sign_persists_verifiable_entry_across_restart(tmp_path: Path) -> None:
    key = b"audit-log-hmac-key-32-bytes-long"
    with AuditLog(base_dir=tmp_path, hmac_key=key) as log:
        assert log.has_hmac_key is True
        ok, err = log.append(
            intent_id="intent-auto",
            task_id="task-1",
            tuple_type="EVIDENCE",
            tuple_data={"event_type": "test.auto"},
            auto_sign=True,
        )
        assert ok is True
        assert err is None

    # Reload in a fresh AuditLog instance (simulating process restart)
    with AuditLog(base_dir=tmp_path, hmac_key=key) as reloaded:
        entries = list(reloaded.query_by_intent("intent-auto"))
        assert len(entries) == 1
        assert reloaded.verify_entry(entries[0]) is True


def test_auto_sign_without_hmac_key_fails_closed(tmp_path: Path) -> None:
    with AuditLog(base_dir=tmp_path) as log:
        assert log.has_hmac_key is False
        ok, err = log.append(
            intent_id="intent-nokey",
            task_id="task-1",
            tuple_type="EVIDENCE",
            tuple_data={"event_type": "test.nokey"},
            auto_sign=True,
        )
        assert ok is False
        assert err == E_AUDIT_IMMUTABLE


def test_presigned_entry_with_explicit_id_and_timestamp_accepted(tmp_path: Path) -> None:
    key = b"presign-key-32-bytes-long-000000"
    entry = AuditEntry(
        timestamp="2026-12-28T20:00:00Z",
        entry_id="custom-entry-001",
        intent_id="intent-pre",
        task_id="task-pre",
        tuple_type="CONTRACT",
        tuple_data={"scope": "test"},
    )
    sig = hmac.new(key, AuditLog.canonical_bytes(entry), sha256).hexdigest()

    with AuditLog(base_dir=tmp_path, hmac_key=key) as log:
        ok, err = log.append(
            intent_id=entry.intent_id,
            task_id=entry.task_id,
            tuple_type=entry.tuple_type,
            tuple_data=entry.tuple_data,
            signature=sig,
            entry_id=entry.entry_id,
            timestamp=entry.timestamp,
        )
        assert ok is True
        assert err is None
        saved = log.query_by_entry_id("custom-entry-001")
        assert saved is not None
        assert log.verify_entry(saved) is True


def test_auto_sign_without_key_fails_closed_even_when_require_signature_false(
    tmp_path: Path,
) -> None:
    with AuditLog(base_dir=tmp_path, require_signature=False) as log:
        ok, err = log.append(
            intent_id="intent-nokey-2",
            task_id="task-1",
            tuple_type="EVIDENCE",
            tuple_data={"k": "v"},
            auto_sign=True,
        )
        assert ok is False
        assert err == E_AUDIT_IMMUTABLE


def test_noncanonical_or_empty_caller_timestamp_rejected(tmp_path: Path) -> None:
    with AuditLog(base_dir=tmp_path, require_signature=False) as log:
        for bad_ts in ("", "2026-12-28T20:00:00+00:00", "2026-13-99T00:00:00Z", "not-a-date"):
            ok, err = log.append(
                intent_id="intent-ts",
                task_id="task-1",
                tuple_type="SYSTEM",
                tuple_data={"k": "v"},
                timestamp=bad_ts,
            )
            assert ok is False, f"expected rejection for {bad_ts!r}"
            assert err == E_AUDIT_INCOMPLETE


def test_duplicate_caller_entry_id_rejected_persisted_and_buffered(
    tmp_path: Path,
) -> None:
    # Persisted duplicate
    with AuditLog(base_dir=tmp_path, require_signature=False) as log:
        ok1, err1 = log.append(
            intent_id="i1",
            task_id="t1",
            tuple_type="EVIDENCE",
            tuple_data={"v": 1},
            entry_id="dup-id-1",
        )
        assert ok1 is True and err1 is None

        ok2, err2 = log.append(
            intent_id="i1",
            task_id="t1",
            tuple_type="CONTRACT",
            tuple_data={"v": 2},
            entry_id="dup-id-1",
        )
        assert ok2 is False and err2 == E_AUDIT_IMMUTABLE
        assert log.query_by_entry_id("dup-id-1").tuple_type == "EVIDENCE"

    # Buffered (unflushed async) duplicate
    async_dir = tmp_path / "async"
    with AuditLog(base_dir=async_dir, enable_async=True, require_signature=False) as alog:
        ok3, err3 = alog.append(
            intent_id="i2",
            task_id="t2",
            tuple_type="EVIDENCE",
            tuple_data={"v": 1},
            entry_id="dup-async-1",
        )
        assert ok3 is True and err3 is None

        ok4, err4 = alog.append(
            intent_id="i2",
            task_id="t2",
            tuple_type="CONTRACT",
            tuple_data={"v": 2},
            entry_id="dup-async-1",
        )
        assert ok4 is False and err4 == E_AUDIT_IMMUTABLE


def test_async_auto_sign_snapshots_tuple_data_before_flush(tmp_path: Path) -> None:
    key = b"snapshot-key-32-bytes-long-00000"
    payload: dict[str, object] = {"nested": {"status": "original"}}
    with AuditLog(base_dir=tmp_path, hmac_key=key, enable_async=True) as log:
        ok, err = log.append(
            intent_id="intent-snap",
            task_id="task-snap",
            tuple_type="EVIDENCE",
            tuple_data=payload,
            auto_sign=True,
        )
        assert ok is True and err is None
        # Mutate caller dict after append() but before flush/close()
        payload["nested"]["status"] = "mutated"  # type: ignore[index]

    with AuditLog(base_dir=tmp_path, hmac_key=key) as reloaded:
        entries = list(reloaded.query_by_intent("intent-snap"))
        assert len(entries) == 1
        assert entries[0].tuple_data == {"nested": {"status": "original"}}
        assert reloaded.verify_entry(entries[0]) is True


@pytest.mark.parametrize("enable_async", [False, True])
def test_query_by_intent_since_compares_utc_instants_after_reopen(
    tmp_path: Path, enable_async: bool
) -> None:
    signing_bytes = b"timestamp-query-hmac-32-bytes-00"
    same_second_specs = [
        ("e-z", "2026-12-29T12:00:00Z"),
        ("e-000", "2026-12-29T12:00:00.000Z"),
        ("e-1", "2026-12-29T12:00:00.1Z"),
        ("e-100000", "2026-12-29T12:00:00.100000Z"),
        ("e-500", "2026-12-29T12:00:00.500Z"),
        ("e-750000", "2026-12-29T12:00:00.750000Z"),
    ]
    window_specs = [
        ("e-before", "2026-12-29T11:59:59.999999Z"),
        *same_second_specs,
        ("e-after", "2026-12-29T12:00:01Z"),
    ]

    with AuditLog(
        base_dir=tmp_path,
        hmac_key=signing_bytes,
        enable_async=enable_async,
    ) as log:
        # Six exact same-second entries (mixing pre-signed and auto-signed).
        for idx, (eid, ts) in enumerate(same_second_specs):
            if idx % 2 == 0:
                candidate = AuditEntry(
                    timestamp=ts,
                    entry_id=eid,
                    intent_id="intent-six",
                    task_id="task-1",
                    tuple_type="EVIDENCE",
                    tuple_data={"idx": idx},
                )
                digest = hmac.new(
                    signing_bytes, AuditLog.canonical_bytes(candidate), sha256
                ).hexdigest()
                ok, err = log.append(
                    intent_id=candidate.intent_id,
                    task_id=candidate.task_id,
                    tuple_type=candidate.tuple_type,
                    tuple_data=candidate.tuple_data,
                    signature=digest,
                    entry_id=eid,
                    timestamp=ts,
                )
            else:
                ok, err = log.append(
                    intent_id="intent-six",
                    task_id="task-1",
                    tuple_type="EVIDENCE",
                    tuple_data={"idx": idx},
                    auto_sign=True,
                    entry_id=eid,
                    timestamp=ts,
                )
            assert ok is True and err is None

        # Full window including immediately preceding and following timestamps.
        for idx, (eid, ts) in enumerate(window_specs):
            ok, err = log.append(
                intent_id="intent-window",
                task_id="task-2",
                tuple_type="EVIDENCE",
                tuple_data={"idx": idx},
                auto_sign=True,
                entry_id=f"w-{eid}",
                timestamp=ts,
            )
            assert ok is True and err is None

    # Reopen from disk in a fresh AuditLog instance (simulating restart).
    with AuditLog(base_dir=tmp_path, hmac_key=signing_bytes) as reloaded:
        reloaded_six = list(reloaded.query_by_intent("intent-six"))
        assert len(reloaded_six) == 6
        assert {e.entry_id: e.timestamp for e in reloaded_six} == dict(same_second_specs)
        for entry in reloaded_six:
            assert reloaded.verify_entry(entry) is True

        # Exact regression cases: Z returns all 6; .500Z returns only .500Z and .750000Z.
        since_z = list(
            reloaded.query_by_intent("intent-six", since="2026-12-29T12:00:00Z")
        )
        assert {e.entry_id for e in since_z} == {eid for eid, _ in same_second_specs}

        since_half = list(
            reloaded.query_by_intent("intent-six", since="2026-12-29T12:00:00.500Z")
        )
        assert {e.entry_id for e in since_half} == {"e-500", "e-750000"}

        # Cross-check every inclusive boundary (plus offset equivalents) against datetime oracle.
        boundaries = [
            "2026-12-29T11:59:59.999999Z",
            "2026-12-29T12:00:00Z",
            "2026-12-29T12:00:00.000Z",
            "2026-12-29T12:00:00.1Z",
            "2026-12-29T12:00:00.100000Z",
            "2026-12-29T12:00:00.500Z",
            "2026-12-29T12:00:00.750000Z",
            "2026-12-29T12:00:01Z",
            "2026-12-29T12:00:00.500+00:00",
            "2026-12-29T14:00:00.500+02:00",
            "2026-12-29T07:00:00.500-05:00",
        ]
        for boundary in boundaries:
            boundary_dt = datetime.fromisoformat(boundary)
            expected_ids = {
                f"w-{eid}"
                for eid, ts in window_specs
                if datetime.fromisoformat(ts) >= boundary_dt
            }
            actual_entries = list(
                reloaded.query_by_intent("intent-window", since=boundary)
            )
            assert {e.entry_id for e in actual_entries} == expected_ids, (
                f"mismatch for enable_async={enable_async}, since={boundary!r}"
            )
            for entry in actual_entries:
                assert reloaded.verify_entry(entry) is True


def test_query_by_intent_since_submicrosecond_and_date_compat(tmp_path: Path) -> None:
    signing_bytes = b"submicro-query-hmac-32-bytes-000"
    specs = [
        ("e-prev-day", "2026-12-28T23:59:59.999999Z"),
        ("e-ns-000", "2026-12-29T12:00:00.123456000Z"),
        ("e-ns-500", "2026-12-29T12:00:00.123456500Z"),
        ("e-ns-789", "2026-12-29T12:00:00.123456789Z"),
    ]
    with AuditLog(base_dir=tmp_path, hmac_key=signing_bytes) as log:
        for eid, ts in specs:
            ok, err = log.append(
                intent_id="intent-submicro",
                task_id="task-1",
                tuple_type="EVIDENCE",
                tuple_data={"id": eid},
                auto_sign=True,
                entry_id=eid,
                timestamp=ts,
            )
            assert ok is True and err is None

    with AuditLog(base_dir=tmp_path, hmac_key=signing_bytes) as reloaded:
        # Sub-microsecond ordering is exact (no truncation at 6 digits).
        ns_hits = list(
            reloaded.query_by_intent(
                "intent-submicro", since="2026-12-29T12:00:00.123456500Z"
            )
        )
        assert {e.entry_id for e in ns_hits} == {"e-ns-500", "e-ns-789"}

        # Date-only, naive UTC, and legacy non-ISO prefix filters remain compatible.
        day_hits = list(reloaded.query_by_intent("intent-submicro", since="2026-12-29"))
        assert {e.entry_id for e in day_hits} == {"e-ns-000", "e-ns-500", "e-ns-789"}

        naive_hits = list(
            reloaded.query_by_intent("intent-submicro", since="2026-12-29T12:00:00")
        )
        assert {e.entry_id for e in naive_hits} == {"e-ns-000", "e-ns-500", "e-ns-789"}

        prefix_hits = list(reloaded.query_by_intent("intent-submicro", since="2026-12"))
        assert len(prefix_hits) == 4
        for entry in prefix_hits:
            assert reloaded.verify_entry(entry) is True
