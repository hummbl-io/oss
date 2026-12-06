"""Regression tests for kernel.trust_adjuster and kernel.receipt_integrity_monitor hardening."""

from __future__ import annotations

import pytest

from hummbl_governance.kernel.receipt_integrity_monitor import (
    check_hash_chain,
    check_sequence,
    check_timestamps,
)
from hummbl_governance.kernel.trust_adjuster import (
    compute_proposed_tier,
    validate_operator_approval,
    validate_severity_consistency,
    validate_tier_transition,
)


def test_trust_adjuster_operator_approval_and_transition_guards() -> None:
    with pytest.raises(ValueError, match="must be a dict"):
        validate_operator_approval("bad")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="operator_approval must be True"):
        validate_operator_approval(
            {"authority": {"operator_approval": "false", "adjusted_by": "op-1"}}
        )
    with pytest.raises(ValueError, match="adjusted_by"):
        validate_operator_approval({"authority": {"operator_approval": True, "adjusted_by": "  "}})

    with pytest.raises(ValueError, match="current_trust_tier"):
        validate_tier_transition({"current_trust_tier": ["TRUSTED"], "proposed_trust_tier": "MEDIUM"})


def test_trust_adjuster_severity_consistency_rejects_unknown_and_allows_clamped_revoked() -> None:
    # Unknown severity must not silently default to 0 steps
    with pytest.raises(ValueError, match="unknown severity"):
        validate_severity_consistency(
            {
                "current_trust_tier": "TRUSTED",
                "proposed_trust_tier": "MEDIUM-HIGH",
                "severity": "unknown-level",
            }
        )

    # PROBATIONARY + high (3 steps) clamps to REVOKED (1 step) — must be accepted!
    proposed = compute_proposed_tier("PROBATIONARY", "high")
    assert proposed == "REVOKED"
    validate_severity_consistency(
        {
            "current_trust_tier": "PROBATIONARY",
            "proposed_trust_tier": proposed,
            "severity": "high",
        }
    )

    # TRUSTED + high (3 steps) -> MEDIUM (2 steps) must still be rejected
    with pytest.raises(ValueError, match="requires at least 3 tier step"):
        validate_severity_consistency(
            {
                "current_trust_tier": "TRUSTED",
                "proposed_trust_tier": "MEDIUM",
                "severity": "high",
            }
        )


def test_receipt_integrity_check_sequence_fails_closed_on_bool_and_missing_seq() -> None:
    passed, gaps = check_sequence([{"sequence_id": 0}, {"sequence_id": True}])
    assert passed is False
    assert len(gaps) == 1

    passed, gaps = check_sequence([{"sequence_id": 0}, {"sequence_id": "corrupt"}])
    assert passed is False
    assert len(gaps) == 1

    passed, gaps = check_sequence([{"sequence_id": 0}, {"sequence_id": 1}])
    assert passed is True
    assert gaps == []


def test_receipt_integrity_check_hash_chain_rejects_empty_hashes() -> None:
    # Empty receipt_hash on entry 0 + empty prev_receipt_hash on entry 1 must fail!
    passed, broken = check_hash_chain(
        [
            {"receipt_id": "r0", "sequence_id": 0, "receipt_hash": "", "prev_receipt_hash": ""},
            {"receipt_id": "r1", "sequence_id": 1, "receipt_hash": "", "prev_receipt_hash": ""},
        ]
    )
    assert passed is False
    assert len(broken) == 2

    # Valid chain passes
    passed, broken = check_hash_chain(
        [
            {"receipt_id": "r0", "sequence_id": 0, "receipt_hash": "aaa", "prev_receipt_hash": ""},
            {"receipt_id": "r1", "sequence_id": 1, "receipt_hash": "bbb", "prev_receipt_hash": "aaa"},
        ]
    )
    assert passed is True
    assert broken == []


def test_receipt_integrity_check_timestamps_handles_mixed_timezones() -> None:
    # 09:00+02:00 == 07:00Z comes BEFORE 08:00Z, even though "09" > "08" lexicographically!
    passed, anomalies = check_timestamps(
        [
            {"receipt_id": "r0", "sequence_id": 0, "timestamp": "2026-12-04T08:00:00Z"},
            {"receipt_id": "r1", "sequence_id": 1, "timestamp": "2026-12-04T09:00:00+02:00"},
        ]
    )
    assert passed is False
    assert len(anomalies) == 1
    assert anomalies[0]["receipt_id"] == "r1"

    # 07:00-05:00 == 12:00Z comes AFTER 08:00Z (no false positive!)
    passed, anomalies = check_timestamps(
        [
            {"receipt_id": "r0", "sequence_id": 0, "timestamp": "2026-12-04T08:00:00Z"},
            {"receipt_id": "r1", "sequence_id": 1, "timestamp": "2026-12-04T07:00:00-05:00"},
        ]
    )
    assert passed is True
    assert anomalies == []
