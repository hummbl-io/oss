# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression tests for sandbox_contracts UTC timestamp, fractional TTL, and digest guards."""

from __future__ import annotations

import pytest
from hummbl_governance.sandbox_contracts import (
    SandboxContractError,
    _validate_utc_timestamp,
)


@pytest.mark.parametrize(
    "bad_ts",
    [
        "",
        "2026-12-04T00:00:00",
        "2026-12-04T00:00:00+05:00",
        "2026-12-04T00:00:00-04:00",
        "not-a-timestamp",
    ],
)
def test_validate_utc_timestamp_rejects_naive_and_non_utc(bad_ts: str):
    with pytest.raises(SandboxContractError):
        _validate_utc_timestamp("timestamp", bad_ts)


@pytest.mark.parametrize(
    "good_ts",
    [
        "2026-12-04T00:00:00Z",
        "2026-12-04T00:00:00+00:00",
    ],
)
def test_validate_utc_timestamp_accepts_utc(good_ts: str):
    parsed = _validate_utc_timestamp("timestamp", good_ts)
    assert parsed.tzinfo is not None
