"""Regression tests for hummbl-bif mcp_server atomic writes, corrupt JSON, and RPC guards."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import patch

import mcp_server as srv


def test_save_and_load_session_atomic_fsync_and_corrupt_json_resilience(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(srv, "SESSIONS_DIR", tmp_path)
    session = {"session_id": "abc12345", "domain": "unicode-\u00e9", "target_batches": 5}
    with patch.object(srv._os, "fsync") as mock_fsync:
        srv._save_session(session)
    assert mock_fsync.call_count == 1
    assert srv._load_session("abc12345") == session

    (tmp_path / "corrupt1.json").write_text("{bad json", encoding="utf-8")
    (tmp_path / "corrupt2.json").write_text("[1, 2, 3]", encoding="utf-8")
    assert srv._load_session("corrupt1") is None
    assert srv._load_session("corrupt2") is None


def test_main_rejects_unhashable_method_non_dict_args_and_hides_tracebacks(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(srv, "SESSIONS_DIR", tmp_path)
    reqs = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": ["bad"]}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "bif_list_templates", "arguments": ["bad"]},
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": ["bad"], "arguments": {}},
                }
            ),
        ]
    )
    out = io.StringIO()
    monkeypatch.setattr(srv.sys, "stdin", io.StringIO(reqs + "\n"))
    monkeypatch.setattr(srv.sys, "stdout", out)
    srv.main()
    responses = [json.loads(line) for line in out.getvalue().strip().splitlines()]
    assert [r["error"]["code"] for r in responses] == [-32600, -32602, -32602]
