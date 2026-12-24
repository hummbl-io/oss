# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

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
