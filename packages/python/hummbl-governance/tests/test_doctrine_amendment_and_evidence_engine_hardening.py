"""Regression tests for kernel.doctrine_amendment and kernel.evidence_engine hardening."""

from __future__ import annotations

import pytest

from hummbl_governance.kernel.doctrine_amendment import (
    validate_amendment_evidence,
    validate_operator_approval,
    validate_review_consistency,
)
from hummbl_governance.kernel.evidence_engine import EvidenceEngine, EvidenceGrade


def test_doctrine_amendment_operator_approval_requires_exact_true() -> None:
    with pytest.raises(ValueError, match="must be a dict"):
        validate_operator_approval("not-a-dict")  # type: ignore[arg-type]

    for truthy_non_bool in ("false", 1, ["yes"], {"ok": True}):
        with pytest.raises(ValueError, match="operator_approval must be True"):
            validate_operator_approval(
                {"authority": {"operator_approval": truthy_non_bool, "approver_id": "op-1"}}
            )

    validate_operator_approval({"authority": {"operator_approval": True, "approver_id": "op-1"}})


def test_doctrine_amendment_evidence_rejects_blank_or_non_string_refs() -> None:
    with pytest.raises(ValueError, match="must be a dict"):
        validate_amendment_evidence(["bad"])  # type: ignore[arg-type]

    for bad_refs in ([""], ["   "], [None], ["valid-ref", "  "]):
        with pytest.raises(ValueError, match="at least one non-empty string"):
            validate_amendment_evidence({"evidence": {"evidence_refs": bad_refs}})

    validate_amendment_evidence({"evidence": {"evidence_refs": ["audit-2026-01"]}})


def test_doctrine_amendment_review_consistency_guards() -> None:
    with pytest.raises(ValueError, match="must be a dict"):
        validate_review_consistency(None)  # type: ignore[arg-type]

    # Unhashable amendment_status must not raise TypeError
    validate_review_consistency({"amendment_status": ["unhashable"]})

    # Blank reviewer_id must be rejected
    with pytest.raises(ValueError, match="reviewer_id"):
        validate_review_consistency(
            {
                "amendment_status": "approved",
                "review": {"reviewer_id": "   ", "review_outcome": "approved"},
            }
        )

    # Unknown or blank review_outcome must be rejected
    for bad_outcome in ("", "   ", "maybe", 123):
        with pytest.raises(ValueError, match="review_outcome"):
            validate_review_consistency(
                {
                    "amendment_status": "ratified",
                    "review": {"reviewer_id": "op-1", "review_outcome": bad_outcome},
                }
            )

    validate_review_consistency(
        {
            "amendment_status": "ratified",
            "review": {"reviewer_id": "op-1", "review_outcome": "approved"},
        }
    )


def test_evidence_grade_is_acceptable_rejects_invalid_grades() -> None:
    assert EvidenceGrade().is_acceptable() is False
    assert EvidenceGrade(credibility="B").is_acceptable() is True
    assert EvidenceGrade(credibility="Z").is_acceptable() is False
    assert EvidenceGrade(relevance="").is_acceptable() is False
    assert EvidenceGrade(credibility="A", recency="INVALID").is_acceptable() is False


def test_evidence_engine_grade_rejects_bare_string_and_non_collection_sources() -> None:
    engine = EvidenceEngine()
    # Bare string "/" previously iterated characters and earned credibility="B" + reproducibility="B"
    grade_str = engine.grade("some claim", "https://example.com/a", "")  # type: ignore[arg-type]
    assert grade_str.is_acceptable() is False

    grade_none = engine.grade("some claim", None, "")  # type: ignore[arg-type]
    assert grade_none.is_acceptable() is False


def test_evidence_engine_validate_receipt_claims_malformed_inputs() -> None:
    engine = EvidenceEngine()

    ok, reasons = engine.validate_receipt_claims("not-a-dict")  # type: ignore[arg-type]
    assert ok is False
    assert any("must be a dict" in r for r in reasons)

    ok, reasons = engine.validate_receipt_claims({"claims": "not-a-list"})
    assert ok is False
    assert any("must be a list" in r for r in reasons)

    ok, reasons = engine.validate_receipt_claims({"claims": ["bad-entry", {"text": 12345}]})
    assert ok is False
    assert len(reasons) == 2
