"""Regression tests for two-party approval normalization and blank-identity guards."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from hummbl_evidence.approval import Decision, approve, enforce_two_party


@dataclass
class _Proposal:
    proposed_by: str


def test_enforce_two_party_blocks_case_and_whitespace_bypasses() -> None:
    for proposer, approver in (
        ("Alice", "alice"),
        ("alice", "ALICE"),
        ("alice", " alice "),
        ("  Alice\t", "alice\n"),
    ):
        with pytest.raises(ValueError, match="Two-party approval violated"):
            enforce_two_party(proposer, approver)


def test_enforce_two_party_blocks_blank_and_non_string_identities() -> None:
    for bad in ("", "   ", None, 123):
        with pytest.raises(ValueError, match="proposed_by"):
            enforce_two_party(bad, "bob")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="approved_by"):
            enforce_two_party("alice", bad)  # type: ignore[arg-type]


def test_approve_blocks_blank_approver_identity_and_trims_valid_values() -> None:
    prop = _Proposal(proposed_by="alice")
    for bad_ident in ("", "   ", None):
        with pytest.raises(ValueError, match="approver_identity"):
            approve(prop, approved_by="bob", approver_identity=bad_ident)  # type: ignore[arg-type]

    rec = approve(prop, approved_by=" bob ", approver_identity=" sigstore:bob@example.com ", decision=Decision.APPROVED)
    assert rec.approved_by == "bob"
    assert rec.approver_identity == "sigstore:bob@example.com"
