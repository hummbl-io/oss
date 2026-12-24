# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Security regression tests for hummbl-mcp-discord."""

from __future__ import annotations

import json

import discord_mcp_server as srv
import pytest


def test_channel_id_path_traversal_blocked_before_http(monkeypatch):
    def _must_not_call(*_args, **_kwargs):
        raise AssertionError("discord_api_request must not be called for invalid channel_id")

    monkeypatch.setattr(srv, "discord_api_request", _must_not_call)
    for bad_id in (
        "../guilds/123456789012345678/bans/1#",
        "../../users/@me/guilds#",
        "123456789012345678?around=1",
        "not-a-snowflake",
        123456789012345678,
        "",
    ):
        with pytest.raises(ValueError, match="snowflake"):
            srv.tool_discord_channel_summarize({"channel_id": bad_id})
        with pytest.raises(ValueError, match="snowflake"):
            srv.tool_discord_draft_reply({"channel_id": bad_id, "message": "hi"})


def test_limit_and_message_bounds_enforced(monkeypatch):
    monkeypatch.setattr(srv, "discord_api_request", lambda *_a, **_k: [])
    valid_id = "123456789012345678"
    for bad_limit in (0, -1, 101, True, "50&before=1"):
        with pytest.raises(ValueError, match="limit"):
            srv.tool_discord_channel_summarize({"channel_id": valid_id, "limit": bad_limit})

    with pytest.raises(ValueError, match="2000"):
        srv.tool_discord_draft_reply({"channel_id": valid_id, "message": "x" * 2001})


def test_tool_error_sets_is_error_and_omits_traceback():
    resp = srv.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 42,
            "method": "tools/call",
            "params": {
                "name": "discord_channel_summarize",
                "arguments": {"channel_id": "../evil"},
            },
        }
    )
    assert resp["result"]["isError"] is True
    payload = json.loads(resp["result"]["content"][0]["text"])
    assert "snowflake" in payload["error"]
    assert "traceback" not in payload
