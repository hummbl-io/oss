# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Checks the "Enforcement status" table in PRIMITIVES.md against the code.

If one of these fails because enforcement changed, update the table as well.
"""

from __future__ import annotations

import inspect
import json
from dataclasses import asdict
from pathlib import Path

import pytest
from hummbl_governance.kernel import Kernel, KernelInvariant, KernelPanic
from hummbl_governance.kernel import kernel as kernel_module
from hummbl_governance.kernel.doctrine_engine import DoctrineEngine, DoctrineInvariant


@pytest.fixture
def kernel(tmp_path: Path) -> Kernel:
    k = Kernel.boot(tmp_path)
    k.identity.register("operator", trust_tier="OWNER")
    k.identity.register("agent", trust_tier="TRUSTED", capabilities=["x"])
    return k


def _approval(kernel: Kernel, agent_id: str = "operator", action_type: str = "PROMOTE") -> dict:
    receipt = kernel.create_receipt(agent_id, action_type)
    kernel.store_receipt(receipt)
    return asdict(receipt)


def _promote(kernel: Kernel, receipt: dict | None, artifact: dict | None = None, **kw) -> dict:
    return kernel.doctrine.promote("playground", "sandbox", artifact or {"id": "a"}, receipt, **kw)


class TestD5PromotionReceipt:
    def test_genuine_operator_receipt_promotes(self, kernel: Kernel) -> None:
        receipt = _approval(kernel)
        promoted = _promote(kernel, receipt)
        assert promoted["promotion"]["operator_receipt_id"] == receipt["receipt_id"]

    def test_made_up_receipt_is_refused(self, kernel: Kernel) -> None:
        forged = {"action_type": "PROMOTE", "signature": "x", "receipt_id": "made-up"}
        with pytest.raises(KernelPanic, match="D5 .*failed verification"):
            _promote(kernel, forged)

    def test_real_receipt_id_with_wrong_signature_is_refused(self, kernel: Kernel) -> None:
        with pytest.raises(KernelPanic, match="failed verification"):
            _promote(kernel, {**_approval(kernel), "signature": "x"})

    def test_status_receipt_relabelled_as_promote_is_refused(self, kernel: Kernel) -> None:
        status = _approval(kernel, action_type="STATUS")
        with pytest.raises(KernelPanic, match="failed verification"):
            _promote(kernel, {**status, "action_type": "PROMOTE"})

    def test_agent_cannot_approve_its_own_promotion(self, kernel: Kernel) -> None:
        with pytest.raises(KernelPanic, match="failed verification"):
            _promote(kernel, _approval(kernel, agent_id="agent"))

    def test_demoted_operator_is_refused(self, kernel: Kernel) -> None:
        receipt = _approval(kernel)
        kernel.identity.resolve("operator").trust_tier = "REVOKED"
        with pytest.raises(KernelPanic, match="failed verification"):
            _promote(kernel, receipt)

    def test_receipt_that_was_never_stored_is_refused(self, kernel: Kernel) -> None:
        unstored = asdict(kernel.create_receipt("operator", "PROMOTE"))
        with pytest.raises(KernelPanic, match="failed verification"):
            _promote(kernel, unstored)

    def test_receipt_edited_in_the_store_is_refused(self, kernel: Kernel) -> None:
        receipt = _approval(kernel, agent_id="agent", action_type="STATUS")
        path = kernel.receipt.receipts_dir / "agent.jsonl"
        edited = {**receipt, "agent_id": "operator", "action_type": "PROMOTE"}
        path.write_text(json.dumps(edited) + "\n", encoding="utf-8")
        with pytest.raises(KernelPanic, match="failed verification"):
            _promote(kernel, edited)

    def test_corrupt_receipt_store_fails_closed(self, kernel: Kernel) -> None:
        receipt = _approval(kernel)
        (kernel.receipt.receipts_dir / "aaa.jsonl").write_text("not json\n", encoding="utf-8")
        with pytest.raises(KernelPanic, match="failed verification"):
            _promote(kernel, receipt)

    @pytest.mark.parametrize(
        "change", [{"signature": None}, {"signature": 7}, {"sequence_id": None}, {"unknown_field": 1}]
    )
    def test_malformed_stored_receipt_fails_closed(self, kernel: Kernel, change: dict) -> None:
        receipt = _approval(kernel)
        path = kernel.receipt.receipts_dir / "operator.jsonl"
        path.write_text(json.dumps({**receipt, **change}) + "\n", encoding="utf-8")
        with pytest.raises(KernelPanic, match="failed verification"):
            _promote(kernel, receipt)

    @pytest.mark.parametrize("field", ["receipt_id", "signature"])
    def test_wrong_field_type_is_refused(self, kernel: Kernel, field: str) -> None:
        with pytest.raises(KernelPanic, match="D5"):
            _promote(kernel, {**_approval(kernel), field: 7})

    def test_engine_without_a_verifier_refuses(self, tmp_path: Path) -> None:
        result = DoctrineEngine(tmp_path).validate_promotion(
            "playground", "sandbox", {"action_type": "PROMOTE", "signature": "x", "receipt_id": "r"}
        )
        assert result.valid is False
        assert result.invariant is DoctrineInvariant.NO_AUTO_PROMOTION
        assert "no receipt_verifier" in result.detail

    def test_truthy_non_bool_verifier_result_is_refused(self, tmp_path: Path) -> None:
        engine = DoctrineEngine(tmp_path, receipt_verifier=lambda _r: "yes")  # type: ignore[arg-type,return-value]
        result = engine.validate_promotion(
            "playground", "sandbox", {"action_type": "PROMOTE", "signature": "x"}
        )
        assert result.valid is False


class TestK2Law:
    @pytest.fixture(autouse=True)
    def _force_violation(self, kernel: Kernel, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(kernel.law, "evaluate", lambda _r: ["forced violation"])

    def test_strict_law_raises_kernel_panic_and_does_not_store(self, kernel: Kernel) -> None:
        receipt = kernel.create_receipt("agent", "X")
        with pytest.raises(KernelPanic, match="strict_law mode") as exc:
            kernel.store_receipt(receipt, strict_law=True)
        assert exc.value.invariant is KernelInvariant.LAW
        assert exc.value.agent_id == "agent"
        assert kernel.receipt.get_by_id(receipt.receipt_id) is None

    def test_default_mode_stores_the_receipt(self, kernel: Kernel) -> None:
        receipt = kernel.create_receipt("agent", "X")
        kernel.store_receipt(receipt)
        assert kernel.receipt.get_by_id(receipt.receipt_id) is not None


class TestOtherRows:
    def test_k1_k3_refuse_and_k4_assigns(self, kernel: Kernel) -> None:
        with pytest.raises(KernelPanic):
            kernel.create_receipt("agent", "")
        with pytest.raises(ValueError):
            kernel.create_receipt("", "X")
        with pytest.raises(KernelPanic) as exc:
            kernel.create_receipt("ghost", "X")
        assert exc.value.invariant is KernelInvariant.IDENTITY
        first, second = (kernel.create_receipt("agent", "X").sequence_id for _ in range(2))
        assert second == first + 1

    def test_k5_unsupported_claim_is_graded_not_refused(self, kernel: Kernel) -> None:
        receipt = kernel.create_receipt("agent", "X", payload={"claims": [{"claim": "we are best"}]})
        kernel.store_receipt(receipt)
        assert receipt.evidence_grade == "C"

    def test_k6_gate_refuses_and_exercise_only_reports(self, kernel: Kernel) -> None:
        assert kernel.exercise_authority("agent", "no-role", "anything").permitted is False
        ran: list[int] = []
        with pytest.raises(PermissionError):
            kernel.guard_mutation("delete_repo", "agent", "no-role", "repo", lambda: ran.append(1))
        assert ran == []

    def test_k7_unregistered_role_claim_is_refused(self, kernel: Kernel) -> None:
        with pytest.raises(KernelPanic) as exc:
            kernel.identity.claim_role("ghost", "reviewer")
        assert exc.value.invariant is KernelInvariant.ROLE

    def test_k11_tampering_is_caught_by_the_check_not_by_storing(self, kernel: Kernel) -> None:
        for _ in range(3):
            _approval(kernel, agent_id="agent", action_type="X")
        kernel.check_receipt_integrity("agent")
        path = kernel.receipt.receipts_dir / "agent.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines[1] = json.dumps({**json.loads(lines[1]), "payload": {"edited": True}}, sort_keys=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _approval(kernel, agent_id="agent", action_type="X")
        with pytest.raises(KernelPanic) as exc:
            kernel.check_receipt_integrity("agent")
        assert exc.value.invariant is KernelInvariant.INTEGRITY

    def test_k12_to_k14_modules_are_not_wired_into_the_kernel(self) -> None:
        source = inspect.getsource(kernel_module)
        for name in ("kill_switch", "circuit_breaker", "convergence_guard", "physical_governor"):
            assert name not in source

    def test_promotion_does_not_run_d2_or_d3(self, kernel: Kernel) -> None:
        artifact = {"id": "a", "falsifier": "none", "authority_source": "inherited"}
        assert kernel.doctrine.validate_seed_candidate(artifact).valid is False
        assert kernel.doctrine.validate_authority(artifact).valid is False
        assert "promotion" in _promote(kernel, _approval(kernel), artifact)

    def test_d6_open_contest_blocks_only_when_passed(self, kernel: Kernel) -> None:
        contest = [{"contest_id": "c1", "contest_status": "flagged"}]
        with pytest.raises(KernelPanic, match="D6"):
            _promote(kernel, _approval(kernel), open_contests=contest)

    def test_d7_amendment_without_approval_is_refused(self, kernel: Kernel) -> None:
        with pytest.raises(KernelPanic, match="D7"):
            _promote(kernel, _approval(kernel), {"id": "a", "amendment_type": "modify"})
