# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for CostGovernor.try_spend: ask before the money moves."""

import subprocess
import sys
import threading

import pytest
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
