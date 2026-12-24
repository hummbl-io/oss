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

"""Regression tests for eal and attest hardening."""

from __future__ import annotations

import pytest
from hummbl_governance.attest import ALLOWLIST, Attest
from hummbl_governance.eal import (
    _read_optional_score,
    canonical_json_bytes,
    normalize_validation_contract,
)


@pytest.mark.parametrize("bad_score", [float("nan"), float("inf"), float("-inf"), 10**400, True])
def test_eal_read_optional_score_rejects_nonfinite_overflow_and_bool(bad_score):
    with pytest.raises(ValueError, match="invalid score"):
        _read_optional_score(bad_score, "score")


def test_eal_normalize_contract_rejects_bool_epoch():
    with pytest.raises(ValueError, match="invalid epoch"):
        normalize_validation_contract(
            {
                "contract_id": "c1",
                "contract_hash": "abc",
                "epoch": True,
                "action_space": ["read"],
            }
        )


def test_eal_canonical_json_bytes_rejects_nan():
    with pytest.raises(ValueError):
        canonical_json_bytes({"score": float("nan")})


@pytest.mark.parametrize("bad_timeout", [0, -5, True, False, 1.5])
def test_attest_rejects_invalid_timeout(bad_timeout):
    with pytest.raises(ValueError, match="challenge_timeout_seconds"):
        Attest(challenge_timeout_seconds=bad_timeout)


def test_attest_generates_unique_cryptographic_nonces():
    att = Attest()
    r1 = att.verify("srv", ALLOWLIST, allowed_tools=["a"], declared_tools=["a"])
    r2 = att.verify("srv", ALLOWLIST, allowed_tools=["a"], declared_tools=["a"])
    assert r1.nonce != r2.nonce
    assert len(r1.nonce) == 32


def test_attest_rejects_bare_string_tool_lists():
    att = Attest()
    with pytest.raises(TypeError, match="bare string"):
        att.verify("srv", ALLOWLIST, allowed_tools="base120_get")  # type: ignore[arg-type]
