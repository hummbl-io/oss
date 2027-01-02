# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for the tied-score flag on base120_select results."""

import json

from base120_mcp_server import Base120Server


def _select(server: Base120Server, problem: str, n: int = 5, **options) -> list[dict]:
    resp = server.handle_tools_call("base120_select", {"problem": problem, "n": n, **options})
    assert not resp.get("isError"), resp
    return json.loads(resp["content"][0]["text"])


def test_select_flags_uniform_scores_as_tied():
    # Gibberish problem: every operator scores 0.0 — a null result, not a ranking.
    payload = _select(Base120Server(), "zxcvbnm qwerty", n=5)
    assert len(payload) == 5
    assert all(item["tied"] is True for item in payload)


def test_select_omits_flag_when_scores_discriminate():
    payload = _select(Base120Server(), "root cause why", n=5)
    assert all("tied" not in item for item in payload)


def test_only_top_score_ties_are_marked_in_a_mixed_window():
    payload = _select(Base120Server(), "governance")
    assert payload[0]["score"] == payload[1]["score"] > payload[-1]["score"]
    for item in payload:
        if item["score"] == payload[0]["score"]:
            assert item["tied"] is True
        else:
            assert "tied" not in item


def test_single_result_discloses_an_unseen_tie():
    server = Base120Server()
    assert _select(server, "governance", n=1)[0]["tied"] is True
    assert _select(server, "zxcvbnm", n=1)[0]["tied"] is True
    assert "tied" not in _select(server, "root cause why", n=1)[0]


def test_exact_name_wins_a_tie_outside_an_older_sdks_window(monkeypatch):
    server = Base120Server()
    candidates = [(server._engine.get(code), 1.0) for code in ("P9", "P1", "P4")]

    def legacy_select(problem, n):
        return candidates[:n]

    monkeypatch.setattr(server._engine, "select", legacy_select)
    rows = _select(server, "  LENS   shifting ", n=1, matches_only=True)
    assert len(rows) == 1
    assert rows[0]["code"] == "P4" and rows[0]["tied"] is True


def test_filtering_preserves_only_top_ties():
    server = Base120Server()
    rows = _select(server, "feedback loops", matches_only=True)
    assert [row["score"] for row in rows] == [1.0, 1.0, 0.5, 0.5]
    assert all(row["tied"] is True for row in rows[:2])
    assert all("tied" not in row for row in rows[2:])
    assert _select(server, "feedback loops", n=1, matches_only=True) == rows[:1]


def test_matches_only_is_exposed_and_preserves_the_list_shape():
    server = Base120Server()
    tools = server.handle_tools_list({})["tools"]
    select = next(tool for tool in tools if tool["name"] == "base120_select")
    field = select["inputSchema"]["properties"]["matches_only"]
    assert field["type"] == "boolean" and field["default"] is False
    assert _select(server, "zxcvbnm", matches_only=True) == []
    baseline = _select(server, "root cause why")
    assert _select(server, "root cause why", matches_only=True) == [
        row for row in baseline if row["score"] > 0
    ]


def test_matches_only_rejects_non_boolean():
    server = Base120Server()
    for bad in (0, 1, "false", None):
        result = server.handle_tools_call(
            "base120_select", {"problem": "risk", "matches_only": bad}
        )
        assert result.get("isError") is True
        assert "matches_only" in result["content"][0]["text"]
