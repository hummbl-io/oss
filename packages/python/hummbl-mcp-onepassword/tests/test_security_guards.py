# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Security regression tests for hummbl-mcp-onepassword."""

from __future__ import annotations

import json

import onepassword_mcp_server as srv_mod
from onepassword_mcp_server import OnePasswordServer


def test_flag_injection_and_multi_field_blocked_before_op_invocation(monkeypatch):
    def _must_not_run(*_args, **_kwargs):
        raise AssertionError("_run_op must not be invoked for invalid arguments")

    monkeypatch.setattr(srv_mod, "_run_op", _must_not_run)
    server = OnePasswordServer()

    for bad_args in (
        {"title": "--format=json", "vault": "api-keys", "field": "credential"},
        {"title": "My Key", "vault": "api-keys", "field": "--reveal"},
        {"title": "My Key", "vault": "api-keys", "field": "credential,password"},
        {"title": "My\nKey", "vault": "api-keys", "field": "credential"},
        {"title": 123, "vault": "api-keys", "field": "credential"},
    ):
        res = server.handle_tools_call("onepassword_get", bad_args)
        assert res.get("isError") is True

    res_fields = server.handle_tools_call(
        "onepassword_fields", {"title": "--reveal", "vault": "api-keys"}
    )
    assert res_fields.get("isError") is True


def test_call_fields_stops_at_urls_and_notes_sections(monkeypatch):
    sample_stdout = (
        "ID: abc123\n"
        "Fields:\n"
        "  credential:  [use 'op item get ... --reveal' to reveal]\n"
        "  username:    bot-svc\n"
        "URLs:\n"
        "  https://secret-internal.example:8443/path\n"
        "Notes:\n"
        "  recovery_hint: do not parse as field\n"
    )
    monkeypatch.setattr(srv_mod, "_run_op", lambda _args: (0, sample_stdout, ""))
    server = OnePasswordServer()
    res = server.handle_tools_call(
        "onepassword_fields", {"title": "API Key", "vault": "api-keys"}
    )
    assert not res.get("isError")
    parsed = json.loads(res["content"][0]["text"])
    assert [f["name"] for f in parsed] == ["credential", "username"]


def test_non_dict_tool_arguments_returns_invalid_params():
    server = OnePasswordServer()
    resp = server.dispatch(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "onepassword_vaults", "arguments": ["not", "a", "dict"]},
        }
    )
    assert resp is not None
    assert resp["error"]["code"] == -32602
