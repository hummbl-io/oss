# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression tests for coordination_bus and external_monitor hardening."""

from __future__ import annotations

import pytest
from hummbl_governance.coordination_bus import generate_secret, verify_message
from hummbl_governance.external_monitor import ExternalMonitor, TraceEvent, Verdict


@pytest.mark.parametrize("bad_n", [0, -1, True, False, 1.5])
def test_generate_secret_rejects_invalid_nbytes(bad_n):
    with pytest.raises(ValueError, match="nbytes"):
        generate_secret(bad_n)


def test_verify_message_fails_closed_on_non_ascii_and_non_string_signature():
    assert verify_message("hello", "sig-\u00e9", "secret") is False
    assert verify_message("hello", "", "secret") is False
    assert verify_message("hello", None, "secret") is False  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_seq", [float("nan"), True, False, "42", 1.5])
def test_external_monitor_rejects_non_int_sequence_ids(bad_seq):
    mon = ExternalMonitor()
    mon.ingest(TraceEvent("2026-12-04T00:00:00Z", "RECEIPT_CREATED", "a1", {"sequence_id": 1}))
    mon.ingest(TraceEvent("2026-12-04T00:00:01Z", "RECEIPT_CREATED", "a1", {"sequence_id": bad_seq}))
    assert mon.check_temporal_property("monotonic_sequence") == Verdict.VIOLATED
    assert mon.check_temporal_property("no_receipt_gaps") == Verdict.VIOLATED


def test_external_monitor_rejects_empty_authority_scope_or_expiry():
    mon = ExternalMonitor()
    mon.ingest(
        TraceEvent(
            "2026-12-04T00:00:00Z",
            "AUTHORITY_EXERCISED",
            "a1",
            {"scope": None, "expiry": ""},
        )
    )
    assert mon.check_temporal_property("authority_always_scoped") == Verdict.VIOLATED
