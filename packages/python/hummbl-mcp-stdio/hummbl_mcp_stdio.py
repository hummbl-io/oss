"""Minimal JSON-RPC stdio dispatcher for HUMMBL MCP shim servers.

Extracted from the hand-rolled loops duplicated across the
``hummbl-mcp-*`` shim packages. Each shim declares its tool list and a
``{tool_name: handler}`` mapping; this module owns the MCP protocol
plumbing (``initialize``, ``tools/list``, ``tools/call``), response
shaping, and the stdin read loop.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
MODERN_PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_PROTOCOL_VERSIONS = (MODERN_PROTOCOL_VERSION, PROTOCOL_VERSION)
_META_PROTOCOL_VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
_META_SERVER_INFO_KEY = "io.modelcontextprotocol/serverInfo"

Handler = Callable[[dict], dict]


def _result(req_id: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id: Any, code: int, message: str, data: dict | None = None) -> dict:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _tool_error_result(exc: Exception) -> dict:
    return {
        "isError": True,
        "content": [
            {
                "type": "text",
                "text": json.dumps({"error": f"{type(exc).__name__}: {exc}"}),
            }
        ],
    }


def _handle_tools_call(
    req_id: Any,
    params: Any,
    handlers: dict[str, Handler],
    *,
    is_modern: bool = False,
) -> dict:
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _error(req_id, -32602, "Invalid params: params must be an object")
    tool_name = params.get("name")
    if not isinstance(tool_name, str) or not tool_name:
        return _error(req_id, -32602, "Invalid params: tool name must be a non-empty string")
    raw_args = params.get("arguments")
    if raw_args is None:
        args: dict = {}
    elif isinstance(raw_args, dict):
        args = raw_args
    else:
        return _error(req_id, -32602, "Invalid params: arguments must be an object")
    handler = handlers.get(tool_name)
    if handler is None:
        return _error(req_id, -32601, f"Tool not found: {tool_name}")
    try:
        out = dict(handler(args))
    except Exception as exc:  # noqa: BLE001 - protocol boundary: report, don't crash
        out = _tool_error_result(exc)
    if is_modern:
        out["resultType"] = "complete"
    return _result(req_id, out)


def handle_request(
    request: dict,
    *,
    server_name: str,
    server_version: str,
    tools: list[dict],
    handlers: dict[str, Handler],
) -> dict | None:
    """Dispatch one JSON-RPC request against the declared tool surface."""
    if not isinstance(request, dict):
        return _error(None, -32600, "Invalid Request")
    req_id = request.get("id")
    method = request.get("method")
    if not isinstance(method, str) or not method:
        return _error(req_id, -32600, "Invalid Request: method must be a non-empty string")

    if "id" not in request or method == "notifications/initialized":
        return None

    params = request.get("params")
    meta = params.get("_meta") if isinstance(params, dict) else None
    is_modern = False
    if isinstance(meta, dict) and _META_PROTOCOL_VERSION_KEY in meta:
        meta_ver = meta[_META_PROTOCOL_VERSION_KEY]
        if not isinstance(meta_ver, str) or meta_ver not in SUPPORTED_PROTOCOL_VERSIONS:
            return _error(
                req_id,
                -32022,
                f"Unsupported protocol version: {meta_ver}",
                data={
                    "requested": meta_ver,
                    "supported": list(SUPPORTED_PROTOCOL_VERSIONS),
                },
            )
        is_modern = meta_ver == MODERN_PROTOCOL_VERSION

    if method == "initialize":
        return _result(
            req_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": server_name, "version": server_version},
            },
        )
    if method == "server/discover":
        return _result(
            req_id,
            {
                "resultType": "complete",
                "supportedVersions": list(SUPPORTED_PROTOCOL_VERSIONS),
                "capabilities": {"tools": {}},
                "tools": tools,
                "ttlMs": 0,
                "cacheScope": "private",
                "_meta": {
                    _META_SERVER_INFO_KEY: {
                        "name": server_name,
                        "version": server_version,
                    }
                },
            },
        )
    if method == "ping":
        return _result(req_id, {"resultType": "complete"} if is_modern else {})
    if method == "tools/list":
        if is_modern:
            return _result(
                req_id,
                {
                    "resultType": "complete",
                    "tools": tools,
                    "ttlMs": 0,
                    "cacheScope": "private",
                },
            )
        return _result(req_id, {"tools": tools})
    if method == "tools/call":
        return _handle_tools_call(req_id, params, handlers, is_modern=is_modern)
    return _error(req_id, -32601, f"Method not found: {method}")


def serve_stdio(
    *,
    server_name: str,
    server_version: str,
    tools: list[dict],
    handlers: dict[str, Handler],
    stdin=None,
    stdout=None,
) -> None:
    """Run the newline-delimited JSON-RPC loop until stdin closes.

    Malformed JSON lines emit a JSON-RPC -32700 Parse error and processing
    continues so one bad request cannot kill the server.
    """
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            try:
                stdout.write(json.dumps(_error(None, -32700, "Parse error")) + "\n")
                stdout.flush()
            except OSError:
                continue
            continue
        try:
            res = handle_request(
                req,
                server_name=server_name,
                server_version=server_version,
                tools=tools,
                handlers=handlers,
            )
            if res is not None:
                stdout.write(json.dumps(res) + "\n")
                stdout.flush()
        except OSError:
            continue
