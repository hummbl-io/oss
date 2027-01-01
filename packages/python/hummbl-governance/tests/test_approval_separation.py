# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""An agent must not be able to approve its own request, by any route."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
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


def ask(manager: ApprovalManager, agent: str = "ann", risk=RiskLevel.MEDIUM) -> str:
    return manager.request_approval(agent, "delete_database", "prod", risk, "cleanup").request_id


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


@pytest.mark.parametrize("risk", [RiskLevel.HIGH, RiskLevel.CRITICAL])
def test_high_risk_needs_a_configured_reviewer(risk, reviewer):
    manager = ApprovalManager()
    request_id = ask(manager, risk=risk)
    with pytest.raises(ApprovalNotAuthorizedError, match="no reviewers are configured"):
        manager.approve(request_id, "reviewer", credential=CREDENTIAL)
    assert manager.deny(request_id, "reviewer").status.name == "DENIED"
    manager = ApprovalManager(reviewers=[reviewer])
    manager.approve(ask(manager, risk=risk), "reviewer", credential=CREDENTIAL)


def test_empty_reviewer_list_means_nobody_can_approve():
    manager = ApprovalManager(reviewers=[])
    with pytest.raises(ApprovalNotAuthorizedError):
        manager.approve(ask(manager), "reviewer")


# --- risk ----------------------------------------------------------------


def test_application_decides_the_risk_not_the_agent():
    policy = {"read_file": RiskLevel.LOW, "deploy": RiskLevel.CRITICAL}
    manager = ApprovalManager(action_risk=policy)

    def rated(action, claimed):
        return manager.request_approval("ann", action, "", claimed, "j").risk_level

    assert rated("deploy", RiskLevel.LOW) is RiskLevel.CRITICAL
    assert rated("never_listed", RiskLevel.LOW) is RiskLevel.HIGH
    assert rated("read_file", RiskLevel.LOW) is RiskLevel.LOW
    assert rated("read_file", RiskLevel.HIGH) is RiskLevel.HIGH
    gate = manager.gate("ann", "deploy", "", RiskLevel.LOW, "j", timeout_seconds=0.01)
    assert gate["allowed"] is False
    assert manager.gate("ann", "read_file", "", RiskLevel.LOW, "j")["allowed"] is True


# --- saving --------------------------------------------------------------


