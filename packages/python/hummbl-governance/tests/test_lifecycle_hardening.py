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

"""Regression tests for GovernanceLifecycle invalid cost fail-closed handling."""

from __future__ import annotations

import pytest
from hummbl_governance.cost_governor import CostGovernor
from hummbl_governance.lifecycle import GovernanceLifecycle


@pytest.mark.parametrize(
    "bad_cost",
    [-0.01, -10.0, float("nan"), float("inf"), float("-inf"), True, False, 10**400, "1.0"],
)
def test_authorize_denies_invalid_cost_even_when_budget_exhausted(bad_cost):
    cg = CostGovernor(":memory:", soft_cap=1.0, hard_cap=2.0)
    cg.record_usage("openai", "gpt-4", 100, 50, 3.0)
    lifecycle = GovernanceLifecycle(cost_governor=cg)

    decision = lifecycle.authorize("worker-1", "llm", "invoke", cost=bad_cost)
    assert decision.allowed is False
    assert decision.reason == "cost_governor:INVALID_COST"
    assert decision.checks["budget_error"] == "invalid_cost"


def test_authorize_denies_invalid_cost_without_cost_governor():
    lifecycle = GovernanceLifecycle()
    decision = lifecycle.authorize("worker-1", "llm", "invoke", cost=-1.0)
    assert decision.allowed is False
    assert decision.reason == "cost_governor:INVALID_COST"
