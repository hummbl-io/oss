"""Regression tests for kernel.canon_registry and kernel.authority_sweeper hardening."""

from __future__ import annotations

import pytest

from hummbl_governance.kernel.authority_sweeper import (
    find_expired_grants,
    validate_operator_approval as validate_sweep_approval,
    validate_revocation_consistency,
)
from hummbl_governance.kernel.canon_registry import (
    validate_operator_approval as validate_canon_approval,
    validate_review_required,
    validate_transition,
)


def test_canon_transition_rejects_unknown_levels_even_for_deprecation() -> None:
    with pytest.raises(ValueError, match="unknown current canon level"):
        validate_transition("bogus", "deprecated")
    with pytest.raises(ValueError, match="unknown current canon level"):
        validate_transition(["draft"], "reviewed")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown proposed canon level"):
        validate_transition("draft", "unknown")

    validate_transition("draft", "deprecated")
    validate_transition("draft", "reviewed")


def test_canon_operator_approval_requires_exact_true_and_non_blank_approver() -> None:
    with pytest.raises(ValueError, match="must be a dict"):
        validate_canon_approval("not-a-dict")  # type: ignore[arg-type]

    for truthy_non_bool in ("false", 1, ["yes"]):
        with pytest.raises(ValueError, match="operator_approval must be True"):
            validate_canon_approval(
                {"authority": {"operator_approval": truthy_non_bool, "approver_id": "op-1"}}
            )

    with pytest.raises(ValueError, match="approver_id"):
        validate_canon_approval({"authority": {"operator_approval": True, "approver_id": "   "}})

    validate_canon_approval({"authority": {"operator_approval": True, "approver_id": "op-1"}})


def test_canon_review_required_rejects_missing_verdict_and_blank_reviewers() -> None:
    with pytest.raises(ValueError, match="must be a dict"):
        validate_review_required(None)  # type: ignore[arg-type]

    # Unhashable current_canon_level must not raise TypeError
    validate_review_required({"current_canon_level": ["reviewed"]})

    for bad_verdict in ("", "   ", "unknown", 123):
        with pytest.raises(ValueError, match="review_verdict"):
            validate_review_required(
                {
                    "current_canon_level": "reviewed",
                    "review": {"review_verdict": bad_verdict, "reviewer_ids": ["rev-1"]},
                }
            )

    for bad_reviewers in ([""], ["   "], [None], ["rev-1", " "]):
        with pytest.raises(ValueError, match="reviewer_id"):
            validate_review_required(
                {
                    "current_canon_level": "reviewed",
                    "review": {"review_verdict": "pass", "reviewer_ids": bad_reviewers},
                }
            )

    validate_review_required(
        {
            "current_canon_level": "reviewed",
            "review": {"review_verdict": "conditional_pass", "reviewer_ids": ["rev-1"]},
        }
    )


def test_sweeper_approval_and_revocation_consistency_guards() -> None:
    with pytest.raises(ValueError, match="must be a dict"):
        validate_sweep_approval("bad")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="operator_approval must be True"):
        validate_sweep_approval(
            {"authority": {"operator_approval": "true", "sweep_operator_id": "op-1"}}
        )
    with pytest.raises(ValueError, match="sweep_operator_id"):
        validate_sweep_approval(
            {"authority": {"operator_approval": True, "sweep_operator_id": "  "}}
        )

    # bool True == 1 must not pass grants_revoked int check
    with pytest.raises(ValueError, match="grants_revoked must be an integer"):
        validate_revocation_consistency(
            {"grants_revoked": True, "revocations": [{"notification_sent": True}]}
        )

    # notification_sent must be a boolean
    with pytest.raises(ValueError, match="notification_sent must be a boolean"):
        validate_revocation_consistency(
            {"grants_revoked": 1, "revocations": [{"notification_sent": "yes"}]}
        )

    validate_revocation_consistency(
        {"grants_revoked": 1, "revocations": [{"notification_sent": True}]}
    )


def test_find_expired_grants_handles_timezone_offsets_accurately() -> None:
    grants = [
        # 09:00+02:00 == 07:00Z -> EXPIRED relative to 08:00Z (lexicographic comparison missed this!)
        {"grant_id": "g-expired-tz", "expires_at": "2026-12-04T09:00:00+02:00"},
        # 07:00-05:00 == 12:00Z -> ACTIVE relative to 08:00Z (lexicographic comparison falsely expired this!)
        {"grant_id": "g-active-tz", "expires_at": "2026-12-04T07:00:00-05:00"},
        # Non-string expires_at and non-dict grant must not crash
        {"grant_id": "g-bad-ts", "expires_at": 12345},
        "not-a-dict",
    ]
    expired = find_expired_grants(grants, now="2026-12-04T08:00:00Z")  # type: ignore[arg-type]
    assert [g["grant_id"] for g in expired] == ["g-expired-tz"]

    with pytest.raises(ValueError, match="Invalid reference timestamp"):
        find_expired_grants(grants, now="not-a-timestamp")
