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

    def test_initialize_remains_legacy_protocol_version(self):
        for proposed in ("2026-07-28", "1999-01-01"):
            res = handle_request(_req("initialize", {"protocolVersion": proposed}), **KW)
            assert res["result"]["protocolVersion"] == PROTOCOL_VERSION

    def test_server_discover_returns_stateless_descriptor(self):
        res = handle_request(_req("server/discover"), **KW)
        result = res["result"]
        assert result["resultType"] == "complete"
        assert result["supportedVersions"] == ["2026-07-28", "2024-11-05"]
        assert result["capabilities"] == {"tools": {}}
        assert result["tools"] == TOOLS
        assert result["ttlMs"] == 0
        assert result["cacheScope"] == "private"
        assert result["_meta"]["io.modelcontextprotocol/serverInfo"] == {
            "name": "test-server",
            "version": "0.0.1",
        }

    def test_modern_meta_shapes_tools_call_list_and_ping_while_legacy_meta_keeps_legacy_shape(self):
        legacy_ok = handle_request(
            _req("tools/call", {"name": "echo", "arguments": {"msg": "hi"}}), **KW
        )
        assert "resultType" not in legacy_ok["result"]

        # Advertised legacy version in _meta must be accepted and preserve legacy shapes.
        legacy_meta = {"io.modelcontextprotocol/protocolVersion": "2024-11-05"}
        legacy_meta_call = handle_request(
            _req("tools/call", {"name": "echo", "arguments": {"msg": "hi"}, "_meta": legacy_meta}),
            **KW,
        )
        assert "error" not in legacy_meta_call
        assert "resultType" not in legacy_meta_call["result"]
        assert handle_request(_req("ping", {"_meta": legacy_meta}), **KW)["result"] == {}
        assert handle_request(_req("tools/list", {"_meta": legacy_meta}), **KW)["result"] == {
            "tools": TOOLS
        }

        modern_meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
        modern_ok = handle_request(
            _req(
                "tools/call",
                {"name": "echo", "arguments": {"msg": "hi"}, "_meta": modern_meta},
            ),
            **KW,
        )
        assert modern_ok["result"]["resultType"] == "complete"
        assert modern_ok["result"]["content"][0]["text"] == "hi"

        modern_err = handle_request(
            _req("tools/call", {"name": "boom", "_meta": modern_meta}), **KW
        )
        assert modern_err["result"]["resultType"] == "complete"
        assert modern_err["result"]["isError"] is True

        modern_ping = handle_request(_req("ping", {"_meta": modern_meta}), **KW)
        assert modern_ping["result"] == {"resultType": "complete"}

        modern_list = handle_request(_req("tools/list", {"_meta": modern_meta}), **KW)
        assert modern_list["result"] == {
            "resultType": "complete",
            "tools": TOOLS,
            "ttlMs": 0,
            "cacheScope": "private",
        }

    def test_unsupported_modern_meta_version_returns_32022_before_dispatch(self):
        called = []

        def _spy(args: dict) -> dict:
            called.append(args)
            return {"content": [{"type": "text", "text": "ok"}]}

        kw = {**KW, "handlers": {"spy": _spy}}
        bad_meta = {"io.modelcontextprotocol/protocolVersion": "2099-01-01"}
        for method, params in (
            ("tools/call", {"name": "spy", "arguments": {}, "_meta": bad_meta}),
            ("tools/list", {"_meta": bad_meta}),
            ("server/discover", {"_meta": bad_meta}),
        ):
            res = handle_request(_req(method, params), **kw)
            assert res["error"]["code"] == -32022
            assert res["error"]["data"] == {
                "requested": "2099-01-01",
                "supported": ["2026-07-28", "2024-11-05"],
            }
        assert called == []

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
