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


RISK = "The data is gone for good"


def irreversible(acceptor: str) -> dict:
    declaration = {k: v for k, v in PLAN.items() if k != "rollback_plan"}
    declaration["reversibility"] = "irreversible"
    declaration["irreversibility_acceptance"] = {
        "risk_description": RISK,
        "acceptor_id": acceptor,
    }
    return declaration


# --- K9: a way back -------------------------------------------------------


def attempt(kernel: Kernel, mutation: str, declaration) -> list[str]:
    """Try a change that has every approval. Returns what was carried out."""
    done: list[str] = []
    operator, second = (
        kernel.approve_mutation(n, mutation, "prod", accepts_risk=RISK) for n in ("operator", "second")
    )
    try:
        kernel.guard_mutation(
            mutation, "ann", "dev", "prod", lambda: done.append(mutation),
            operator_decision_receipt=operator,
            second_approver_receipt=second,
            rollback_declaration=declaration,
        )
    except PermissionError:
        assert done == [], "refused, but carried out anyway"
    assert kernel.mutation_gate.list_decisions()[-1]["permitted"] is bool(done)
    checked = kernel.check_mutation(
        mutation, "ann", "dev", "prod",
        operator_decision_receipt=operator,
        second_approver_receipt=second,
        rollback_declaration=declaration,
    )
    assert checked.permitted is bool(done), "check_mutation and guard_mutation disagree"
    return done


