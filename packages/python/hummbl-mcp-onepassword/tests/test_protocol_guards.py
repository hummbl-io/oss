# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Protocol guard tests: non-dict JSON-RPC payloads must not kill run()."""

import io
import json

from onepassword_mcp_server import OnePasswordServer


def _run(payload: str) -> list[dict]:
    inp = io.StringIO(payload)
    out = io.StringIO()
    OnePasswordServer().run(stdin=inp, stdout=out)
    return [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]


def test_non_dict_payloads_get_invalid_request():
    msgs = _run('123\n[1, 2]\n{"jsonrpc": "2.0", "id": 7, "method": "initialize"}\n')
    errors = [m for m in msgs if "error" in m]
    assert len(errors) == 2
    assert all(e["error"]["code"] == -32600 for e in errors)
    assert any(m.get("id") == 7 and "result" in m for m in msgs)


def test_non_dict_params_and_method_normalized():
    msgs = _run(
        '{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": [1, 2]}\n'
        '{"jsonrpc": "2.0", "id": 4, "method": 5}\n'
    )
    assert len(msgs) == 2
    assert all(m.get("id") in (3, 4) for m in msgs)
