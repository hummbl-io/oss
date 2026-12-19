"""Regression tests for utf_mcp_server argument validation and error hygiene."""

from __future__ import annotations

import utf_mcp_server


def test_handle_tool_rejects_non_dict_arguments() -> None:
    assert "error" in utf_mcp_server.handle_tool("classify_problem", ["bad"])


def test_classify_problem_rejects_non_string_description() -> None:
    assert "error" in utf_mcp_server.handle_tool("classify_problem", {"problem_description": 123})


def test_recommend_models_rejects_bool_float_and_string_tier() -> None:
    for bad_tier in (True, False, 2.5, "3", 0, 6):
        res = utf_mcp_server.handle_tool("recommend_models", {"tier": bad_tier})
        assert "error" in res


def test_tier_assessment_rejects_missing_bool_float_and_out_of_range_dims() -> None:
    assert "error" in utf_mcp_server.handle_tool("tier_assessment", {})
    base = {
        "stakeholder_agreement": 3,
        "information_completeness": 3,
        "solution_finality": 3,
        "learning_during_solving": 3,
        "time_pressure_irreversibility": 3,
    }
    for bad_val in (True, 2.5, "3", -1, 7):
        payload = dict(base, stakeholder_agreement=bad_val)
        assert "error" in utf_mcp_server.handle_tool("tier_assessment", payload)

    ok = utf_mcp_server.handle_tool("tier_assessment", base)
    assert ok["total_score"] == 15
    assert ok["tier"] == 3