@pytest.mark.parametrize("mutation", ["archive_repo", "production_deploy", "delete_database"])
@pytest.mark.parametrize(
    "declaration", [None, {}, {**PLAN, "rollback_plan": {"rollback_steps": []}},
     {**PLAN, "rollback_plan": {"rollback_steps": [{"step_id": "1", "description": " "}]}},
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
    operator, second = (
        kernel.approve_mutation(n, "archive_repo", "prod", accepts_risk=RISK) for n in ("operator", "second")
    )
    path = kernel.receipt.receipts_dir / "second.jsonl"
    path.write_text(path.read_text(encoding="utf-8").replace("DECISION", "REPORT"), encoding="utf-8")
    result = kernel.check_mutation(
        "archive_repo", "ann", "dev", "prod",
        operator_decision_receipt=operator,
        second_approver_receipt=second,
        rollback_declaration=irreversible("second"),
    )
    assert result.permitted is False


@pytest.mark.parametrize("mutation", ["commit", "archive_repo", "production_deploy"])
@pytest.mark.parametrize(("operator_accepts", "second_accepts", "acceptor", "permitted"), [
    (RISK, None, "operator", True),
    (None, RISK, "second", True),
    (None, None, "operator", False),
    (None, RISK, "operator", False),
    ("A short outage", None, "operator", False),
])
def test_acceptor_must_have_accepted_this_risk(
    kernel, mutation, operator_accepts, second_accepts, acceptor, permitted
):
    """Approving a change is not accepting that it cannot be undone."""
    result = kernel.check_mutation(
        mutation, "ann", "dev", "prod",
        operator_decision_receipt=kernel.approve_mutation(
            "operator", mutation, "prod", accepts_risk=operator_accepts),
        second_approver_receipt=kernel.approve_mutation("second", mutation, "prod", accepts_risk=second_accepts),
        rollback_declaration=irreversible(acceptor),
    )
    assert result.permitted is permitted


@pytest.mark.parametrize("risk", ["", " ", True])
def test_accepted_risk_must_be_described(kernel, risk):
    with pytest.raises(ValueError, match="describe the risk"):
        kernel.approve_mutation("operator", "archive_repo", "prod", accepts_risk=risk)


def test_lower_risk_change_needs_no_plan_but_a_bad_one_is_refused(kernel):
    for mutation in ("bus_post", "commit"):
        assert attempt(kernel, mutation, None) == attempt(kernel, mutation, PLAN) == [mutation]
        assert attempt(kernel, mutation, {}) == []
        assert attempt(kernel, mutation, irreversible("operator")) == [mutation]
        assert attempt(kernel, mutation, irreversible("nobody")) == []


@pytest.mark.parametrize(("mutation", "approvers"), [
    ("archive_repo", ("ann", None)),
    ("archive_repo", ("operator", "ann")),
    ("production_deploy", ("ann", "operator")),
    ("production_deploy", ("operator", "ann")),
])
def test_own_approval_counts_only_for_the_owner(kernel, mutation, approvers):
    receipts = [kernel.approve_mutation(name, mutation, "prod") if name else None for name in approvers]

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


def test_owner_cannot_accept_the_risk_of_its_own_change(kernel):
    approval = kernel.approve_mutation("operator", "archive_repo", "prod", accepts_risk=RISK)
    for declaration, permitted in ((PLAN, True), (irreversible("operator"), False)):
        assert kernel.check_mutation(
            "archive_repo", "operator", "dev", "prod",
            operator_decision_receipt=approval, rollback_declaration=declaration,
        ).permitted is permitted


def test_operator_decision_must_come_from_an_owner(kernel):
    result = kernel.check_mutation(
        "archive_repo", "ann", "dev", "prod",
        operator_decision_receipt=kernel.approve_mutation("second", "archive_repo", "prod"),
        rollback_declaration=PLAN,
    )
    assert (result.permitted, "from an OWNER" in result.reason) == (False, True)


def test_gate_that_cannot_tell_who_approved_refuses(kernel):
    gate = MutationGate(kernel, receipt_verifier=lambda receipt: True)
    request = MutationRequest(
        "archive_repo", "ann", "dev", "prod",
        operator_decision_receipt="r-12345678", rollback_declaration=PLAN,
    )
    assert "receipt_reader" in gate.check(request).reason


@pytest.mark.parametrize("payload", [
    {},
    {"approved": False},
    {"approved": "true"},
    {"approved": True, "target": "staging"},
    {"approved": True, "target": None},
    {"approved": True, "mutation_type": "delete_file"},
])
def test_an_approval_must_say_yes_to_this_change(kernel, payload):
    payload = {"mutation_type": "archive_repo", "target": "prod", **payload}
    receipt = kernel.create_receipt("operator", "DECISION", payload)
    kernel.store_receipt(receipt)
    for declaration in (PLAN, irreversible("operator")):
        result = kernel.check_mutation(
            "archive_repo", "ann", "dev", "prod",
            operator_decision_receipt=receipt.receipt_id, rollback_declaration=declaration,
        )
        assert result.permitted is False


def test_revoked_agent_can_no_longer_approve(kernel):
    assert attempt(kernel, "production_deploy", PLAN) == ["production_deploy"]
    kernel.identity.update_tier("second", "REVOKED")
    assert attempt(kernel, "production_deploy", PLAN) == []


def critical_request() -> MutationRequest:
    return MutationRequest(
        "production_deploy", "ann", "dev", "prod", operator_decision_receipt="r-operator",
        second_approver_receipt="r-second", rollback_declaration=PLAN,
    )


def reader(**issuers):
    """Receipts that approve the request above, from the given agents."""
    approval = {"approved": True, "mutation_type": "production_deploy", "target": "prod"}
    return lambda receipt: {"agent_id": issuers[receipt[2:]], "payload": approval}


@pytest.mark.parametrize(("second", "permitted"), [
    ("second", True), ("operator", False), ("ann", False), (None, False), ("nobody", False),
])
def test_gate_used_alone_checks_both_approvers(kernel, second, permitted):
    gate = MutationGate(
        kernel, receipt_verifier=lambda receipt: True, receipt_reader=reader(operator="operator", second=second)
    )
    assert gate.check(critical_request()).permitted is permitted


@pytest.mark.parametrize(("second", "permitted"), [("second", True), ("ann", False)])
def test_gate_asks_the_verifier_once_for_each_receipt(kernel, second, permitted):
    """A verifier may accept a receipt only once."""
    asked = []

    def verify_once(receipt: str) -> bool:
        asked.append(receipt)
        return asked.count(receipt) == 1

    gate = MutationGate(
        kernel, receipt_verifier=verify_once, receipt_reader=reader(operator="operator", second=second)
    )
    assert gate.check(critical_request()).permitted is permitted
    assert asked == ["r-operator", "r-second"]


# --- every refusal is recorded --------------------------------------------


def last_decision(kernel) -> dict:
    return kernel.mutation_gate.list_decisions()[-1]


def test_declaration_that_json_cannot_hold_is_refused_and_recorded(kernel):
    loop: dict = {}
    loop["self"] = loop
    for declaration in ({"action_id": b"act-1"}, {1: "a", "b": 2}, loop):
        for mutation in ("bus_post", "archive_repo"):
            assert attempt(kernel, mutation, declaration) == []
            assert last_decision(kernel)["mutation_type"] == mutation


def test_error_while_checking_is_a_recorded_refusal(kernel):
    def broken(receipt):
        raise OSError("C:/secret/path")

    gate = MutationGate(kernel, receipt_verifier=lambda receipt: True, receipt_reader=broken)
    result = gate.check(critical_request())
    assert (result.permitted, result.logged, "secret" in result.reason) == (False, True, False)
    assert "OSError" in last_decision(kernel)["reason"]


def test_unregistered_agent_is_recorded(tmp_path):
    kernel = Kernel.boot(tmp_path)
    with pytest.raises(KernelPanic):
        kernel.guard_mutation("archive_repo", "ghost", "dev", "prod", lambda: pytest.fail("carried out"))
    assert (last_decision(kernel)["agent_id"], last_decision(kernel)["permitted"]) == ("ghost", False)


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
        ([WEAK], type("Odd", (str,), {"__gt__": str.__lt__})("A"), "C"),
        ([{"text": None, "methodology": "reproducible"}], "A", "C"),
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


def test_signature_that_is_not_ascii_is_invalid(kernel):
    approval = kernel.approve_mutation("operator", "archive_repo", "prod")
    path = kernel.receipt.receipts_dir / "operator.jsonl"
    stored = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**stored, "signature": "\u00e9"}) + "\n", encoding="utf-8")
    with pytest.raises(KernelPanic) as caught:
        kernel.check_receipt_integrity("operator")
    assert caught.value.invariant == KernelInvariant.INTEGRITY
    result = kernel.check_mutation(
        "archive_repo", "ann", "dev", "prod", operator_decision_receipt=approval, rollback_declaration=PLAN
    )
    assert (result.permitted, result.logged) == (False, True)


def test_integrity_check_reads_the_receipts_once(kernel):
    for number in range(3):
        kernel.store_receipt(kernel.create_receipt("ann", "STEP", {"n": number}))
    with patch.object(kernel.receipt, "list_for_agent", wraps=kernel.receipt.list_for_agent) as read:
        kernel.check_receipt_integrity("ann")
    assert read.call_count == 1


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
