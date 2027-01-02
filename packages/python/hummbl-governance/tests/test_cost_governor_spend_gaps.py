# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Ways past the daily cap, or ways to lose money, found by attacking CostGovernor."""

import sqlite3
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone

import pytest
from hummbl_governance import cost_governor
from hummbl_governance.cost_governor import CostGovernor


def _gov(path=":memory:", **kw):
    return CostGovernor(path, soft_cap=10.0, hard_cap=10.0, **kw)


def _set_clock(monkeypatch, moment):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz)

    monkeypatch.setattr(cost_governor, "datetime", Clock)


class _LooksPositive(int):
    def __lt__(self, other):
        return False

    def __float__(self):
        return -1000.0

    def __int__(self):
        return -1000


@pytest.mark.parametrize("field", ["cost", "tokens_in", "tokens_out"])
def test_a_number_that_converts_to_negative_is_rejected(field):
    gov = _gov()
    values = {"tokens_in": 1, "tokens_out": 1, "cost": 1.0, field: _LooksPositive(1)}
    with pytest.raises(ValueError, match=field):
        gov.record_usage("p", "m", **values)
    assert gov.count() == 0
    assert not gov.try_spend(10.01, "over the cap")


def test_settings_that_convert_to_negative_are_rejected():
    for name in ("soft_cap", "hard_cap", "retention_days"):
        with pytest.raises(ValueError, match=name):
            CostGovernor(":memory:", **{name: _LooksPositive(1)})


@pytest.mark.parametrize("ahead", [timedelta(0), timedelta(days=1), timedelta(days=400)])
def test_cleanup_never_returns_todays_budget(ahead):
    gov = _gov()
    assert gov.try_spend(10.0, "all of it")
    assert gov.cleanup(before=datetime.now(timezone.utc) + ahead) == 0
    assert not gov.try_spend(0.01, "more")


def test_cleanup_then_clock_set_back_across_midnight(monkeypatch):
    gov = _gov(retention_days=0)
    midnight = datetime(2027, 1, 2, tzinfo=timezone.utc)
    _set_clock(monkeypatch, midnight - timedelta(seconds=1))
    assert gov.try_spend(10.0, "before midnight")
    _set_clock(monkeypatch, midnight + timedelta(seconds=1))
    assert gov.cleanup() == 0
    _set_clock(monkeypatch, midnight - timedelta(seconds=1))
    assert not gov.try_spend(0.01, "again")


@pytest.mark.parametrize("day", [date.min, date.max])
def test_cap_holds_on_the_first_and_last_day_there_is(monkeypatch, day):
    _set_clock(monkeypatch, datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc))
    gov = _gov()
    assert gov.try_spend(10.0, "all of it")
    assert not gov.try_spend(0.01, "more")


def test_failed_alert_does_not_hide_that_usage_was_recorded(caplog):
    def broken(status):
        raise RuntimeError("pager is down")

    gov = _gov(on_budget_alert=broken)
    record = gov.record_usage("p", "m", 1, 1, 9.0)
    assert record.record_id in caplog.text and "pager is down" in caplog.text
    assert gov.count() == 1


def test_interrupted_alert_gives_the_money_back():
    def interrupted(status):
        raise KeyboardInterrupt

    gov = _gov(on_budget_alert=interrupted)
    with pytest.raises(KeyboardInterrupt):
        gov.try_spend(9.0, "room")
    assert gov.get_daily_spend() == 0


def test_interrupt_survives_when_the_money_cannot_go_back(monkeypatch, caplog):
    def interrupted(status):
        raise KeyboardInterrupt

    def locked(record_id):
        raise sqlite3.OperationalError("database is locked")

    gov = _gov(on_budget_alert=interrupted)
    monkeypatch.setattr(gov, "release_spend", locked)
    with pytest.raises(KeyboardInterrupt):
        gov.try_spend(9.0, "room")
    with gov._conn() as conn:
        record_id = conn.execute("SELECT record_id FROM usage").fetchone()[0]
    assert record_id in caplog.text and "database is locked" in caplog.text


