# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""An agent must not be able to approve its own request, by any route."""

from __future__ import annotations

import io
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hummbl_governance import (
    ApprovalAlreadyDecidedError,
    ApprovalError,
    ApprovalExpiredError,
    ApprovalManager,
    ApprovalNotAuthorizedError,
    HumanReviewGate,
    RiskLevel,
)
from hummbl_governance.human_review_gate import Art22Mode, HumanReviewGateError
from hummbl_governance.kill_switch import OperatorReleaseAuthority

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))

import mcp_approval  # noqa: E402

CREDENTIAL = "test-only reviewer credential"


@pytest.fixture(scope="module")
def reviewer() -> OperatorReleaseAuthority:
    verifier = OperatorReleaseAuthority.create_verifier(CREDENTIAL)
    return OperatorReleaseAuthority("reviewer", verifier)


def ask(manager: ApprovalManager, agent: str = "ann", **extra) -> str:
    return manager.request_approval(
        agent, "delete_database", "prod", RiskLevel.CRITICAL, "cleanup", **extra
    ).request_id


def status(manager: ApprovalManager, request_id: str) -> str:
    return manager.check_status(request_id)["status"]


# --- names ---------------------------------------------------------------


@pytest.mark.parametrize("name", ["ann", " ANN ", "a\u200bnn", "\uff41nn", "", "  ", "\u200b", None])
def test_requesting_agent_or_blank_name_cannot_approve(name):
    manager = ApprovalManager()
    request_id = ask(manager)
    with pytest.raises(ApprovalNotAuthorizedError):
        manager.approve(request_id, name)
    assert status(manager, request_id) == "PENDING"
    assert manager.approve(request_id, "reviewer").status.name == "APPROVED"


def test_agent_can_still_withdraw_its_own_request():
    manager = ApprovalManager()
    assert manager.cancel(ask(manager), "ann").status.name == "CANCELLED"
    assert manager.deny(ask(manager), "ann").status.name == "DENIED"


# --- credentials ---------------------------------------------------------


def test_invented_reviewer_is_refused_when_reviewers_are_configured(reviewer):
    manager = ApprovalManager(reviewers=[reviewer])
    request_id = ask(manager)
    for name, credential in (
        ("The Owner", None),
        ("The Owner", CREDENTIAL),
        ("reviewer", None),
        ("reviewer", "wrong"),
    ):
        with pytest.raises(ApprovalNotAuthorizedError):
            manager.approve(request_id, name, credential=credential)
    assert status(manager, request_id) == "PENDING"
    manager.approve(request_id, "reviewer", credential=CREDENTIAL)
    assert status(manager, request_id) == "APPROVED"


def test_reviewer_cannot_approve_a_request_made_under_their_own_name(reviewer):
    manager = ApprovalManager(reviewers=[reviewer])
    with pytest.raises(ApprovalNotAuthorizedError):
        manager.approve(ask(manager, "reviewer"), "reviewer", credential=CREDENTIAL)


def test_empty_reviewer_list_means_nobody_can_approve():
    manager = ApprovalManager(reviewers=[])
    with pytest.raises(ApprovalNotAuthorizedError):
        manager.approve(ask(manager), "reviewer")


# --- human review gate ---------------------------------------------------


def open_gate(manager: ApprovalManager, **extra):
    gate = HumanReviewGate(manager, hmac_key=b"k" * 32, **extra)
    receipt = gate.request_review("ann", "subject", "refuse a loan", {}, Art22Mode.CONTRACT)
    return gate, receipt.gate_id


def test_gate_stays_closed_when_the_approval_is_refused(reviewer):
    gate, gate_id = open_gate(ApprovalManager(reviewers=[reviewer]))
    for name in ("ann", "The Owner", "reviewer"):
        with pytest.raises(ApprovalNotAuthorizedError):
            gate.record_reviewer_decision(gate_id, name, "APPROVED")
        assert gate.check_gate(gate_id).outcome == "PENDING"
    receipt = gate.record_reviewer_decision(gate_id, "reviewer", "APPROVED", credential=CREDENTIAL)
    assert (receipt.outcome, receipt.solely_automated) == ("APPROVED", False)


def test_gate_stays_closed_after_expiry():
    manager = ApprovalManager()
    gate = HumanReviewGate(manager, hmac_key=b"k" * 32)
    opened = gate.request_review(
        "ann", "subject", "refuse a loan", {}, Art22Mode.CONTRACT, timeout_seconds=0.01
    )
    time.sleep(0.05)
    with pytest.raises(ApprovalExpiredError):
        gate.record_reviewer_decision(opened.gate_id, "reviewer", "APPROVED")
    assert gate.check_gate(opened.gate_id).outcome == "TIMEOUT"


