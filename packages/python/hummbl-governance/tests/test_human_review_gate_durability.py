"""Durability and fail-closed regression tests for HumanReviewGate (P53)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from hummbl_governance.approval import ApprovalManager
from hummbl_governance.human_review_gate import (
    Art22Mode,
    HumanReviewGate,
    HumanReviewGateError,
)


def test_request_review_persist_failure_does_not_publish_in_memory(tmp_path: Path) -> None:
    mgr = ApprovalManager()
    gate = HumanReviewGate(
        approval_manager=mgr,
        store_path=tmp_path / "gates.jsonl",
        hmac_key=b"test-key",
    )

    with patch("builtins.open", side_effect=OSError("disk full")):
        with pytest.raises(HumanReviewGateError, match="store write failed"):
            gate.request_review(
                agent_id="agent-1",
                data_subject_id="subj-1",
                decision_summary="deny credit",
                decision_payload={"score": 400},
                art22_mode=Art22Mode.CONTRACT,
            )

    assert gate.list_pending() == []
    assert gate.list_by_subject("subj-1") == []


def test_finalise_persist_failure_preserves_pending_state(tmp_path: Path) -> None:
    mgr = ApprovalManager()
    gate = HumanReviewGate(
        approval_manager=mgr,
        store_path=tmp_path / "gates.jsonl",
        hmac_key=b"test-key",
    )
    receipt = gate.request_review(
        agent_id="agent-1",
        data_subject_id="subj-1",
        decision_summary="deny credit",
        decision_payload={"score": 400},
        art22_mode=Art22Mode.CONTRACT,
    )

    with patch("hummbl_governance.human_review_gate.os.fsync", side_effect=OSError("io err")):
        with pytest.raises(HumanReviewGateError, match="store write failed"):
            gate.record_reviewer_decision(
                gate_id=receipt.gate_id,
                reviewer_id="reviewer-alice",
                outcome="APPROVED",
            )

    # In-memory state must remain PENDING rather than flipping to APPROVED
    assert gate.get(receipt.gate_id).outcome == "PENDING"
    assert gate.get(receipt.gate_id).solely_automated is True


def test_record_reviewer_decision_rejects_blank_reviewer_id(tmp_path: Path) -> None:
    mgr = ApprovalManager()
    gate = HumanReviewGate(
        approval_manager=mgr,
        store_path=tmp_path / "gates.jsonl",
        hmac_key=b"test-key",
    )
    receipt = gate.request_review(
        agent_id="agent-1",
        data_subject_id="subj-1",
        decision_summary="deny credit",
        decision_payload={"score": 400},
        art22_mode=Art22Mode.CONTRACT,
    )

    for bad_reviewer in ("", "   ", None):
        with pytest.raises(ValueError, match="reviewer_id"):
            gate.record_reviewer_decision(
                gate_id=receipt.gate_id,
                reviewer_id=bad_reviewer,  # type: ignore[arg-type]
                outcome="APPROVED",
            )
    assert gate.get(receipt.gate_id).outcome == "PENDING"


def test_load_store_skips_non_object_json_lines(tmp_path: Path) -> None:
    store = tmp_path / "gates.jsonl"
    store.write_text('[]\nnull\n"bad"\n123\n{corrupt\n', encoding="utf-8")
    mgr = ApprovalManager()
    gate = HumanReviewGate(
        approval_manager=mgr,
        store_path=store,
        hmac_key=b"test-key",
    )
    assert gate.list_pending() == []
