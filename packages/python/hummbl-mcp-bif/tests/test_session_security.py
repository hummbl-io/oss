"""Security and durability regression tests for hummbl-mcp-bif."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

import bif_mcp_server


def test_session_path_blocks_traversal_and_special_chars(tmp_path: Path, monkeypatch) -> None:
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": true}', encoding="utf-8")

    monkeypatch.setattr(bif_mcp_server, "SESSIONS_DIR", sessions_dir)

    for bad_id in (
        "../outside",
        "..\\outside",
        "/etc/passwd",
        "a/b",
        "a\\b",
        "",
        ".hidden",
        "-flag",
        "id with spaces",
        123,
    ):
        with pytest.raises(ValueError, match="Invalid session_id"):
            bif_mcp_server._session_path(bad_id)
        assert bif_mcp_server._load_session(bad_id) is None


def test_save_session_atomic_fsync_and_roundtrip(tmp_path: Path, monkeypatch) -> None:
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setattr(bif_mcp_server, "SESSIONS_DIR", sessions_dir)

    session = {"session_id": "abc12345", "domain": "Testing", "completed_batches": []}
    with patch("bif_mcp_server.os.fsync") as mock_fsync:
        bif_mcp_server._save_session(session)
        assert mock_fsync.call_count == 1

    loaded = bif_mcp_server._load_session("abc12345")
    assert loaded == session


def test_load_session_handles_corrupt_and_non_dict_json(tmp_path: Path, monkeypatch) -> None:
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    monkeypatch.setattr(bif_mcp_server, "SESSIONS_DIR", sessions_dir)

    for name, content in (("corrupt", "{bad json"), ("listjson", "[1, 2, 3]"), ("nulljson", "null")):
        (sessions_dir / f"{name}.json").write_text(content, encoding="utf-8")
        assert bif_mcp_server._load_session(name) is None


def test_handle_tools_call_rejects_non_dict_arguments(capsys) -> None:
    bif_mcp_server._handle_tools_call(7, {"name": "bif_start_session", "arguments": ["bad"]})
    out = json.loads(capsys.readouterr().out.strip())
    assert out["id"] == 7
    assert out["error"]["code"] == -32602
