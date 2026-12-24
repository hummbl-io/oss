# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Security regression tests for hummbl-mcp-signal."""

from __future__ import annotations

import json

import pytest
import signal_mcp_server as srv


def test_flag_injection_in_target_blocked_before_cli(monkeypatch):
    def _must_not_run(*_a, **_k):
        raise AssertionError("run_signal_cli must not be called on invalid target")

    monkeypatch.setattr(srv, "run_signal_cli", _must_not_run)
    for bad_target in (
        "--attachment=/etc/passwd",
        "-a",
        "1234567890",
        "+15551112222 --note-to-self",
        "+12345678901234567890",
        1234567890,
    ):
        with pytest.raises(ValueError, match="E.164"):
            srv.tool_signal_send_message({"target": bad_target, "content": "hi"})


def test_nul_content_and_non_string_rejected(monkeypatch):
    monkeypatch.setattr(srv, "run_signal_cli", lambda _a: "")
    with pytest.raises(ValueError, match="NUL"):
        srv.tool_signal_send_message({"target": "+15551112222", "content": "hi\x00there"})
    with pytest.raises(ValueError, match="non-empty"):
        srv.tool_signal_send_message({"target": "+15551112222", "content": "   "})


def test_tool_error_sets_is_error_on_invalid_target():
    resp = srv.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {
                "name": "signal_send_message",
                "arguments": {"target": "--attachment=/etc/passwd", "content": "hi"},
            },
        }
    )
    assert resp["result"]["isError"] is True
    payload = json.loads(resp["result"]["content"][0]["text"])
    assert "E.164" in payload["error"]
