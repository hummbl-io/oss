"""Regression tests for governance_mcp_server input validation and error hygiene."""

from __future__ import annotations

import io
import json

import governance_mcp_server as srv


def test_kill_switch_engage_requires_exact_boolean_true() -> None:
    for bad_confirm in ("false", "true", 1, None, False):
        res = srv.handle_tool(
            "kill_switch_engage",
            {"mode": "HALT_NONCRITICAL", "reason": "test", "confirm": bad_confirm},
        )
        assert "error" in res
        assert "confirm=true" in res["error"]


def test_cost_record_usage_rejects_nonfinite_negative_and_bool_values() -> None:
    base = {"provider": "openai", "model": "gpt", "tokens_in": 10, "tokens_out": 5, "cost": 0.1}
    for overrides in (
        {"cost": float("nan")},
        {"cost": float("inf")},
        {"cost": -1.0},
        {"cost": True},
        {"tokens_in": True},
        {"tokens_in": -1},
        {"tokens_out": "5"},
        {"provider": ""},
    ):
        res = srv.handle_tool("cost_record_usage", {**base, **overrides})
        assert "error" in res


def test_handle_tool_rejects_non_string_name_and_non_dict_arguments() -> None:
    assert "error" in srv.handle_tool(["bad"], {})
    assert "error" in srv.handle_tool("governance_status", ["bad"])


def test_audit_query_clamps_negative_limit_and_rejects_bool_limit(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(srv, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr(srv, "AUDIT_DIR", str(tmp_path / "audit"))
    monkeypatch.setattr(srv, "_instances", {})

    bad = srv.handle_tool("audit_query", {"limit": True})
    assert "error" in bad

    clamped = srv.handle_tool("audit_query", {"limit": -5})
    assert clamped["count"] == 0


def test_main_returns_32602_on_non_dict_arguments_and_hides_tracebacks(monkeypatch) -> None:
    req = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "governance_status", "arguments": ["not-a-dict"]},
        }
    )
    out = io.StringIO()
    monkeypatch.setattr(srv.sys, "stdin", io.StringIO(req + "\n"))
    monkeypatch.setattr(srv.sys, "stdout", out)
    monkeypatch.setattr(srv, "_ensure_dirs", lambda: None)
    srv.main()
    resp = json.loads(out.getvalue().strip())
    assert resp["id"] == 7
    assert resp["error"]["code"] == -32602
