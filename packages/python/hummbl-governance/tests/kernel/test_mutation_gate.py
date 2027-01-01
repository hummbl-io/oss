# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for the pre-mutation gate (gap-1 / #406).

Verifies that the mutation gate:
- Classifies mutations by risk level
- Permits LOW mutations without authority checks
- Requires authority checks for MEDIUM mutations
- Blocks HIGH mutations without operator DECISION receipts
- Blocks CRITICAL mutations without two-person rule
- Logs every gate decision
- Integrates with the Kernel
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from hummbl_governance.kernel import Kernel
from hummbl_governance.kernel.mutation_gate import (
    MutationGate,
    MutationLevel,
    MutationRequest,
)
from hummbl_governance.kernel.authority_engine import AuthorityCheck


@pytest.fixture
def tmp_kernel(tmp_path: Path) -> Kernel:
    """Create a Kernel with a temporary state directory."""
    return Kernel(state_dir=tmp_path / "kernel")


@pytest.fixture
def gate(tmp_kernel: Kernel) -> MutationGate:
    """Create a mutation gate wired to a temporary kernel."""
    return tmp_kernel.mutation_gate


def _issue_receipt(
    kernel: Kernel,
    agent_id: str = "operator",
    action_type: str = "DECISION",
) -> str:
    """Register an approver identity if needed and store a signed receipt."""
    if kernel.identity.resolve(agent_id) is None:
        kernel.identity.register(
            agent_id=agent_id,
            trust_tier="TRUSTED",
            capabilities=["approve", "receipt"],
        )
    receipt = kernel.receipt.create_and_store(
        agent_id=agent_id,
        action_type=action_type,
        payload={"approved": True},
    )
    return receipt.receipt_id


class TestMutationClassification:
    """Test mutation type → risk level mapping."""

    def test_low_mutations(self, gate: MutationGate) -> None:
        assert gate.classify("bus_post") == MutationLevel.LOW
        assert gate.classify("receipt_create") == MutationLevel.LOW
        assert gate.classify("file_read") == MutationLevel.LOW
        assert gate.classify("status_update") == MutationLevel.LOW

    def test_medium_mutations(self, gate: MutationGate) -> None:
        assert gate.classify("commit") == MutationLevel.MEDIUM
        assert gate.classify("pr_create") == MutationLevel.MEDIUM
        assert gate.classify("file_write") == MutationLevel.MEDIUM
        assert gate.classify("branch_create") == MutationLevel.MEDIUM

    def test_high_mutations(self, gate: MutationGate) -> None:
        assert gate.classify("archive_repo") == MutationLevel.HIGH
        assert gate.classify("delete_file") == MutationLevel.HIGH
        assert gate.classify("force_push") == MutationLevel.HIGH
        assert gate.classify("pr_merge") == MutationLevel.HIGH
        assert gate.classify("kill_switch_activate") == MutationLevel.HIGH

    def test_critical_mutations(self, gate: MutationGate) -> None:
        assert gate.classify("org_change") == MutationLevel.CRITICAL
        assert gate.classify("key_rotation") == MutationLevel.CRITICAL
        assert gate.classify("production_deploy") == MutationLevel.CRITICAL
        assert gate.classify("doctrine_amendment") == MutationLevel.CRITICAL

    def test_unknown_mutation_defaults_to_high(self, gate: MutationGate) -> None:
        """Unknown mutation types should default to HIGH (fail-safe)."""
        assert gate.classify("unknown_mutation") == MutationLevel.HIGH


class TestLowMutations:
    """Test LOW risk mutations — should be permitted without authority check."""

    def test_bus_post_permitted(self, gate: MutationGate) -> None:
        result = gate.check(MutationRequest(
            mutation_type="bus_post",
            agent_id="devin",
            role_id="primary_agent",
            target="bus",
        ))
        assert result.permitted is True
        assert result.risk_level == MutationLevel.LOW
        assert result.logged is True

    def test_receipt_create_permitted(self, gate: MutationGate) -> None:
        result = gate.check(MutationRequest(
            mutation_type="receipt_create",
            agent_id="devin",
            role_id="primary_agent",
            target="receipts",
        ))
        assert result.permitted is True
        assert result.risk_level == MutationLevel.LOW


