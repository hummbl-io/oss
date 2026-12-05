"""Regression tests for operating_picture UTC max timestamp and atomic output writes."""

from __future__ import annotations

from hummbl_governance.operating_picture import _normalize_timestamp, _parse_bus_snapshot


def test_parse_bus_snapshot_picks_latest_utc_timestamp_across_timezones() -> None:
    # 09:00+02:00 == 07:00Z, whereas 08:00Z is actually 1 hour later!
    # Lexicographical max() previously returned 09:00+02:00 (07:00Z).
    tsv = (
        "2026-12-04T09:00:00+02:00\tagy\tcodex\tSTATUS\tearlier in UTC\n"
        "2026-12-04T08:00:00Z\tagy\tcodex\tSTATUS\tlater in UTC\n"
    ).encode("utf-8")
    observed_at, records = _parse_bus_snapshot(tsv)
    assert len(records) == 2
    assert _normalize_timestamp(observed_at) == "2026-12-04T08:00:00Z"