@pytest.mark.parametrize("decision", ["approve", "deny", "cancel"])
def test_decision_that_cannot_be_saved_is_not_made(tmp_path, monkeypatch, decision):
    manager = ApprovalManager(tmp_path)
    request_id = ask(manager)
    replace = Path.replace

    def fail(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(ApprovalError, match="disk full"):
        getattr(manager, decision)(request_id, "reviewer")
    with pytest.raises(ApprovalError, match="disk full"):
        ask(manager, "bob")
    monkeypatch.setattr(Path, "replace", replace)
    assert status(manager, request_id) == "PENDING"
    assert len(manager.list_pending()) == 1
    getattr(manager, decision)(request_id, "reviewer")
    assert status(ApprovalManager(tmp_path), request_id) == status(manager, request_id) != "PENDING"


def test_failed_read_cannot_undo_a_decision(tmp_path, monkeypatch):
    ours = ApprovalManager(tmp_path)
    request_id = ask(ours)
    ApprovalManager(tmp_path).deny(request_id, "reviewer")
    load = json.load
    monkeypatch.setattr(json, "load", lambda f: (_ for _ in ()).throw(OSError("busy")))
    for use in (ours.list_all, lambda: ask(ours, "bob")):
        with pytest.raises(ApprovalError, match="busy"):
            use()
    monkeypatch.setattr(json, "load", load)
    ask(ours, "bob")
    assert status(ours, request_id) == status(ApprovalManager(tmp_path), request_id) == "DENIED"


@pytest.mark.parametrize("value", [Path("x"), {1, 2}])
def test_request_that_cannot_be_written_is_not_kept(tmp_path, value):
    manager = ApprovalManager(tmp_path)
    first = ask(manager)
    before = (tmp_path / "approval_state.json").read_bytes()
    with pytest.raises(ApprovalError, match="Cannot save"):
        manager.request_approval("ann", "a", "", RiskLevel.MEDIUM, "j", metadata={"v": value})
    assert [r["request_id"] for r in manager.list_all()] == [first]
    assert (tmp_path / "approval_state.json").read_bytes() == before
    manager.approve(first, "reviewer")


def test_late_notification_survives_a_decision_made_elsewhere(tmp_path):
    ours = ApprovalManager(tmp_path)
    request_id = ask(ours)
    reviewer = ApprovalManager(tmp_path)
    reviewer.approve(request_id, "reviewer")
    ours.get_request(request_id).notification_channels = ["custom"]
    ours._persist()
    ask(reviewer, "bob")
    saved = ApprovalManager(tmp_path).get_request(request_id)
    assert (saved.status.name, saved.notification_channels) == ("APPROVED", ["custom"])


def test_printed_settings_can_be_pasted(monkeypatch, capsys):
    command = ["pwsh", "-NoProfile", "-c"] if os.name == "nt" else ["bash", "-c"]
    if shutil.which(command[0]) is None:
        pytest.skip(f"{command[0]} is not installed")
    monkeypatch.setattr(mcp_approval.getpass, "getpass", lambda prompt: CREDENTIAL)
    assert mcp_approval._set_reviewer("O'Neil") == 0
    monkeypatch.undo()
    lines = capsys.readouterr().out
    show = "import os; print(os.environ['APPROVAL_REVIEWER_ID'], os.environ['APPROVAL_REVIEWER_VERIFIER'])"
    python = Path(sys.executable).as_posix()
    call = f'& "{python}"' if os.name == "nt" else f'"{python}"'
    done = subprocess.run([*command, f'{lines}\n{call} -c "{show}"'], capture_output=True, text=True, timeout=60)
    name, verifier = done.stdout.split()
    assert name == "O'Neil"
    OperatorReleaseAuthority(name, verifier)
    assert verifier in lines


# --- human review gate ---------------------------------------------------


def open_gate(manager: ApprovalManager, risk=RiskLevel.MEDIUM):
    gate = HumanReviewGate(manager, hmac_key=b"k" * 32)
    receipt = gate.request_review(
        "ann", "subject", "refuse a loan", {}, Art22Mode.CONTRACT, risk_level=risk
    )
    return gate, receipt.gate_id


@pytest.mark.parametrize(("decision", "outcome"), [("approve", "APPROVED"), ("deny", "DENIED")])
def test_gate_records_who_decided_elsewhere(tmp_path, decision, outcome):
    gate, gate_id = open_gate(ApprovalManager(tmp_path))
    request_id = gate.check_gate(gate_id).approval_request_id
    decided = getattr(ApprovalManager(tmp_path), decision)(request_id, "reviewer", reason="checked")
    receipt = gate.check_gate(gate_id)
    assert receipt.outcome == outcome
    assert (receipt.reviewer_id, receipt.reviewer_notes) == ("reviewer", "checked")
    assert receipt.timestamp_decided == decided.decided_at


def test_gate_stays_closed_when_the_approval_is_refused(reviewer):
    gate, gate_id = open_gate(ApprovalManager(reviewers=[reviewer]), RiskLevel.HIGH)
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
        "ann", "subject", "refuse a loan", {}, Art22Mode.CONTRACT,
        risk_level=RiskLevel.MEDIUM, timeout_seconds=0.01,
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


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_command_does_not_report_a_decision_it_could_not_save(server, monkeypatch, capsys, decision):
    request_id = ask(server)

    def fail(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    monkeypatch.setattr("sys.stdin", Terminal(f"reviewer\n{decision}\n"))
    assert mcp_approval.review([decision, request_id]) == 1
    assert "Recorded" not in capsys.readouterr().out
    assert status(server, request_id) == "PENDING"


def test_server_and_person_end_to_end(tmp_path, monkeypatch, capsys):
    """The documented set-up: set-reviewer, an agent's request, approve."""
    typed = iter([CREDENTIAL, CREDENTIAL, "wrong", CREDENTIAL])
    monkeypatch.setattr(mcp_approval.getpass, "getpass", lambda prompt: next(typed))
    monkeypatch.setattr(mcp_approval, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr("sys.stdin", Terminal())
    assert mcp_approval.review(["set-reviewer", "reviewer"]) == 0
    settings = dict(
        re.fullmatch(r"(?:export |\$env:)(\w+) ?= ?'?(.*?)'?", line).groups()
        for line in capsys.readouterr().out.splitlines()
    )

    # The agent's server has no reviewer settings, and doubts the agent's "LOW".
    monkeypatch.setattr(mcp_approval, "_manager", None)
    asked = mcp_approval.handle_tool(
        "approval_request",
        {"agent_id": "ann", "action": "drop_table", "risk_level": "LOW", "justification": "j"},
    )
    agent_side = mcp_approval._manager
    assert asked["risk_level"] == "HIGH"

    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    for code, expected in ((1, "PENDING"), (0, "APPROVED")):
        monkeypatch.setattr(mcp_approval, "_manager", None)
        monkeypatch.setattr("sys.stdin", Terminal("approve\n"))
        assert mcp_approval.review(["approve", asked["request_id"]]) == code
        mcp_approval._manager.shutdown()
        assert status(agent_side, asked["request_id"]) == expected
    agent_side.shutdown()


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
