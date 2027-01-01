# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for CostGovernor.try_spend: ask before the money moves."""

import sqlite3
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone

import pytest
from hummbl_governance import cost_governor
from hummbl_governance.cost_governor import CostGovernor


def _gov(path=":memory:", cap=50.0, **kw):
    return CostGovernor(path, soft_cap=cap or 50.0, hard_cap=cap, **kw)


def test_room_is_booked_and_catering_is_refused():
    gov = _gov()
    room = gov.try_spend(40.0, "room")
    catering = gov.try_spend(400.0, "catering")
    assert room.allowed and room.record_id
    assert not catering.allowed and catering.record_id is None
    assert catering.current_spend == 40.0
    assert "440.00, over the daily hard cap of 50.00" in catering.rationale
    assert gov.get_daily_spend() == 40.0
    assert gov.count() == 1


def test_denied_decision_is_falsy():
    gov = _gov()
    paid = []
    if gov.try_spend(400.0, "catering"):
        paid.append("catering")
    if gov.try_spend(40.0, "room"):
        paid.append("room")
    assert paid == ["room"]


def test_exact_fit_is_allowed_then_nothing_more():
    gov = _gov()
    assert gov.try_spend(50.0, "all of it")
    assert not gov.try_spend(0.01, "one cent more")


def test_float_noise_does_not_refuse_an_exact_fit():
    gov = _gov(cap=0.3)
    assert all(gov.try_spend(0.1, "tenth") for _ in range(3))
    assert not gov.try_spend(0.1, "a fourth")


def test_recorded_usage_counts_against_the_same_cap():
    gov = _gov()
    gov.record_usage("provider", "model", 1, 1, 45.0)
    assert not gov.try_spend(10.0, "room")
    assert gov.try_spend(5.0, "room")


def test_zero_cap_refuses_everything_and_no_cap_refuses_nothing():
    assert not CostGovernor(":memory:", hard_cap=0).try_spend(0.01, "x")
    decision = _gov(cap=None).try_spend(1_000_000.0, "x")
    assert decision and decision.rationale == "No hard cap is set"


@pytest.mark.parametrize("amount", [0, 0.0, -1, float("nan"), float("inf"), True, "40", None])
def test_bad_amounts_are_rejected_and_not_recorded(amount):
    gov = _gov()
    with pytest.raises(ValueError):
        gov.try_spend(amount, "room")
    assert gov.count() == 0


@pytest.mark.parametrize("purpose", ["", "   ", None])
def test_purpose_is_required(purpose):
    with pytest.raises(ValueError):
        _gov().try_spend(1.0, purpose)


def test_unserializable_meta_leaves_the_governor_usable():
    gov = _gov()
    with pytest.raises(TypeError):
        gov.try_spend(1.0, "room", meta={"bad": object()})
    assert gov.try_spend(50.0, "room", meta={"order": 7})


def test_release_returns_the_money_once():
    gov = _gov()
    decision = gov.try_spend(40.0, "room")
    assert gov.release_spend(decision.record_id) is True
    assert gov.release_spend(decision.record_id) is False
    assert gov.get_daily_spend() == 0
    assert gov.try_spend(50.0, "another room")


def test_release_never_touches_recorded_usage():
    gov = _gov()
    usage = gov.record_usage("provider", "model", 1, 1, 45.0)
    assert gov.release_spend(usage.record_id) is False
    assert gov.release_spend(None) is False
    assert gov.get_daily_spend() == 45.0


def test_alert_fires_for_an_allowed_spend_near_the_cap():
    alerts = []
    gov = _gov(on_budget_alert=alerts.append)
    gov.try_spend(10.0, "small")
    assert alerts == []
    gov.try_spend(35.0, "large")
    assert [a.decision for a in alerts] == ["WARN"]


