# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""K5, K9 and K11 hold by default, not only when the caller asks."""

from __future__ import annotations

import copy
import json
from unittest.mock import patch

import pytest

from hummbl_governance.kernel.authority_engine import AuthorityCheck
from hummbl_governance.kernel.invariants import KernelInvariant, KernelPanic
from hummbl_governance.kernel.kernel import Kernel
from hummbl_governance.kernel.mutation_gate import MutationGate, MutationRequest
from hummbl_governance.kernel.receipt_integrity_monitor import (
    run_integrity_check,
    validate_monitor_report,
)

PLAN = {
    "schema_version": "1.0.0",
    "action_id": "act-1",
    "reversibility": "reversible",
    "rollback_plan": {"rollback_steps": [{"step_id": "1", "description": "Restore the backup"}]},
    "authority": {"declared_by": "ann"},
    "receipt": {"receipt_hash": "abc"},
}
STRONG = {
    "text": "The suite passes at this commit on two systems",
    "sources": ["commit:0123abc"],
    "methodology": "reproducible test run",
}
WEAK = {"text": "It is fine"}


@pytest.fixture
def kernel(tmp_path):
    kernel = Kernel.boot(tmp_path)
    for name in ("ann", "operator", "second"):
        kernel.identity.register(name, trust_tier="OWNER" if name == "operator" else "TRUSTED")
    allowed = AuthorityCheck(permitted=True, reason="Within scope")
    with patch.object(kernel, "exercise_authority", return_value=allowed):
        yield kernel


def irreversible(acceptor: str) -> dict:
    declaration = {k: v for k, v in PLAN.items() if k != "rollback_plan"}
    declaration["reversibility"] = "irreversible"
    declaration["irreversibility_acceptance"] = {
        "risk_description": "The data is gone for good",
        "acceptor_id": acceptor,
    }
    return declaration


# --- K9: a way back -------------------------------------------------------


def attempt(kernel: Kernel, mutation: str, declaration) -> list[str]:
    """Try a change that has every approval. Returns what was carried out."""
    done: list[str] = []
    approvals = [kernel.create_receipt(n, "DECISION") for n in ("operator", "second")]
    for receipt in approvals:
        kernel.store_receipt(receipt)
    try:
        kernel.guard_mutation(
            mutation, "ann", "dev", "prod", lambda: done.append(mutation),
            operator_decision_receipt=approvals[0].receipt_id,
            second_approver_receipt=approvals[1].receipt_id,
            rollback_declaration=declaration,
        )
    except PermissionError:
        assert done == [], "refused, but carried out anyway"
    assert kernel.mutation_gate.list_decisions()[-1]["permitted"] is bool(done)
    checked = kernel.check_mutation(
        mutation, "ann", "dev", "prod",
        operator_decision_receipt=approvals[0].receipt_id,
        second_approver_receipt=approvals[1].receipt_id,
        rollback_declaration=declaration,
    )
    assert checked.permitted is bool(done), "check_mutation and guard_mutation disagree"
    return done


@pytest.mark.parametrize("mutation", ["archive_repo", "production_deploy", "delete_database"])
@pytest.mark.parametrize(
    "declaration", [None, {}, {**PLAN, "rollback_plan": {"rollback_steps": []}},
     irreversible(" Ann "), irreversible("somebody")]
)
def test_risky_change_without_a_way_back_is_not_carried_out(kernel, mutation, declaration):
    assert attempt(kernel, mutation, declaration) == []


@pytest.mark.parametrize("mutation", ["archive_repo", "production_deploy", "delete_database"])
@pytest.mark.parametrize("declaration", [PLAN, irreversible("operator")])
def test_risky_change_with_a_way_back_is_carried_out_and_recorded(kernel, mutation, declaration):
    assert attempt(kernel, mutation, declaration) == [mutation]
    assert kernel.mutation_gate.list_decisions()[-1]["rollback_declaration"] == declaration


def test_second_approver_of_a_high_change_must_be_verified_to_accept(kernel):
    """Only an unverified second receipt names the acceptor."""
    operator, second = (kernel.create_receipt(n, "DECISION") for n in ("operator", "second"))
    kernel.store_receipt(operator)
    kernel.store_receipt(second)
    path = kernel.receipt.receipts_dir / "second.jsonl"
    path.write_text(path.read_text(encoding="utf-8").replace("DECISION", "REPORT"), encoding="utf-8")
    result = kernel.check_mutation(
        "archive_repo", "ann", "dev", "prod",
        operator_decision_receipt=operator.receipt_id,
        second_approver_receipt=second.receipt_id,
        rollback_declaration=irreversible("second"),
    )
    assert result.permitted is False


