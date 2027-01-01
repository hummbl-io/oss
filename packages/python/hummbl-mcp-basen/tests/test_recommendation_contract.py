"""Exercise the public BaseN recommendation tool without external services."""

import io
import json
import socket
import sys
import urllib.request
from pathlib import Path

import pytest

from basen import mcp_server as server


def forbidden(*args, **kwargs):
    pytest.fail("Unexpected external effect")


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    registry = server._PACKAGE_ROOT / "data" / "base120_registry.json"
    monkeypatch.setattr(server, "DEFAULT_REGISTRY_JSON", registry)
    monkeypatch.setattr(server, "_REGISTRY_CACHE", {})
    monkeypatch.setattr(server, "EMBED_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(server, "OLLAMA_EMBED_URL", "")
    monkeypatch.setattr(server, "_embed_text", forbidden)
    monkeypatch.setattr(server, "_append_tuple_jsonl", forbidden)
    monkeypatch.setattr(server, "_chat_complete", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)


def call(problem, **options):
    params = {
        "name": "basen_recommend",
        "arguments": {"problem_description": problem, **options},
    }
    response = server.handle_request("tools/call", params)
    assert response["isError"] is False
    result = json.loads(response["content"][0]["text"])
    selected = result["_selection"]["selected_operators"]
    assert [op["operator_id"] for op in selected] == [
        row["operator_id"] for row in result["recommendations"]
    ]
    assert result["_governance"]["evidence"]["recommendation"] == result["_selection"]
    return result


def test_recommend_schema_and_limits():
    tools = server.handle_request("tools/list", {})["tools"]
    tool = next(t for t in tools if t["name"] == "basen_recommend")
    props = tool["inputSchema"]["properties"]
    assert props["keyword_matches_only"]["type"] == "boolean"
    assert props["keyword_matches_only"]["default"] is False
    limit = props["top_k"]
    assert (limit["minimum"], limit["default"], limit["maximum"]) == (1, 3, 20)
    for n in (1, 20):
        assert len(call("zzzzzz", top_k=n)["recommendations"]) == n
    # JSON numbers with no fractional part have an integer value.
    assert (
        call("zzzzzz", top_k=2.0)["recommendations"]
        == call("zzzzzz", top_k=2)["recommendations"]
    )


@pytest.mark.parametrize("value", [-1, 0, 21, True, False, 2.5, "5", None, [], {}])
def test_invalid_limits_rejected_before_registry_or_embedding_work(monkeypatch, value):
    monkeypatch.setattr(server, "_capture_recommendation_registry", forbidden)
    with pytest.raises(server.JsonRpcError, match="top_k") as error:
        call("test", top_k=value)
    assert error.value.code == server.INVALID_PARAMS


@pytest.mark.parametrize("value", [1, 0, "false", None])
def test_invalid_filter_rejected_before_registry_or_embedding_work(monkeypatch, value):
    monkeypatch.setattr(server, "_capture_recommendation_registry", forbidden)
    with pytest.raises(server.JsonRpcError, match="keyword_matches_only") as error:
        call("test", keyword_matches_only=value)
    assert error.value.code == server.INVALID_PARAMS


def test_bad_request_keeps_its_id_and_next_request_still_works(monkeypatch, capsys):
    monkeypatch.setattr(server, "_configure_domain120", lambda: None)
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "basen_recommend",
                "arguments": {"problem_description": "test", "top_k": "PRIVATE_MARKER"},
            },
        },
        {"jsonrpc": "2.0", "id": 8, "method": "ping"},
    ]
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(map(json.dumps, requests))))
    server.serve_stdio()
    output = capsys.readouterr().out
    error, pong = map(json.loads, output.splitlines())
    assert error["id"] == 7 and error["error"]["code"] == -32602
    assert "PRIVATE_MARKER" not in output
    assert pong == {"jsonrpc": "2.0", "id": 8, "result": {}}


def test_keyword_fallback_prioritizes_exact_names_before_truncation():
    ops = server._registry()
    assert len(ops) == 120
    for op in ops:
        first = call(op["name"], top_k=1)["recommendations"][0]
        assert first["operator_id"] == op["id"]
    rows = call("  SYSTEMS-of-systems   Coordination ")["recommendations"]
    assert [(r["operator_id"], r["score"]) for r in rows] == [
        ("SY20", 3),
        ("SY11", 3),
        ("SY12", 3),
    ]


def test_no_overlap_can_return_no_operators_in_result_and_evidence():
    rows = call("zzzzzz")["recommendations"]
    assert [r["operator_id"] for r in rows] == ["P1", "P2", "P3"]
    assert all(r["score"] == 0 and "_note" in r for r in rows)
    empty = call("zzzzzz", keyword_matches_only=True)
    assert empty["recommendations"] == []
    assert empty["_selection"]["fallback_used"] is True
    assert empty["_selection"]["embedding"]["failure_stage"] == "embedding_inputs"
    assert empty["method"] == "keyword-overlap-v0.1-fallback"
    matches = call("failure analysis")["recommendations"]
    assert (
        call("failure analysis", keyword_matches_only=True)["recommendations"]
        == matches
    )


def test_readme_decision_example_uses_the_public_tool():
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(
        encoding="utf-8"
    )
    section = readme.split("### When keywords are the only evidence", 1)[1]
    request = json.loads(section.split("```json", 1)[1].split("```", 1)[0])
    response = server.handle_request(request["method"], request["params"])
    result = json.loads(response["content"][0]["text"])
    assert result["method"] == "keyword-overlap-v0.1-fallback"
    assert len(result["recommendations"]) == 2
    assert result["recommendations"][0]["operator_id"] == "IN18"


@pytest.fixture
def two_operators(monkeypatch):
    monkeypatch.setattr(server, "OLLAMA_EMBED_URL", "http://fixture.invalid")
    monkeypatch.setattr(server, "OLLAMA_EMBED_MODEL", "fixture-model")
    monkeypatch.setattr(
        server,
        "_REGISTRY_CACHE",
        {
            "base120": [
                {"id": "P1", "name": "Alpha", "definition": "first"},
                {"id": "P2", "name": "Beta", "definition": "second"},
            ]
        },
    )


def test_filter_preserves_observed_effects_when_query_embedding_fails(
    monkeypatch, two_operators
):
    vectors = iter([[0, 1], [-1, 0], None])
    monkeypatch.setattr(server, "_embed_text", lambda *a, **kw: next(vectors))
    result = call("zzzzzz", keyword_matches_only=True)
    assert result["recommendations"] == []
    embedding = result["_selection"]["embedding"]
    assert embedding["failure_stage"] == "query_embedding"
    assert embedding["operator_cache_write"] == "write_returned"
    assert embedding["operator_embedding_calls"] == 2
    assert embedding["query_embedding_calls"] == 1


def test_keyword_filter_preserves_zero_and_negative_embedding_scores(
    monkeypatch, two_operators
):
    vectors = iter([[0, 1], [-1, 0], [1, 0]])
    monkeypatch.setattr(server, "_embed_text", lambda *a, **kw: next(vectors))
    result = call("Beta", keyword_matches_only=True)
    assert result["method"] == "embedding-cosine-v0.2"
    assert [r["score"] for r in result["recommendations"]] == [0.0, -1.0]