def test_gate_approval_can_be_retried_after_a_failed_save(monkeypatch):
    gate, gate_id = open_gate(ApprovalManager())
    save = gate._persist

    def fail(receipt):
        raise HumanReviewGateError("disk full")

    monkeypatch.setattr(gate, "_persist", fail)
    with pytest.raises(HumanReviewGateError):
        gate.record_reviewer_decision(gate_id, "reviewer", "APPROVED")
    monkeypatch.setattr(gate, "_persist", save)
    with pytest.raises(ApprovalAlreadyDecidedError):
        gate.record_reviewer_decision(gate_id, "someone else", "APPROVED")
    assert gate.record_reviewer_decision(gate_id, "reviewer", "APPROVED").outcome == "APPROVED"


def test_gate_denial_closes_even_if_the_manager_cannot_record_it(monkeypatch):
    manager = ApprovalManager()
    gate, gate_id = open_gate(manager)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(manager, "deny", fail)
    assert gate.record_reviewer_decision(gate_id, "reviewer", "DENIED").outcome == "DENIED"


# --- two processes, one folder -------------------------------------------


def test_decisions_reach_every_manager_sharing_the_folder(tmp_path):
    agent, person = ApprovalManager(tmp_path), ApprovalManager(tmp_path)
    first, second = ask(agent), ask(agent)
    held = agent.get_request(first)
    person.deny(first, "reviewer")
    ask(agent)  # Writes the file again. This used to restore PENDING.
    assert status(agent, first) == held.status.name == "DENIED"
    assert status(ApprovalManager(tmp_path), first) == "DENIED"
    with pytest.raises(ApprovalAlreadyDecidedError):
        agent.approve(first, "another reviewer")
    person.approve(second, "reviewer")
    assert agent.wait_for_decision(second, timeout=5, poll_interval=0.01)["decided_by"] == "reviewer"


def test_no_request_is_lost_when_processes_write_together(tmp_path):
    code = (
        "import sys; from pathlib import Path; "
        "from hummbl_governance import ApprovalManager, RiskLevel; "
        "m = ApprovalManager(Path(sys.argv[1])); "
        "[m.request_approval(sys.argv[2], 'a', '', RiskLevel.HIGH, 'j') for _ in range(8)]"
    )
    workers = [
        subprocess.Popen([sys.executable, "-c", code, str(tmp_path), f"agent-{n}"], cwd=PACKAGE)
        for n in range(3)
    ]
    assert [worker.wait(60) for worker in workers] == [0, 0, 0]
    assert len(ApprovalManager(tmp_path).list_pending()) == 24


def test_unusable_state_folder_is_an_error_not_an_approval(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    with pytest.raises(ApprovalError):
        ask(ApprovalManager(blocked))


# --- the MCP server and the person's command ------------------------------


@pytest.fixture
def server(tmp_path, monkeypatch):
    manager = ApprovalManager(tmp_path)
    monkeypatch.setattr(mcp_approval, "_manager", manager)
    return manager


class Terminal(io.StringIO):
    def isatty(self):
        return True


def test_agents_get_no_approve_tool(server):
    assert "approval_approve" not in {tool["name"] for tool in mcp_approval.TOOLS}
    request_id = ask(server)
    answer = mcp_approval.handle_tool(
        "approval_approve", {"request_id": request_id, "decided_by": "The Owner"}
    )
    assert answer["error_type"] == "ApprovalNotAuthorizedError"
    assert status(server, request_id) == "PENDING"


@pytest.mark.parametrize(
    ("typed", "code", "expected"),
    [
        ("reviewer\napprove\n", 0, "APPROVED"),
        ("reviewer\nno\n", 1, "PENDING"),
        ("ann\napprove\n", 1, "PENDING"),
        ("", 1, "PENDING"),
    ],
)
def test_person_approves_in_a_terminal(server, monkeypatch, typed, code, expected):
    request_id = ask(server)
    monkeypatch.setattr("sys.stdin", Terminal(typed))
    assert mcp_approval.review(["approve", request_id]) == code
    assert status(server, request_id) == expected


def test_command_refuses_piped_input(server, monkeypatch):
    request_id = ask(server)
    monkeypatch.setattr("sys.stdin", io.StringIO("reviewer\napprove\n"))
    assert mcp_approval.review(["approve", request_id]) == 2
    assert status(server, request_id) == "PENDING"


def test_command_shows_control_characters_as_text(server, monkeypatch, capsys):
    request_id = server.request_approval(
        "ann", "\x1b[2Jread_file", "", RiskLevel.LOW, "x\nStatus: 'SAFE'"
    ).request_id
    monkeypatch.setattr("sys.stdin", Terminal("reviewer\nno\n"))
    mcp_approval.review(["approve", request_id])
    shown = capsys.readouterr().out
    assert "\x1b" not in shown
    assert "\\x1b[2Jread_file" in shown
    assert "\nStatus: 'SAFE'" not in shown
