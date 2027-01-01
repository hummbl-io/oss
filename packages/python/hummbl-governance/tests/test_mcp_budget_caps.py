# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Budget caps set through the environment of the core MCP server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hummbl_governance import mcp_server

ROOT = Path(__file__).resolve().parents[1]
SOFT, HARD = "GOVERNANCE_SOFT_CAP", "GOVERNANCE_HARD_CAP"


@pytest.fixture(autouse=True)
def _no_caps_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SOFT, raising=False)
    monkeypatch.delenv(HARD, raising=False)


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, (50.0, 100.0)),
        ({SOFT: "", HARD: "  "}, (50.0, 100.0)),
        ({SOFT: "4", HARD: "5"}, (4.0, 5.0)),
        ({SOFT: "12.50"}, (12.5, 100.0)),
        ({HARD: "5"}, (5.0, 5.0)),
        ({HARD: "500"}, (50.0, 500.0)),
        ({HARD: "0"}, (0.0, 0.0)),
        ({SOFT: "0.5", HARD: " 0.50 "}, (0.5, 0.5)),
    ],
)
def test_caps(env: dict[str, str], expected: tuple[float, float], monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert mcp_server.get_budget_caps() == expected


@pytest.mark.parametrize("value", [
    "five", "$5", "-1", "nan", "inf", "1e999", "1_0", "1e3", "-1e-999",
    "-0", "+5", ".5", "5.", "0.001", "5,000", "\u0665",
])
@pytest.mark.parametrize("name", [SOFT, HARD])
def test_invalid_cap_is_refused(name: str, value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        mcp_server.get_budget_caps()


@pytest.mark.parametrize("env", [{SOFT: "6", HARD: "5"}, {SOFT: "150"}])
def test_soft_cap_above_hard_cap_is_refused(env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match="must not be above"):
        mcp_server.get_budget_caps()


def _serve(tmp_path: Path, calls: list[tuple[str, dict]], **env: str) -> subprocess.CompletedProcess[str]:
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": n, "arguments": a}})
        for i, (n, a) in enumerate(calls)
    ]
    path = os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH", "")]))
    # A developer's own GOVERNANCE_* settings must not reach the server, or the
    # spending recorded here would land in their real cost database.
    inherited = {k: v for k, v in os.environ.items() if not k.upper().startswith("GOVERNANCE_")}
    return subprocess.run(
        [sys.executable, "-m", "hummbl_governance.mcp_server"],
        input="\n".join(lines) + "\n",
        cwd=tmp_path,
        env={**inherited, "PYTHONPATH": path, "GOVERNANCE_STATE_DIR": str(tmp_path / "state"), **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_running_server_uses_the_caps(tmp_path: Path) -> None:
    usage = {"provider": "openai", "model": "gpt-4", "tokens_in": 1, "tokens_out": 1}
    check = ("cost_budget_check", {})
    calls = [
        check,
        ("cost_record_usage", {**usage, "cost": 4.0}),
        check,
        ("cost_record_usage", {**usage, "cost": 1.0}),
        check,
    ]
    result = _serve(tmp_path, calls, **{SOFT: "4", HARD: "5"})
    replies = [json.loads(json.loads(line)["result"]["content"][0]["text"]) for line in result.stdout.splitlines()]
    assert [replies[i]["decision"] for i in (0, 2, 4)] == ["ALLOW", "WARN", "DENY"]
    assert (replies[0]["soft_cap"], replies[0]["hard_cap"]) == (4.0, 5.0)


def test_setting_only_the_hard_cap_still_warns_first(tmp_path: Path) -> None:
    usage = {"provider": "openai", "model": "gpt-4", "tokens_in": 1, "tokens_out": 1, "cost": 4.0}
    result = _serve(tmp_path, [("cost_record_usage", usage), ("cost_budget_check", {})], **{HARD: "5"})
    status = json.loads(json.loads(result.stdout.splitlines()[-1])["result"]["content"][0]["text"])
    assert status["decision"] == "WARN"


def test_exactly_80_percent_of_a_fractional_cap_warns(tmp_path: Path) -> None:
    usage = {"provider": "openai", "model": "gpt-4", "tokens_in": 1, "tokens_out": 1, "cost": 4.52}
    result = _serve(tmp_path, [("cost_record_usage", usage), ("cost_budget_check", {})], **{HARD: "5.65"})
    status = json.loads(json.loads(result.stdout.splitlines()[-1])["result"]["content"][0]["text"])
    assert status["decision"] == "WARN"


def test_these_tests_leave_the_callers_database_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    theirs = tmp_path / "theirs"
    monkeypatch.setenv("GOVERNANCE_DB_PATH", str(theirs / "costs.db"))
    monkeypatch.setenv("GOVERNANCE_AUDIT_DIR", str(theirs / "audit"))
    theirs.mkdir()
    usage = {"provider": "openai", "model": "gpt-4", "tokens_in": 1, "tokens_out": 1, "cost": 1.0}
    assert _serve(tmp_path, [("cost_record_usage", usage)]).returncode == 0
    assert list(theirs.iterdir()) == []
    assert (tmp_path / "state" / "costs.db").exists()


def test_server_does_not_start_with_an_invalid_cap(tmp_path: Path) -> None:
    result = _serve(tmp_path, [("cost_budget_check", {})], **{HARD: "five"})
    assert result.returncode == 1
    assert result.stdout == ""
    assert "GOVERNANCE_HARD_CAP must be a plain number" in result.stderr
    assert "Traceback" not in result.stderr


def test_an_agent_cannot_raise_the_caps_through_a_tool(tmp_path: Path) -> None:
    raised = {"soft_cap": 900, "hard_cap": 999, SOFT: "900", HARD: "999"}
    usage = {"provider": "openai", "model": "gpt-4", "tokens_in": 1, "tokens_out": 1, "cost": 5.0}
    calls = [("cost_record_usage", {**usage, **raised}), ("cost_budget_check", raised)]
    result = _serve(tmp_path, calls, **{SOFT: "4", HARD: "5"})
    status = json.loads(json.loads(result.stdout.splitlines()[-1])["result"]["content"][0]["text"])
    assert (status["soft_cap"], status["hard_cap"], status["decision"]) == (4.0, 5.0, "DENY")
