#!/usr/bin/env python3
import json
import os
import re
import subprocess
import sys
import traceback

SERVER_NAME = "hummbl-mcp-signal"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2024-11-05"
CLI_TIMEOUT_SECONDS = 30
_E164_RE = re.compile(r"^\+[0-9]{1,15}$")


def _validate_target(target: object) -> str:
    """Validate Signal recipient as a '+' followed by digits (blocks CLI flag injection)."""
    if not isinstance(target, str) or not _E164_RE.match(target):
        raise ValueError(
            "target must be an E.164 phone number (e.g. +1234567890)"
        )
    return target


def _validate_content(content: object) -> str:
    """Validate Signal message content is a non-empty string without NUL bytes."""
    if not isinstance(content, str) or not content.strip():
        raise ValueError("content must be a non-empty string")
    if "\x00" in content:
        raise ValueError("content must not contain NUL bytes")
    return content


def get_signal_config() -> tuple[str, str]:
    config_dir = os.environ.get("SIGNAL_CONFIG_DIR")
    account = os.environ.get("SIGNAL_ACCOUNT")

    if not config_dir or not account:
        raise ValueError(
            "SIGNAL_CONFIG_DIR and SIGNAL_ACCOUNT environment variables are required."
        )
    return config_dir, account


def run_signal_cli(args: list[str]) -> str:
    config_dir, account = get_signal_config()
    cmd = ["signal-cli", "--config", config_dir, "-u", account, "-o", "json", *args]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=CLI_TIMEOUT_SECONDS,
            check=True,
        )
        return result.stdout.strip()
    except FileNotFoundError as exc:
        raise RuntimeError("signal-cli not found on PATH. Install it first.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"signal-cli timed out after {CLI_TIMEOUT_SECONDS}s"
        ) from exc
    except subprocess.CalledProcessError as e:
        raise RuntimeError(
            f"signal-cli error (code {e.returncode}): {e.stderr.strip()}"
        ) from e


def tool_signal_send_message(args: dict) -> dict:
    raw_target = args.get("target")
    raw_content = args.get("content")
    if not raw_target or not raw_content:
        raise ValueError("target and content are required")
    target = _validate_target(raw_target)
    content = _validate_content(raw_content)

    # Send message: signal-cli send -m "message" -- recipient
    run_signal_cli(["send", "-m", content, "--", target])

    return {
        "content": [{"type": "text", "text": f"Successfully sent message to {target}"}]
    }


def tool_signal_receive_messages(args: dict) -> dict:
    # Receive messages: signal-cli receive
    # This pulls pending messages and clears them from the server queue for this device
    output = run_signal_cli(["receive"])

    return {"content": [{"type": "text", "text": output or "No new messages."}]}


def handle_request(request: dict) -> dict:
    if not isinstance(request, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request"},
        }
    req_id = request.get("id")
    method = request.get("method")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }
    elif method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "signal_send_message",
                        "description": "Send a secure message via Signal to a specific recipient (phone number).",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "target": {
                                    "type": "string",
                                    "description": "The recipient's phone number (e.g. +1234567890)",
                                },
                                "content": {
                                    "type": "string",
                                    "description": "The message text to send",
                                },
                            },
                            "required": ["target", "content"],
                        },
                    },
                    {
                        "name": "signal_receive_messages",
                        "description": "Pull recent unread messages from Signal for this device link.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {},
                            "required": [],
                        },
                    },
                ]
            },
        }
    elif method == "tools/call":
        params = request.get("params", {})
        if not isinstance(params, dict):
            params = {}
        tool_name = params.get("name")
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            args = {}

        try:
            if tool_name == "signal_send_message":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": tool_signal_send_message(args),
                }
            elif tool_name == "signal_receive_messages":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": tool_signal_receive_messages(args),
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32601,
                        "message": f"Tool not found: {tool_name}",
                    },
                }
        except Exception as e:  # noqa: BLE001 - tool boundary: surface handler failure as error result
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {"error": str(e), "traceback": traceback.format_exc()}
                            ),
                        }
                    ],
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            res = handle_request(req)
            sys.stdout.write(json.dumps(res) + "\n")
            sys.stdout.flush()
        except Exception as e:  # noqa: BLE001 - protocol loop boundary: report and continue
            print(f"signal-mcp: request handling failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
