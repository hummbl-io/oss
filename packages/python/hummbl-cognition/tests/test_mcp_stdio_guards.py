# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Protocol guard tests: non-dict JSON-RPC payloads must not kill serve_stdio."""

import io
import json

import pytest

from hummbl_cognition import mcp_cognitive_state, mcp_working_memory

MODULES = [mcp_cognitive_state, mcp_working_memory]


@pytest.mark.parametrize("srv", MODULES, ids=lambda m: m.__name__)
def test_non_dict_payloads_get_invalid_request(srv, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            '123\n[1, 2]\n{"jsonrpc": "2.0", "id": 7, "method": "initialize"}\n'
        ),
    )
    srv.serve_stdio()
    out = [
        json.loads(line)
        for line in capsys.readouterr().out.splitlines()
        if line.strip()
    ]
    errors = [m for m in out if "error" in m]
    assert len(errors) == 2
    assert all(e["error"]["code"] == -32600 for e in errors)
    assert any(m.get("id") == 7 and "result" in m for m in out)


@pytest.mark.parametrize("srv", MODULES, ids=lambda m: m.__name__)
def test_non_dict_params_normalized(srv, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            '{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": [1, 2]}\n'
        ),
    )
    srv.serve_stdio()
    out = [
        json.loads(line)
        for line in capsys.readouterr().out.splitlines()
        if line.strip()
    ]
    assert len(out) == 1
    assert out[0].get("id") == 3