class _HalfPastMidnight(datetime):
    """A fixed clock: 00:30 UTC on 30 December."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 30, 0, 30, tzinfo=timezone.utc).astimezone(tz)


@pytest.mark.parametrize("offset", [-11, -5, 0, 2, 14])
def test_usage_counts_toward_the_utc_day_in_any_timezone(monkeypatch, offset):
    monkeypatch.setattr(cost_governor, "datetime", _HalfPastMidnight)
    gov = CostGovernor(":memory:", soft_cap=8, hard_cap=10)
    instant = datetime(2026, 12, 30, 0, 30, tzinfo=timezone.utc)
    local = instant.astimezone(timezone(timedelta(hours=offset)))
    record = gov.record_usage("p", "m", 1, 1, 9.0, timestamp=local)
    assert record.timestamp == "2026-12-30T00:30:00Z"
    assert gov.count(start=local, end=local) == 1
    assert gov.get_spend_by_provider("p", local, local)["request_count"] == 1
    assert not gov.try_spend(2.0, "room")
    assert gov.try_spend(1.0, "room")


def test_yesterday_in_utc_does_not_count_today(monkeypatch):
    monkeypatch.setattr(cost_governor, "datetime", _HalfPastMidnight)
    gov = CostGovernor(":memory:", soft_cap=8, hard_cap=10)
    # 30 December 01:00 at UTC+2 is still 29 December in UTC.
    local = datetime(2026, 12, 30, 1, 0, tzinfo=timezone(timedelta(hours=2)))
    gov.record_usage("p", "m", 1, 1, 9.0, timestamp=local)
    assert gov.try_spend(10.0, "room")


def test_timestamp_without_timezone_is_taken_as_utc(monkeypatch):
    monkeypatch.setattr(cost_governor, "datetime", _HalfPastMidnight)
    gov = CostGovernor(":memory:", soft_cap=8, hard_cap=10)
    record = gov.record_usage("p", "m", 1, 1, 9.0, timestamp=datetime(2026, 12, 30, 0, 30))
    assert record.timestamp == "2026-12-30T00:30:00Z"
    assert not gov.try_spend(2.0, "room")


NOON = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
HALF_A_SECOND = timedelta(milliseconds=500)


def _seen(gov, start, end):
    """What each query finds between two moments. They must agree."""
    by_model = gov.get_spend_by_model(start, end)
    counts = {
        gov.count(start, end),
        gov.get_spend_by_provider("p", start, end)["request_count"],
        by_model[0]["request_count"] if by_model else 0,
    }
    assert len(counts) == 1, counts
    return counts.pop()


def test_a_fraction_of_a_second_keeps_its_place():
    gov = _gov()
    gov.record_usage("p", "m", 1, 1, 1.0, timestamp=NOON + HALF_A_SECOND)
    assert _seen(gov, NOON, NOON + timedelta(seconds=1)) == 1
    assert _seen(gov, NOON - timedelta(seconds=1), NOON) == 0
    assert gov.cleanup(before=NOON) == 0
    assert gov.cleanup(before=NOON + HALF_A_SECOND) == 0
    assert gov.cleanup(before=NOON + timedelta(seconds=1)) == 1


@pytest.mark.parametrize(
    "stored",
    ["2026-12-30T07:00:00-05:00", "2026-12-31T02:00:00+14:00", "2026-12-30T12:00:00"],
)
def test_rows_from_earlier_versions_keep_their_place(tmp_path, stored):
    path = tmp_path / "usage.db"
    record = _gov(path).record_usage("p", "m", 1, 1, 1.0, timestamp=NOON)
    with sqlite3.connect(path) as old:
        old.execute("UPDATE usage SET timestamp = ? WHERE record_id = ?", (stored, record.record_id))
    old.close()
    gov = _gov(path)
    hour = timedelta(hours=1)
    assert _seen(gov, NOON, NOON) == 1
    assert _seen(gov, NOON + hour, NOON + 2 * hour) == 0
    assert _seen(gov, NOON - 2 * hour, NOON - hour) == 0
    assert gov.cleanup(before=NOON) == 0
    assert gov.cleanup(before=NOON + hour) == 1


@pytest.mark.parametrize(
    ("stored", "filed", "counts"),
    [
        ("2026-12-29T19:30:00-05:00", "2026-12-29", True),
        ("2026-12-30T14:20:00+14:00", "2026-12-30", True),
        ("2026-12-30T01:00:00+02:00", "2026-12-30", False),
        ("2026-12-30T19:30:00-05:00", "2026-12-30", False),
        ("unreadable", "2026-12-30", True),
        ("unreadable", "2026-12-29", False),
    ],
)
def test_daily_total_places_earlier_rows_by_utc_day(monkeypatch, tmp_path, stored, filed, counts):
    monkeypatch.setattr(cost_governor, "datetime", _HalfPastMidnight)
    path = tmp_path / "usage.db"
    _gov(path).record_usage("p", "m", 1, 1, 9.0)
    with sqlite3.connect(path) as old:
        old.execute("UPDATE usage SET timestamp = ?, date = ?", (stored, filed))
    old.close()
    gov = CostGovernor(path, soft_cap=8, hard_cap=10)
    assert gov.get_daily_spend() == (9.0 if counts else 0.0)
    assert bool(gov.try_spend(2.0, "room")) is not counts


def test_a_timestamp_that_cannot_be_read_is_kept(tmp_path):
    path = tmp_path / "usage.db"
    _gov(path).record_usage("p", "m", 1, 1, 1.0, timestamp=NOON)
    with sqlite3.connect(path) as old:
        old.execute("UPDATE usage SET timestamp = 'yesterday'")
    old.close()
    gov = _gov(path)
    assert gov.cleanup(before=NOON + timedelta(days=400)) == 0
    assert gov.count() == 1


def test_failed_alert_still_returns_the_reservation(caplog):
    def broken(status):
        raise RuntimeError("pager is down")

    gov = CostGovernor(":memory:", soft_cap=8, hard_cap=10, on_budget_alert=broken)
    decision = gov.try_spend(9.0, "room")
    assert decision and decision.record_id
    assert decision.record_id in caplog.text and "pager is down" in caplog.text
    assert not gov.try_spend(2.0, "room")
    # The payment failed too: hand the money back and try again.
    assert gov.release_spend(decision.record_id)
    assert gov.try_spend(10.0, "room")


def test_failed_usage_write_does_not_block_later_spends():
    gov = _gov()
    with pytest.raises(OverflowError):
        gov.record_usage("p", "m", 2**64, 0, 1.0)
    assert gov.try_spend(40.0, "room")
    assert gov.get_daily_spend() == 40.0


def test_failed_write_records_nothing_and_releases_the_lock(tmp_path):
    gov = _gov(tmp_path / "spend.db")
    with gov._conn() as conn:
        conn.execute(
            "CREATE TRIGGER refuse BEFORE INSERT ON usage "
            "BEGIN SELECT RAISE(ABORT, 'refused'); END"
        )
        conn.commit()
    with pytest.raises(Exception, match="refused"):
        gov.try_spend(40.0, "room")
    with gov._conn() as conn:
        conn.execute("DROP TRIGGER refuse")
        conn.commit()
    assert gov.get_daily_spend() == 0
    assert gov.try_spend(40.0, "room")


def test_threads_sharing_one_governor_cannot_overspend():
    gov = _gov()
    results = []
    start = threading.Barrier(20)

    def ask():
        start.wait()
        results.append(bool(gov.try_spend(10.0, "race")))

    threads = [threading.Thread(target=ask) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 5
    assert gov.get_daily_spend() == 50.0


def test_processes_sharing_a_file_cannot_overspend(tmp_path):
    db = tmp_path / "shared.db"
    gov = _gov(db, cap=200.0)
    code = (
        "import sys; from hummbl_governance.cost_governor import CostGovernor\n"
        "g = CostGovernor(sys.argv[1], soft_cap=200, hard_cap=200)\n"
        "print('ready', flush=True); sys.stdin.readline()\n"
        "print(sum(bool(g.try_spend(1.0, 'race')) for _ in range(100)))\n"
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", code, str(db)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    for p in procs:
        assert p.stdout.readline().strip() == "ready"
    for p in procs:
        p.stdin.write("\n")
        p.stdin.flush()
    allowed = [int(p.communicate(timeout=60)[0]) for p in procs]
    assert [p.returncode for p in procs] == [0] * 4
    assert sum(allowed) == 200
    assert gov.get_daily_spend() == 200.0


def test_to_dict():
    decision = _gov().try_spend(400.0, "catering")
    assert decision.to_dict() == {
        "allowed": False,
        "amount": 400.0,
        "current_spend": 0.0,
        "hard_cap": 50.0,
        "currency": "USD",
        "rationale": decision.rationale,
        "record_id": None,
    }
