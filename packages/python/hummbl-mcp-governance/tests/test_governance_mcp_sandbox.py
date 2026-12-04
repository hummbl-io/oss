"""Security regression tests for governance_mcp_sandbox.Sandbox."""

from __future__ import annotations

import math

import pytest

import governance_mcp_sandbox as sandbox_mod
from governance_mcp_sandbox import Sandbox


@pytest.fixture
def isolated_sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox_mod, "STATE_DIR", tmp_path)
    return Sandbox(
        sandbox_id="sb-test-1",
        agent_name="test-agent",
        allowed_tools=["read_file", "run_query"],
        blocked_paths=["/etc", "secrets/prod"],
        max_cost=5.0,
    )


def test_blocked_path_catches_dotdot_traversal_and_backslashes(isolated_sandbox):
    for attempt in (
        "/etc/passwd",
        "/app/safe/../../etc/passwd",
        "/etc/../etc/shadow",
        "\\etc\\passwd",
        "./secrets/prod/key.pem",
        "secrets/dev/../prod/token",
    ):
        res = isolated_sandbox.check_action("read_file", path=attempt, cost=0.1)
        assert res["allowed"] is False, f"Expected blocked for {attempt!r}"

    # Sibling prefix /etc-public must not false-positive against /etc
    ok = isolated_sandbox.check_action("read_file", path="/etc-public/readme.md", cost=0.1)
    assert ok["allowed"] is True


def test_negative_nan_inf_and_bool_costs_are_rejected(isolated_sandbox):
    for bad_cost in (-1.0, -100.0, math.nan, math.inf, -math.inf, True, False):
        res = isolated_sandbox.check_action("run_query", cost=bad_cost)
        assert res["allowed"] is False, f"Expected rejection for cost={bad_cost!r}"
    assert isolated_sandbox.cost_spent == 0.0

    # Legitimate spend up to cap works; exceeding cap is rejected
    assert isolated_sandbox.check_action("run_query", cost=4.0)["allowed"] is True
    assert isolated_sandbox.check_action("run_query", cost=1.5)["allowed"] is False


def test_invalid_sandbox_id_and_max_cost_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox_mod, "STATE_DIR", tmp_path)
    for bad_id in ("../escape", "a/b", "a\\b", "", "bad..id"):
        with pytest.raises(ValueError):
            Sandbox(sandbox_id=bad_id, agent_name="agent")
    for bad_max in (-1.0, math.nan, math.inf, True):
        with pytest.raises(ValueError):
            Sandbox(sandbox_id="sb-ok", agent_name="agent", max_cost=bad_max)
