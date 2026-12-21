"""Tests for the shared MCP stdio dispatcher."""

import io
import json

from hummbl_mcp_stdio import PROTOCOL_VERSION, handle_request, serve_stdio

TOOLS = [
    {
        "name": "echo",
        "description": "Echo args",
        "inputSchema": {"type": "object", "properties": {"msg": {"type": "string"}}},
    }
]


def _echo(args: dict) -> dict:
    return {"content": [{"type": "text", "text": args.get("msg", "")}]}


def _boom(args: dict) -> dict:
    raise RuntimeError("kaput")


HANDLERS = {"echo": _echo, "boom": _boom}
KW = {"server_name": "test-server", "server_version": "0.0.1", "tools": TOOLS, "handlers": HANDLERS}


def _req(method, params=None, req_id=1):
    r = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        r["params"] = params
    return r


class TestHandleRequest:
    def test_initialize(self):
        res = handle_request(_req("initialize"), **KW)
        assert res["result"]["protocolVersion"] == PROTOCOL_VERSION
        assert res["result"]["serverInfo"] == {"name": "test-server", "version": "0.0.1"}
        assert res["result"]["capabilities"] == {"tools": {}}

    def test_tools_list(self):
        res = handle_request(_req("tools/list"), **KW)
        assert res["result"]["tools"] == TOOLS

    def test_tools_call_success(self):
        res = handle_request(
            _req("tools/call", {"name": "echo", "arguments": {"msg": "hi"}}), **KW
        )
        assert res["result"]["content"][0]["text"] == "hi"

    def test_tools_call_unknown_tool(self):
        res = handle_request(_req("tools/call", {"name": "nope"}), **KW)
        assert res["error"]["code"] == -32601
        assert "Tool not found" in res["error"]["message"]

    def test_tools_call_handler_exception_returns_error_content(self):
        res = handle_request(_req("tools/call", {"name": "boom"}), **KW)
        assert res["result"]["isError"] is True
        raw_text = res["result"]["content"][0]["text"]
        payload = json.loads(raw_text)
        assert "RuntimeError" in payload["error"]
        assert "kaput" in payload["error"]
        assert "traceback" not in payload
        assert "Traceback" not in raw_text

    def test_initialize_negotiates_supported_version_and_falls_back(self):
        res_stateless = handle_request(
            _req("initialize", {"protocolVersion": "2026-07-28"}), **KW
        )
        assert res_stateless["result"]["protocolVersion"] == "2026-07-28"

        res_unknown = handle_request(
            _req("initialize", {"protocolVersion": "1999-01-01"}), **KW
        )
        assert res_unknown["result"]["protocolVersion"] == PROTOCOL_VERSION

    def test_server_discover_returns_stateless_descriptor(self):
        res = handle_request(_req("server/discover"), **KW)
        assert res["result"]["protocolVersion"] == "2026-07-28"
        assert res["result"]["serverInfo"] == {"name": "test-server", "version": "0.0.1"}
        assert res["result"]["capabilities"] == {"tools": {}}
        assert res["result"]["tools"] == TOOLS

    def test_arbitrary_notifications_without_id_return_none(self):
        for method in ("notifications/cancelled", "notifications/progress"):
            res = handle_request({"jsonrpc": "2.0", "method": method, "params": {}}, **KW)
            assert res is None

    def test_unknown_method(self):
        res = handle_request(_req("resources/list"), **KW)
        assert res["error"]["code"] == -32601


class TestServeStdio:
    def test_roundtrip_and_malformed_lines(self):
        stdin = io.StringIO(
            "not json\n"
            + json.dumps(_req("initialize", req_id=1))
            + "\n\n"
            + json.dumps(_req("tools/call", {"name": "echo", "arguments": {"msg": "yo"}}, req_id=2))
            + "\n"
        )
        stdout = io.StringIO()
        serve_stdio(stdin=stdin, stdout=stdout, **KW)
        lines = [json.loads(l) for l in stdout.getvalue().strip().splitlines()]
        assert len(lines) == 3
        assert lines[0] == {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "Parse error"},
        }
        assert lines[1]["result"]["serverInfo"]["name"] == "test-server"
        assert lines[2]["result"]["content"][0]["text"] == "yo"

    def test_unhashable_tool_name_and_non_dict_params_return_32602(self):
        res_name = handle_request(_req("tools/call", {"name": ["bad"]}), **KW)
        assert res_name["error"]["code"] == -32602

        res_args = handle_request(
            _req("tools/call", {"name": "echo", "arguments": ["bad"]}), **KW
        )
        assert res_args["error"]["code"] == -32602

        res_params = handle_request(_req("tools/call", ["bad"]), **KW)
        assert res_params["error"]["code"] == -32602

        res_method = handle_request({"jsonrpc": "2.0", "id": 9, "method": 123}, **KW)
        assert res_method["error"]["code"] == -32600

    def test_notifications_initialized_and_ping_in_serve_stdio(self):
        stdin = io.StringIO(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
            + "\n"
            + json.dumps(_req("ping", req_id=3))
            + "\n"
        )
        stdout = io.StringIO()
        serve_stdio(stdin=stdin, stdout=stdout, **KW)
        lines = [json.loads(line) for line in stdout.getvalue().strip().splitlines()]
        assert len(lines) == 1
        assert lines[0] == {"jsonrpc": "2.0", "id": 3, "result": {}}