class _TwoDays(datetime):
    """Says one day and prints another."""

    def astimezone(self, tz=None):
        return self

    def date(self):
        return date(2000, 1, 1)


def test_a_custom_datetime_cannot_hide_a_cost_from_today():
    now = datetime.now(timezone.utc)
    fake = _TwoDays.fromisoformat(now.isoformat())
    gov = _gov()
    gov.record_usage("p", "m", 1, 1, 10.0, timestamp=fake)
    assert gov.get_daily_spend(now.date()) == 10.0
    assert not gov.try_spend(0.01, "more")


@pytest.mark.parametrize("days", [10**8, 10**12])
def test_cleanup_with_a_very_long_retention_deletes_nothing(days):
    gov = _gov(retention_days=days)
    gov.record_usage("p", "m", 1, 1, 1.0, timestamp=datetime(1999, 1, 1))
    assert gov.cleanup() == 0
    assert gov.count() == 1


def test_cleanup_on_the_first_day_there_is(monkeypatch):
    _set_clock(monkeypatch, datetime(1, 1, 1, 12, tzinfo=timezone.utc))
    gov = _gov()
    assert gov.try_spend(10.0, "all of it")
    assert gov.cleanup() == 0
    assert gov.cleanup(before=datetime(2027, 1, 1)) == 0


def test_reports_survive_very_large_token_counts():
    gov = _gov()
    now = datetime.now(timezone.utc)
    for _ in range(2):
        gov.record_usage("p", "m", 2**62, 2**62, 1.0, timestamp=now)
    hour = timedelta(hours=1)
    assert gov.get_spend_by_provider("p", now - hour, now + hour)["total_tokens_in"] == 2**63
    assert gov.get_spend_by_model(now - hour, now + hour)[0]["total_tokens_out"] == 2**63


def _only_readable_at_first(monkeypatch, path, failures):
    """Open the file read-only for the first connections, as Windows can."""
    real, opened = sqlite3.connect, []

    def connect(target, **options):
        opened.append(target)
        if len(opened) <= failures:
            return real(f"{path.as_uri()}?mode=ro", uri=True, **options)
        return real(target, **options)

    monkeypatch.setattr(cost_governor.sqlite3, "connect", connect)
    return opened


def test_a_briefly_read_only_file_is_tried_again(monkeypatch, tmp_path):
    gov = _gov(tmp_path / "spend.db")
    opened = _only_readable_at_first(monkeypatch, tmp_path / "spend.db", 3)
    assert gov.try_spend(10.0, "room")
    assert len(opened) == 4
    assert not gov.try_spend(0.01, "more")


def test_a_new_file_that_is_briefly_read_only_is_tried_again(monkeypatch, tmp_path):
    path = tmp_path / "new.db"
    path.touch()
    opened = _only_readable_at_first(monkeypatch, path, 3)
    gov = _gov(path)
    assert len(opened) == 4
    assert gov.try_spend(10.0, "room")


def test_a_read_only_file_fails_in_the_end_and_approves_nothing(monkeypatch, tmp_path):
    gov = _gov(tmp_path / "spend.db")
    monkeypatch.setattr(cost_governor, "_READ_ONLY_RETRY_SECONDS", 0.2)
    with monkeypatch.context() as patch:
        _only_readable_at_first(patch, tmp_path / "spend.db", 10_000)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            gov.try_spend(10.0, "room")
    assert gov.get_daily_spend() == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file sharing")
def test_a_windows_reader_that_blocks_writing_for_a_moment(tmp_path):
    import ctypes

    path = tmp_path / "spend.db"
    gov = _gov(path)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW(str(path), 0x80000000, 1, None, 3, 0, None)
    assert handle != ctypes.c_void_p(-1).value
    timer = threading.Timer(0.5, kernel32.CloseHandle, [ctypes.c_void_p(handle)])
    started = time.monotonic()
    timer.start()
    assert gov.try_spend(10.0, "room")
    timer.join()
    assert time.monotonic() - started >= 0.3
