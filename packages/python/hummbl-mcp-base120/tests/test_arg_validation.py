"""Regression tests for base120_mcp_server argument validation and bounds."""

from __future__ import annotations

from base120_mcp_server import Base120Server


def test_dispatch_rejects_non_dict_arguments_with_invalid_params() -> None:
    srv = Base120Server()
    res = srv.dispatch(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "base120_get", "arguments": ["bad"]},
        }
    )
    assert res is not None
    assert res["error"]["code"] == -32602


def test_select_rejects_bool_non_int_and_out_of_range_n() -> None:
    srv = Base120Server()
    for bad_n in (True, False, 0, -3, 121, "5"):
        res = srv.handle_tools_call("base120_select", {"problem": "decompose task", "n": bad_n})
        assert res.get("isError") is True


def test_record_rejects_bool_and_nonfinite_confidence() -> None:
    srv = Base120Server()
    for bad_conf in (True, float("nan"), float("inf"), float("-inf"), "0.5"):
        res = srv.handle_tools_call(
            "base120_record",
            {
                "code": "P1",
                "problem": "test problem",
                "recommendation": "do X",
                "confidence": bad_conf,
            },
        )
        assert res.get("isError") is True


def test_string_params_reject_non_string_values() -> None:
    srv = Base120Server()
    assert srv.handle_tools_call("base120_get", {"code": 123}).get("isError") is True
    assert srv.handle_tools_call("base120_list", {"family": 123}).get("isError") is True
    assert srv.handle_tools_call("base120_prompt", {"code": "P1", "problem": 42}).get("isError") is True
