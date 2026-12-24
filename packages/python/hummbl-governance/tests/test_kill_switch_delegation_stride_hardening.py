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

"""Regression tests for KillSwitch, DelegationTokenManager, and StrideMapper hardening."""

from __future__ import annotations

import pytest
from hummbl_governance.delegation import DelegationTokenManager
from hummbl_governance.kill_switch import KillSwitch, KillSwitchMode
from hummbl_governance.stride_mapper import Interaction, RiskLevel, StrideCategory, StrideMapper


def test_kill_switch_honors_explicit_empty_critical_tasks_and_rejects_bare_str() -> None:
    ks = KillSwitch(critical_tasks=frozenset())
    ks.engage(KillSwitchMode.HALT_NONCRITICAL, reason="halt", triggered_by="op")
    # Default critical task must NOT be exempted when critical_tasks=frozenset()
    assert ks.check_task_allowed("safety_monitoring")["allowed"] is False

    with pytest.raises(TypeError, match="critical_tasks"):
        KillSwitch(critical_tasks="audit_logging")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_secret", [b"", "string-secret", 123])
def test_delegation_manager_rejects_empty_or_non_bytes_secret(bad_secret) -> None:
    with pytest.raises(ValueError, match="non-empty bytes"):
        DelegationTokenManager(secret=bad_secret)  # type: ignore[arg-type]


def test_stride_mapper_normalizes_action_case_and_requires_exact_true_flags() -> None:
    mapper = StrideMapper()
    interaction = Interaction(
        source="agent-a",
        target="db",
        action="  WRITE  ",
        trust_boundary=True,
        authenticated="false",  # type: ignore[arg-type]
        has_audit_trail="false",  # type: ignore[arg-type]
        has_delegation_token="false",  # type: ignore[arg-type]
        has_rate_limit="false",  # type: ignore[arg-type]
    )
    findings = mapper.analyze_interaction(interaction)
    cats = {f.category: f.risk_level for f in findings}
    assert cats[StrideCategory.SPOOFING] == RiskLevel.HIGH
    assert cats[StrideCategory.TAMPERING] == RiskLevel.HIGH
    assert cats[StrideCategory.REPUDIATION] == RiskLevel.MEDIUM
    assert cats[StrideCategory.INFORMATION_DISCLOSURE] == RiskLevel.MEDIUM
    assert cats[StrideCategory.DENIAL_OF_SERVICE] == RiskLevel.HIGH
    assert cats[StrideCategory.ELEVATION_OF_PRIVILEGE] == RiskLevel.CRITICAL
