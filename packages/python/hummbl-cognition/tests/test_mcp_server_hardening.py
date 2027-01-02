"""Regression tests for hummbl_cognition.mcp_server input bounds and corrupt-JSONL guards."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from hummbl_cognition import mcp_server


def test_handle_tool_rejects_non_dict_arguments_and_non_str_query() -> None:
    assert "error" in mcp_server.handle_tool("ledger_search", [])  # type: ignore[arg-type]
    assert "error" in mcp_server.handle_tool("ledger_search", {"query": 123})
    assert "error" in mcp_server.handle_tool("memory_search", {"query": ["a"]})
    assert "error" in mcp_server.handle_tool(
        "memory_search", {"query": "test", "sources": "ledger"}
    )


def test_clamp_int_rejects_bool_and_bounds_values() -> None:
    assert mcp_server._clamp_int(True, default=10, minimum=1, maximum=200) == 10
    assert mcp_server._clamp_int("50", default=10, minimum=1, maximum=200) == 10
    assert mcp_server._clamp_int(-5, default=10, minimum=0, maximum=200) == 0
    assert mcp_server._clamp_int(999999, default=10, minimum=1, maximum=200) == 200


def test_ledger_query_zero_and_negative_limit_returns_empty(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mcp_server, "LEDGER_FILE", tmp_path / "ledger.jsonl")
    with patch.object(mcp_server, "query_entries", return_value=[object(), object()]):
        assert mcp_server.handle_tool("ledger_query", {"limit": 0})["count"] == 0
        assert mcp_server.handle_tool("ledger_query", {"limit": -1})["count"] == 0


def test_ledger_stats_and_reindex_skip_non_object_jsonl_lines(
    tmp_path: Path, monkeypatch
) -> None:
    ledger = tmp_path / "ledger.jsonl"
    index = tmp_path / "index.json"
    ledger.write_text(
        '[]\nnull\n"bad"\n123\n{corrupt\n'
        '{"id": "clp-0123456789ab", "timestamp": "2026-07-13T10:00:00Z", '
        '"agent": "agy", "vendor": "google", "model": "test-model", '
        '"type": "lesson", "scope": "project", "content": "body", '
        '"content_hash": "0", "tags": ["a"]}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(mcp_server, "LEDGER_DIR", tmp_path)
    monkeypatch.setattr(mcp_server, "LEDGER_FILE", ledger)
    monkeypatch.setattr(mcp_server, "INDEX_FILE", index)

    stats = mcp_server.handle_tool("ledger_stats", {})
    assert stats["total_entries"] == 1
    assert stats["agents"] == {"agy": 1}

    reidx = mcp_server.handle_tool("reindex", {})
    assert reidx["reindexed"] is True
    assert reidx["entries_indexed"] == 1
    assert reidx["built_at"]

    search = mcp_server.handle_tool("ledger_search", {"query": "body"})
    assert search["count"] == 1
    assert search["results"][0]["doc_id"] == "clp-0123456789ab"


def test_ledger_query_passes_bounded_limit_to_reader(tmp_path: Path, monkeypatch) -> None:
    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(mcp_server, "LEDGER_FILE", ledger)
    for requested, expected in [(51, 51), (600, 500)]:
        with patch.object(mcp_server, "query_entries", return_value=[]) as reader:
            mcp_server.handle_tool("ledger_query", {"limit": requested, "agent": "fixture"})
            reader.assert_called_once_with(ledger_path=str(ledger), limit=expected, agent="fixture")
