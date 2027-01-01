"""Durability and fail-closed regression tests for HumanReviewGate (P53)."""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hummbl_governance.approval import ApprovalManager
from hummbl_governance.audit_log import AuditLog
from hummbl_governance._types import RiskLevel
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
                art22_mode=Art22Mode.CONTRACT, risk_level=RiskLevel.MEDIUM,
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
        art22_mode=Art22Mode.CONTRACT, risk_level=RiskLevel.MEDIUM,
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
        art22_mode=Art22Mode.CONTRACT, risk_level=RiskLevel.MEDIUM,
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


def test_hmac_audit_log_records_verifiable_open_and_decision_events_across_restart(
    tmp_path: Path,
) -> None:
    """Pairing HumanReviewGate with an HMAC-enabled AuditLog must persist verifiable events."""
    audit_dir = tmp_path / "audit"
    store_path = tmp_path / "gates.jsonl"
    gate_key = b"gate-receipt-key-distinct-32byte"
    audit_key = b"audit-log-key-distinct-32bytes00"

    mgr = ApprovalManager()
    with AuditLog(base_dir=audit_dir, hmac_key=audit_key) as audit_log:
        gate = HumanReviewGate(
            approval_manager=mgr,
            store_path=store_path,
            audit_log=audit_log,
            hmac_key=gate_key,
        )
        opened = gate.request_review(
            agent_id="desk-agent",
            data_subject_id="subj-synthetic-1",
            decision_summary="Approve synthetic pickup notice",
            decision_payload={"zone": "A", "day": "Monday"},
            art22_mode=Art22Mode.CONTRACT, risk_level=RiskLevel.MEDIUM,
        )
        decided = gate.record_reviewer_decision(
            gate_id=opened.gate_id,
            reviewer_id="supervisor-s7",
            outcome="APPROVED",
            reviewer_notes="Verified against S-01 rev 3",
        )
        assert decided.outcome == "APPROVED"

    # Reload AuditLog in a fresh instance (simulating restart) and verify both events
    with AuditLog(base_dir=audit_dir, hmac_key=audit_key) as reloaded_log:
        entries = list(reloaded_log.query_by_intent(opened.gate_id))
        assert len(entries) == 2
        event_types = [e.tuple_data["event_type"] for e in entries]
        assert event_types == [
            "human_review_gate.gate_opened",
            "human_review_gate.gate_approved",
        ]
        assert all(reloaded_log.verify_entry(e) for e in entries)


def test_emit_audit_logs_warning_when_append_returns_rejection(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Rejected AuditLog.append() tuples must be logged rather than silently dropped."""
    fake_log = MagicMock()
    fake_log.has_hmac_key = True
    fake_log.append.return_value = (False, "E_AUDIT_SIGNATURE_INVALID")

    mgr = ApprovalManager()
    gate = HumanReviewGate(
        approval_manager=mgr,
        store_path=tmp_path / "gates.jsonl",
        audit_log=fake_log,
        hmac_key=b"test-key",
    )
    with caplog.at_level(logging.WARNING, logger="hummbl_governance.human_review_gate"):
        gate.request_review(
            agent_id="desk-agent",
            data_subject_id="subj-1",
            decision_summary="Test rejection logging",
            decision_payload={"k": "v"},
            art22_mode=Art22Mode.CONTRACT, risk_level=RiskLevel.MEDIUM,
        )

    assert any(
        "AuditLog rejected event" in rec.message and "E_AUDIT_SIGNATURE_INVALID" in rec.message
        for rec in caplog.records
    )
