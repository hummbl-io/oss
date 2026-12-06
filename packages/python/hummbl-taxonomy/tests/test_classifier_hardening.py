"""Regression tests for strict boolean and type handling in hummbl-taxonomy."""

from __future__ import annotations

from hummbl_taxonomy.classifier import ClassificationInput, classify
from hummbl_taxonomy.join_classifier import JoinInput, classify_join


def test_classify_rejects_truthy_non_bool_governance_flags() -> None:
    observed = ClassificationInput(
        domain_breadth="narrow",
        novelty_handling="bounded",
        transfer="none",
        autonomy="assisted",
        world_model="task",
        mission_authority="false",  # type: ignore[arg-type]
        capability_bounds="false",  # type: ignore[arg-type]
        evidence_receipts="false",  # type: ignore[arg-type]
        independent_review="false",  # type: ignore[arg-type]
        stop_or_rollback="false",  # type: ignore[arg-type]
    )
    result = classify(observed)
    assert result.governance_status == "ungoverned"
    assert result.may_act is False
    assert result.must_stop is True
    assert result.should_continue is False


def test_classify_join_rejects_truthy_non_bool_flags_and_non_str_fields() -> None:
    observed = JoinInput(
        operator=None,  # type: ignore[arg-type]
        altitude=123,  # type: ignore[arg-type]
        claimed_altitude=456,  # type: ignore[arg-type]
        mission_authority="false",  # type: ignore[arg-type]
        evidence_receipts="false",  # type: ignore[arg-type]
        independent_review="false",  # type: ignore[arg-type]
        stop_or_rollback="false",  # type: ignore[arg-type]
    )
    result = classify_join(observed)
    assert result.operator == "SHARE"
    assert result.altitude == "L0"
    assert result.join_status == "ungoverned"
    assert result.may_join is False
    assert result.must_stop is True


def test_classify_join_consil_requires_exact_true_evidence_independent() -> None:
    observed = JoinInput(
        operator="CONSIL",
        altitude="L3",
        evidence_independent="false",  # type: ignore[arg-type]
        mission_authority=True,
        evidence_receipts=True,
        independent_review=True,
        stop_or_rollback=True,
    )
    result = classify_join(observed)
    assert "independence_unproven" in result.reason_codes
    assert "wilsonization" in result.reason_codes
    assert result.must_stop is True
