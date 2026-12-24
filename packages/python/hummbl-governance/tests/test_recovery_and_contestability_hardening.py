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

"""Regression tests for K10 recovery_verifier and D6 contestability hardening."""

from __future__ import annotations

import pytest
from hummbl_governance.kernel.contestability import (
    validate_contest_evidence,
    validate_review_consistency,
)
from hummbl_governance.kernel.recovery_verifier import (
    validate_recovery_operator_approval,
    validate_root_cause,
)


def test_recovery_verifier_rejects_truthy_non_bool_and_blank_fix_description() -> None:
    with pytest.raises(ValueError, match="identified must be True"):
        validate_root_cause({"root_cause_analysis": {"identified": "false"}})
    with pytest.raises(ValueError, match="fix_description"):
        validate_root_cause(
            {
                "root_cause_analysis": {
                    "identified": True,
                    "fix_applied": True,
                    "fix_description": "   ",
                }
            }
        )
    with pytest.raises(ValueError, match="approved must be True"):
        validate_recovery_operator_approval(
            {"operator_approval": {"approved": "false", "approver_id": "op"}}
        )
    with pytest.raises(ValueError, match="dict"):
        validate_root_cause("bad")  # type: ignore[arg-type]


def test_contestability_rejects_blank_refs_blank_reviewer_and_invalid_outcome() -> None:
    with pytest.raises(ValueError, match="evidence_refs"):
        validate_contest_evidence(
            {
                "contest_reason": "Substantive reason",
                "contest_evidence": {"evidence_refs": ["   "]},
            }
        )
    with pytest.raises(ValueError, match="reviewer_id"):
        validate_review_consistency(
            {
                "contest_status": "upheld",
                "review": {"reviewer_id": "   ", "review_outcome": "upheld"},
            }
        )
    with pytest.raises(ValueError, match="review_outcome"):
        validate_review_consistency(
            {
                "contest_status": "overturned",
                "review": {"reviewer_id": "op-1", "review_outcome": "bogus"},
            }
        )