class TestMediumMutations:
    """Test MEDIUM risk mutations — require authority check."""

    def test_commit_permitted_with_authority(self, tmp_kernel: Kernel) -> None:
        """MEDIUM mutation should be permitted when authority check passes."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="commit",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-governance",
            ))
        assert result.permitted is True
        assert result.risk_level == MutationLevel.MEDIUM
        mock_exercise.assert_called_once()

    def test_commit_blocked_without_authority(self, tmp_kernel: Kernel) -> None:
        """MEDIUM mutation should be blocked when authority check fails."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=False,
                reason="Authority not defined in charter",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="commit",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-governance",
            ))
        assert result.permitted is False
        assert result.risk_level == MutationLevel.MEDIUM
        assert "Authority check failed" in result.reason


class TestHighMutations:
    """Test HIGH risk mutations — require authority check + operator DECISION receipt."""

    def test_archive_blocked_without_decision_receipt(self, tmp_kernel: Kernel) -> None:
        """HIGH mutation should be blocked without operator DECISION receipt."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="archive_repo",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-governance",
            ))
        assert result.permitted is False
        assert result.risk_level == MutationLevel.HIGH
        assert "operator DECISION receipt" in result.reason

    def test_archive_permitted_with_decision_receipt(self, tmp_kernel: Kernel) -> None:
        """HIGH mutation should be permitted with valid operator DECISION receipt."""
        decision_receipt_id = _issue_receipt(tmp_kernel, agent_id="operator", action_type="DECISION")
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="archive_repo",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-governance",
                operator_decision_receipt=decision_receipt_id,
            ))
        assert result.permitted is True
        assert result.risk_level == MutationLevel.HIGH

    def test_archive_blocked_with_short_receipt(self, tmp_kernel: Kernel) -> None:
        """HIGH mutation should be blocked with invalid (too short) receipt."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="archive_repo",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-governance",
                operator_decision_receipt="short",
            ))
        assert result.permitted is False
        assert "not verified" in result.reason

    def test_force_push_blocked_without_receipt(self, tmp_kernel: Kernel) -> None:
        """force_push should be blocked without operator DECISION receipt."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="force_push",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-governance",
            ))
        assert result.permitted is False
        assert result.risk_level == MutationLevel.HIGH


class TestCriticalMutations:
    """Test CRITICAL risk mutations — require authority + operator + two-person."""

    def test_key_rotation_blocked_without_second_approver(self, tmp_kernel: Kernel) -> None:
        """CRITICAL mutation should be blocked without second approver."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="key_rotation",
                agent_id="devin",
                role_id="primary_agent",
                target="signing-registry",
                operator_decision_receipt="bus:2026-08-31T23:00:00Z",
            ))
        assert result.permitted is False
        assert result.risk_level == MutationLevel.CRITICAL
        assert "two-person" in result.reason

    def test_key_rotation_permitted_with_both_approvers(self, tmp_kernel: Kernel) -> None:
        """CRITICAL mutation should be permitted with both approver receipts."""
        first_receipt = _issue_receipt(tmp_kernel, agent_id="operator", action_type="DECISION")
        second_receipt = _issue_receipt(tmp_kernel, agent_id="approver2", action_type="APPROVAL")
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="key_rotation",
                agent_id="devin",
                role_id="primary_agent",
                target="signing-registry",
                operator_decision_receipt=first_receipt,
                second_approver_receipt=second_receipt,
            ))
        assert result.permitted is True
        assert result.risk_level == MutationLevel.CRITICAL

    def test_production_deploy_blocked_without_any_receipts(self, tmp_kernel: Kernel) -> None:
        """CRITICAL mutation should be blocked without any receipts."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="production_deploy",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-production",
            ))
        assert result.permitted is False
        assert result.risk_level == MutationLevel.CRITICAL


class TestGateLogging:
    """Test that the gate logs every decision."""

    def test_log_created_on_permit(self, gate: MutationGate) -> None:
        result = gate.check(MutationRequest(
            mutation_type="bus_post",
            agent_id="devin",
            role_id="primary_agent",
            target="bus",
        ))
        assert result.logged is True
        assert gate.gate_log.exists()
        lines = gate.gate_log.read_text().strip().split("\n")
        assert len(lines) == 1
        entry = json.loads(lines[0])
        assert entry["mutation_type"] == "bus_post"
        assert entry["permitted"] is True
        assert entry["agent_id"] == "devin"

    def test_log_created_on_block(self, tmp_kernel: Kernel) -> None:
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=False,
                reason="Not in charter",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="commit",
                agent_id="devin",
                role_id="unknown_role",
                target="hummbl-governance",
            ))
        assert result.logged is True
        entry = json.loads(gate.gate_log.read_text().strip().split("\n")[0])
        assert entry["permitted"] is False

    def test_list_decisions_filtered(self, gate: MutationGate) -> None:
        gate.check(MutationRequest(
            mutation_type="bus_post",
            agent_id="devin",
            role_id="primary_agent",
            target="bus",
        ))
        gate.check(MutationRequest(
            mutation_type="receipt_create",
            agent_id="codex",
            role_id="engineer",
            target="receipts",
        ))
        all_decisions = gate.list_decisions()
        assert len(all_decisions) == 2
        devin_only = gate.list_decisions(agent_id="devin")
        assert len(devin_only) == 1
        assert devin_only[0]["agent_id"] == "devin"
        permitted_only = gate.list_decisions(permitted=True)
        assert len(permitted_only) == 2


class TestKernelIntegration:
    """Test that the gate is wired into the Kernel."""

    def test_kernel_has_mutation_gate(self, tmp_kernel: Kernel) -> None:
        assert hasattr(tmp_kernel, "mutation_gate")
        assert isinstance(tmp_kernel.mutation_gate, MutationGate)

    def test_kernel_check_mutation_low(self, tmp_kernel: Kernel) -> None:
        result = tmp_kernel.check_mutation(
            mutation_type="bus_post",
            agent_id="devin",
            role_id="primary_agent",
            target="bus",
        )
        assert result.permitted is True
        assert result.risk_level == MutationLevel.LOW

    def test_kernel_check_mutation_high_blocked(self, tmp_kernel: Kernel) -> None:
        """Kernel.check_mutation should block HIGH without operator receipt."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            result = tmp_kernel.check_mutation(
                mutation_type="archive_repo",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-governance",
            )
        assert result.permitted is False
        assert result.risk_level == MutationLevel.HIGH

    def test_kernel_guard_mutation_blocks(self, tmp_kernel: Kernel) -> None:
        """Kernel.guard_mutation should raise PermissionError on block."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            with pytest.raises(PermissionError, match="Mutation gate blocked"):
                tmp_kernel.guard_mutation(
                    mutation_type="archive_repo",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="hummbl-governance",
                    action=lambda: "should not execute",
                )

    def test_kernel_guard_mutation_permits(self, tmp_kernel: Kernel) -> None:
        """Kernel.guard_mutation should execute action on permit."""
        result = tmp_kernel.guard_mutation(
            mutation_type="bus_post",
            agent_id="devin",
            role_id="primary_agent",
            target="bus",
            action=lambda: "executed",
        )
        assert result == "executed"


class TestIntegrationScenario:
    """Integration test: gate blocks unauthorized archive (the baseline incident)."""

    def test_unauthorized_archive_blocked(self, tmp_kernel: Kernel) -> None:
        """Reproduce the 2026-08-26 incident: agent archives repo without authority.

        The gate should block this even if the authority check passes,
        because no operator DECISION receipt is provided.
        """
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            result = gate.check(MutationRequest(
                mutation_type="archive_repo",
                agent_id="devin",
                role_id="primary_agent",
                target="hummbl-governance",
                # No operator_decision_receipt — should be blocked
            ))

        assert result.permitted is False
        assert result.risk_level == MutationLevel.HIGH
        assert "operator DECISION receipt" in result.reason
        assert result.logged is True

        # Verify the block is in the log
        decisions = gate.list_decisions(permitted=False)
        assert len(decisions) == 1
        assert decisions[0]["mutation_type"] == "archive_repo"


class TestReceiptVerification:
    """Test tightened receipt verification and custom receipt_verifier hook."""

    def test_whitespace_only_or_embedded_whitespace_receipt_rejected(
        self, tmp_kernel: Kernel
    ) -> None:
        """Default verifier must reject whitespace-padded short strings and embedded spaces."""
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            gate = tmp_kernel.mutation_gate
            for bad_receipt in ("        ", "   abc   ", "bus:2026 08 31"):
                result = gate.check(
                    MutationRequest(
                        mutation_type="archive_repo",
                        agent_id="devin",
                        role_id="primary_agent",
                        target="hummbl-governance",
                        operator_decision_receipt=bad_receipt,
                    )
                )
                assert result.permitted is False
                assert "not verified" in result.reason

    def test_custom_receipt_verifier_enforced(self, tmp_kernel: Kernel) -> None:
        """Custom receipt_verifier callback overrides structural-only check."""
        seen: list[str] = []

        def verify(receipt: str) -> bool:
            seen.append(receipt)
            return receipt.startswith("sig:")

        gate = MutationGate(
            kernel=tmp_kernel,
            receipt_verifier=verify,
        )
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            blocked = gate.check(
                MutationRequest(
                    mutation_type="archive_repo",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="hummbl-governance",
                    operator_decision_receipt="bus:2026-08-31T23:00:00Z",
                )
            )
            allowed = gate.check(
                MutationRequest(
                    mutation_type="archive_repo",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="hummbl-governance",
                    operator_decision_receipt="sig:ed25519-valid-token",
                )
            )

        assert blocked.permitted is False
        assert allowed.permitted is True
        assert seen == ["bus:2026-08-31T23:00:00Z", "sig:ed25519-valid-token"]

    def test_forged_receipt_rejected_by_kernel_mutation_gate(
        self, tmp_kernel: Kernel
    ) -> None:
        """Kernel's default mutation_gate must reject forged/unknown receipt IDs."""
        assert tmp_kernel.mutation_gate._verify_decision_receipt("FORGED-RCPT-9999") is False
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            result = tmp_kernel.mutation_gate.check(
                MutationRequest(
                    mutation_type="archive_repo",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="hummbl-governance",
                    operator_decision_receipt="FORGED-RCPT-9999",
                )
            )
        assert result.permitted is False
        assert "not verified" in result.reason

    def test_unconfigured_mutation_gate_fails_closed(self, tmp_kernel: Kernel) -> None:
        """MutationGate with no receipt_verifier must fail closed on HIGH/CRITICAL."""
        gate = MutationGate(tmp_kernel, receipt_verifier=None)
        assert gate._verify_decision_receipt("FORGED-RCPT-9999") is False
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            result = gate.check(
                MutationRequest(
                    mutation_type="archive_repo",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="hummbl-governance",
                    operator_decision_receipt="FORGED-RCPT-9999",
                )
            )
        assert result.permitted is False
        assert "not verified" in result.reason

    def test_non_decision_receipt_rejected(self, tmp_kernel: Kernel) -> None:
        """A valid signed non-decision receipt (e.g. STATUS) must not satisfy HIGH gate."""
        status_receipt = _issue_receipt(tmp_kernel, agent_id="operator", action_type="STATUS")
        assert tmp_kernel.mutation_gate._verify_decision_receipt(status_receipt) is False
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            result = tmp_kernel.mutation_gate.check(
                MutationRequest(
                    mutation_type="archive_repo",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="hummbl-governance",
                    operator_decision_receipt=status_receipt,
                )
            )
        assert result.permitted is False
        assert "not verified" in result.reason

    def test_tampered_receipt_signature_rejected(self, tmp_kernel: Kernel) -> None:
        """Tampering with a stored DECISION receipt invalidates verification."""
        receipt_id = _issue_receipt(tmp_kernel, agent_id="operator", action_type="DECISION")
        assert tmp_kernel.mutation_gate._verify_decision_receipt(receipt_id) is True

        receipt_file = tmp_kernel.receipt.receipts_dir / "operator.jsonl"
        entry = json.loads(receipt_file.read_text(encoding="utf-8").strip())
        entry["payload"]["approved"] = False
        receipt_file.write_text(json.dumps(entry, sort_keys=True) + "\n", encoding="utf-8")

        assert tmp_kernel.mutation_gate._verify_decision_receipt(receipt_id) is False

    def test_critical_mutation_rejects_duplicate_receipts(self, tmp_kernel: Kernel) -> None:
        """CRITICAL two-person rule must reject reusing the same receipt twice."""
        receipt_id = _issue_receipt(tmp_kernel, agent_id="operator", action_type="DECISION")
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            result = tmp_kernel.mutation_gate.check(
                MutationRequest(
                    mutation_type="key_rotation",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="signing-registry",
                    operator_decision_receipt=receipt_id,
                    second_approver_receipt=receipt_id,
                )
            )
        assert result.permitted is False
        assert "two distinct" in result.reason

    def test_critical_mutation_rejects_same_approver_distinct_receipts(
        self, tmp_kernel: Kernel
    ) -> None:
        """CRITICAL two-person rule must reject two distinct receipts from the same agent_id."""
        first_id = _issue_receipt(tmp_kernel, agent_id="operator", action_type="DECISION")
        second_id = _issue_receipt(tmp_kernel, agent_id="operator", action_type="APPROVAL")
        assert first_id != second_id
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            result = tmp_kernel.mutation_gate.check(
                MutationRequest(
                    mutation_type="key_rotation",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="signing-registry",
                    operator_decision_receipt=first_id,
                    second_approver_receipt=second_id,
                )
            )
        assert result.permitted is False
        assert "distinct approver identities" in result.reason

    def test_critical_mutation_rejects_forged_second_approver_receipt(
        self, tmp_kernel: Kernel
    ) -> None:
        """CRITICAL mutation must reject valid first receipt paired with forged second receipt."""
        first_id = _issue_receipt(tmp_kernel, agent_id="operator", action_type="DECISION")
        with patch.object(tmp_kernel, "exercise_authority") as mock_exercise:
            mock_exercise.return_value = AuthorityCheck(
                permitted=True,
                reason="Within scope",
            )
            result = tmp_kernel.mutation_gate.check(
                MutationRequest(
                    mutation_type="key_rotation",
                    agent_id="devin",
                    role_id="primary_agent",
                    target="signing-registry",
                    operator_decision_receipt=first_id,
                    second_approver_receipt="FORGED-SECOND-9999",
                )
            )
        assert result.permitted is False
        assert "Second approver receipt not verified" in result.reason

    def test_receipt_engine_get_by_id_and_verify_receipt_edge_cases(
        self, tmp_kernel: Kernel
    ) -> None:
        """Direct coverage of ReceiptEngine.get_by_id / verify_receipt contracts."""
        from hummbl_governance.kernel.invariants import KernelPanic

        assert tmp_kernel.receipt.get_by_id("") is None
        assert tmp_kernel.receipt.verify_receipt("r-doesnotexist") is False

        rid = _issue_receipt(tmp_kernel, agent_id="operator", action_type="STATUS")
        assert tmp_kernel.receipt.verify_receipt(rid, allowed_action_types=None) is True
        assert tmp_kernel.receipt.verify_receipt(rid, allowed_action_types=frozenset()) is False
        assert tmp_kernel.receipt.verify_receipt(rid, allowed_action_types={"STATUS"}) is True

        # Corrupted JSONL raises KernelPanic directly, while Kernel.verify_decision_receipt fails closed
        corrupt_file = tmp_kernel.receipt.receipts_dir / "z_corrupt.jsonl"
        corrupt_file.write_text("{not valid json\n", encoding="utf-8")
        with pytest.raises(KernelPanic):
            tmp_kernel.receipt.get_by_id("r-missing-after-corrupt")
        assert tmp_kernel.verify_decision_receipt("r-missing-after-corrupt") is False