def test_lower_risk_change_needs_no_plan_but_a_bad_one_is_refused(kernel):
    for mutation in ("bus_post", "commit"):
        assert attempt(kernel, mutation, None) == attempt(kernel, mutation, PLAN) == [mutation]
        assert attempt(kernel, mutation, {}) == []


@pytest.mark.parametrize(("mutation", "approvers"), [
    ("archive_repo", ("ann", None)),
    ("archive_repo", ("operator", "ann")),
    ("production_deploy", ("ann", "operator")),
    ("production_deploy", ("operator", "ann")),
])
def test_own_approval_counts_only_for_the_owner(kernel, mutation, approvers):
    receipts = []
    for name in approvers:
        receipt = kernel.create_receipt(name, "DECISION") if name else None
        if receipt:
            kernel.store_receipt(receipt)
        receipts.append(receipt.receipt_id if receipt else None)

    def permitted() -> bool:
        return kernel.check_mutation(
            mutation, "ann", "dev", "prod",
            operator_decision_receipt=receipts[0],
            second_approver_receipt=receipts[1],
            rollback_declaration=PLAN,
        ).permitted

    assert permitted() is False
    kernel.identity.update_tier("ann", "OWNER")
    assert permitted() is True


def test_operator_decision_must_come_from_an_owner(kernel):
    receipt = kernel.create_receipt("second", "DECISION")
    kernel.store_receipt(receipt)
    result = kernel.check_mutation(
        "archive_repo", "ann", "dev", "prod",
        operator_decision_receipt=receipt.receipt_id, rollback_declaration=PLAN,
    )
    assert (result.permitted, "from an OWNER" in result.reason) == (False, True)


def test_gate_that_cannot_tell_who_approved_refuses(kernel):
    gate = MutationGate(kernel, receipt_verifier=lambda receipt: True)
    request = MutationRequest(
        "archive_repo", "ann", "dev", "prod",
        operator_decision_receipt="r-12345678", rollback_declaration=PLAN,
    )
    assert "receipt_issuer" in gate.check(request).reason


# --- K5: the kernel's own grade -------------------------------------------


@pytest.mark.parametrize(
    ("claims", "claimed", "recorded"),
    [
        ([WEAK], "A", "C"),
        ([STRONG, WEAK], "A", "C"),
        ([STRONG], "UNGRADED", "A"),
        ([STRONG], "C", "C"),
        ([STRONG], "A+", "A"),
        (["not a claim"], "A", "C"),
        ("not a list", "A", "C"),
        ([], "A", "UNGRADED"),
    ],
)
def test_receipt_records_the_weakest_claim_grade(kernel, claims, claimed, recorded):
    receipt = kernel.create_receipt("ann", "REPORT", {"claims": claims}, evidence_grade=claimed)
    assert receipt.evidence_grade == recorded


# --- K11: signatures ------------------------------------------------------


def test_edited_receipt_is_caught_wherever_it_is(kernel):
    for number in range(3):
        kernel.store_receipt(kernel.create_receipt("ann", "STEP", {"n": number}))
    report = kernel.check_receipt_integrity("ann")
    validate_monitor_report(report)
    assert report["check_results"]["signature_check"] == {"passed": True, "invalid_signatures": []}

    path = kernel.receipt.receipts_dir / "ann.jsonl"
    original = path.read_text(encoding="utf-8")
    for index in range(3):
        receipts = [json.loads(line) for line in original.splitlines()]
        receipts[index]["payload"] = {"n": 99}
        path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in receipts), encoding="utf-8")
        with pytest.raises(KernelPanic) as caught:
            kernel.check_receipt_integrity("ann")
        assert caught.value.invariant == KernelInvariant.INTEGRITY


def test_report_says_when_signatures_were_not_checked():
    report = run_integrity_check([], "ann")
    assert "signature_check" not in report["check_results"]
    failed = run_integrity_check([], "ann", [{"receipt_id": "r-1"}])
    validate_monitor_report(failed)
    assert failed["panic_details"]["invariant_violated"] == "K3"


def test_declaration_is_not_changed_by_the_check(kernel):
    declaration = copy.deepcopy(PLAN)
    attempt(kernel, "archive_repo", declaration)
    assert declaration == PLAN