class TestAuthorityReceiptLinkage:
    """End-to-end linkage between Kernel.exercise_authority and MutationGate receipts."""

    def test_permitted_medium_mutation_links_authority_receipt_across_surfaces(
        self, tmp_path: Path
    ) -> None:
        kernel = Kernel.boot(state_dir=tmp_path / "kernel")
        kernel.identity.register(
            agent_id="codex",
            trust_tier="TRUSTED",
            capabilities=["commit"],
        )

        result = kernel.mutation_gate.check(
            MutationRequest(
                mutation_type="commit",
                agent_id="codex",
                role_id="codex",
                target="oss",
            )
        )

        assert result.permitted is True
        assert result.risk_level == MutationLevel.MEDIUM
        assert result.receipt_id.startswith("r-")
        assert result.authority_check is not None
        assert getattr(result.authority_check, "_receipt_id", "") == result.receipt_id
        assert result.authority_check.receipt_id == result.receipt_id
        assert kernel.receipt.verify_receipt(
            result.receipt_id,
            allowed_action_types={"AUTHORITY_EXERCISE"},
        )

        exercises = [
            json.loads(line)
            for line in kernel.authority.exercise_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert exercises[-1]["receipt_id"] == result.receipt_id

        decisions = kernel.mutation_gate.list_decisions()
        assert len(decisions) == 1
        assert decisions[0]["receipt_id"] == result.receipt_id
        assert decisions[0]["permitted"] is True

    def test_denied_authority_mutation_records_authority_receipt_id(
        self, tmp_path: Path
    ) -> None:
        kernel = Kernel.boot(state_dir=tmp_path / "kernel")
        kernel.identity.register(
            agent_id="devin",
            trust_tier="TRUSTED",
            capabilities=["commit"],
        )

        result = kernel.mutation_gate.check(
            MutationRequest(
                mutation_type="commit",
                agent_id="devin",
                role_id="primary_agent",
                target="oss",
            )
        )

        assert result.permitted is False
        assert "Authority check failed" in result.reason
        assert result.receipt_id.startswith("r-")
        assert result.authority_check is not None
        assert getattr(result.authority_check, "_receipt_id", "") == result.receipt_id
        assert result.authority_check.receipt_id == result.receipt_id
        assert kernel.receipt.verify_receipt(
            result.receipt_id,
            allowed_action_types={"AUTHORITY_EXERCISE"},
        )

        exercises = [
            json.loads(line)
            for line in kernel.authority.exercise_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert exercises[-1]["receipt_id"] == result.receipt_id

        decisions = kernel.mutation_gate.list_decisions()
        assert len(decisions) == 1
        assert decisions[0]["receipt_id"] == result.receipt_id
        assert decisions[0]["permitted"] is False

    def test_high_mutation_blocked_and_permitted_preserve_authority_receipt_id(
        self, tmp_path: Path
    ) -> None:
        kernel = Kernel.boot(state_dir=tmp_path / "kernel")
        kernel.identity.register(
            agent_id="codex",
            trust_tier="TRUSTED",
            capabilities=["archive_repo"],
        )

        blocked = kernel.mutation_gate.check(
            MutationRequest(
                mutation_type="archive_repo",
                agent_id="codex",
                role_id="codex",
                target="oss",
            )
        )
        assert blocked.permitted is False
        assert "operator DECISION receipt" in blocked.reason
        assert blocked.receipt_id.startswith("r-")
        assert blocked.authority_check is not None
        assert blocked.authority_check.receipt_id == blocked.receipt_id
        assert kernel.receipt.verify_receipt(
            blocked.receipt_id,
            allowed_action_types={"AUTHORITY_EXERCISE"},
        )

        decision_receipt_id = _issue_receipt(kernel, agent_id="operator", action_type="DECISION")
        allowed = kernel.mutation_gate.check(
            MutationRequest(
                mutation_type="archive_repo",
                agent_id="codex",
                role_id="codex",
                target="oss",
                operator_decision_receipt=decision_receipt_id,
            )
        )
        assert allowed.permitted is True
        assert allowed.receipt_id.startswith("r-")
        assert allowed.receipt_id != blocked.receipt_id
        assert allowed.receipt_id != decision_receipt_id
        assert allowed.authority_check is not None
        assert allowed.authority_check.receipt_id == allowed.receipt_id
        assert kernel.receipt.verify_receipt(
            allowed.receipt_id,
            allowed_action_types={"AUTHORITY_EXERCISE"},
        )

        decisions = kernel.mutation_gate.list_decisions()
        assert len(decisions) == 2
        assert decisions[0]["receipt_id"] == blocked.receipt_id
        assert decisions[0]["operator_decision_receipt"] is None
        assert decisions[1]["receipt_id"] == allowed.receipt_id
        assert decisions[1]["operator_decision_receipt"] == decision_receipt_id

    def test_critical_mutation_denial_preserves_authority_receipt_id(
        self, tmp_path: Path
    ) -> None:
        kernel = Kernel.boot(state_dir=tmp_path / "kernel")
        decision_receipt_id = _issue_receipt(kernel, agent_id="operator", action_type="DECISION")

        result = kernel.mutation_gate.check(
            MutationRequest(
                mutation_type="key_rotation",
                agent_id="operator",
                role_id="operator",
                target="signing-registry",
                operator_decision_receipt=decision_receipt_id,
            )
        )
        assert result.permitted is False
        assert "two-person" in result.reason
        assert result.receipt_id.startswith("r-")
        assert result.authority_check is not None
        assert result.authority_check.receipt_id == result.receipt_id
        assert kernel.mutation_gate.list_decisions()[-1]["receipt_id"] == result.receipt_id

    def test_low_mutation_logs_empty_receipt_id(self, gate: MutationGate) -> None:
        result = gate.check(
            MutationRequest(
                mutation_type="bus_post",
                agent_id="devin",
                role_id="primary_agent",
                target="bus",
            )
        )
        assert result.permitted is True
        assert result.receipt_id == ""
        assert gate.list_decisions()[-1]["receipt_id"] == ""

    def test_authority_check_equality_unchanged_by_receipt_id(self) -> None:
        left = AuthorityCheck(permitted=True, reason="Within scope")
        right = AuthorityCheck(permitted=True, reason="Within scope")
        left._receipt_id = "r-1234567890ab"  # type: ignore[attr-defined]
        assert left == right
        assert left.receipt_id == "r-1234567890ab"
        assert right.receipt_id == ""
