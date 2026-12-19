#!/usr/bin/env python3
import json
import os
import re
import sys
import traceback
import urllib.error
import urllib.request

SERVER_NAME = "discord"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2024-11-05"
REQUEST_TIMEOUT_SECONDS = 15
_SNOWFLAKE_RE = re.compile(r"^[0-9]{15,22}$")


def _validate_channel_id(channel_id: object) -> str:
    """Validate Discord channel_id as a numeric snowflake to prevent API path traversal."""
    if not isinstance(channel_id, str) or not _SNOWFLAKE_RE.match(channel_id):
        raise ValueError(
            "channel_id must be a numeric Discord snowflake (15-22 digits)"
        )
    return channel_id


def _validate_limit(limit: object) -> int:
    """Validate Discord message fetch limit (1..100, non-boolean int)."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 100):
        raise ValueError("limit must be an integer between 1 and 100")
    return limit


def discord_api_request(endpoint: str, method: str = "GET", data: dict | None = None) -> dict:
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        raise ValueError("DISCORD_BOT_TOKEN environment variable is required.")

    url = f"https://discord.com/api/v10{endpoint}"
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", f"Bot {token}")
    req.add_header("User-Agent", "HummblMCP/1.0")

    if data is not None:
        req.add_header("Content-Type", "application/json")
        req.data = json.dumps(data).encode("utf-8")

    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # nosec B310 - URL is hardcoded to https://discord.com/api/v10
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Discord API Error {e.code}: {error_body}") from e
    except Exception as e:
        raise RuntimeError(f"Request failed: {e}") from e


def tool_discord_channel_summarize(args: dict) -> dict:
    channel_id = _validate_channel_id(args.get("channel_id"))
    limit = _validate_limit(args.get("limit", 50))

    messages = discord_api_request(f"/channels/{channel_id}/messages?limit={limit}")

    formatted_messages = []
    for msg in reversed(messages):
        author = msg.get("author", {}).get("username", "Unknown")
        content = msg.get("content", "")
        formatted_messages.append(f"[{author}]: {content}")

    return {
        "content": [
            {
                "type": "text",
                "text": "\n".join(formatted_messages) or "No messages found.",
            }
        ]
    }


def tool_discord_draft_reply(args: dict) -> dict:
    channel_id = _validate_channel_id(args.get("channel_id"))
    message = args.get("message")

    if not isinstance(message, str) or not message.strip():
        raise ValueError("message must be a non-empty string")
    if len(message) > 2000:
        raise ValueError("message exceeds Discord 2000-character limit")

    # In a true RSI loop, this might post to a dedicated #drafts channel,
    # or just post directly if authorized. For now, we post directly as the bot.
    result = discord_api_request(
        f"/channels/{channel_id}/messages", method="POST", data={"content": message}
    )

    return {
        "content": [
            {
                "type": "text",
                "text": f"Successfully drafted/posted message with ID: {result.get('id')}",
            }
        ]
    }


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
                        "name": "discord_channel_summarize",
                        "description": "Fetch recent messages from a Discord channel for triage/summarization.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "channel_id": {
                                    "type": "string",
                                    "description": "The Discord channel ID",
                                },
                                "limit": {
                                    "type": "integer",
                                    "description": "Number of messages to fetch (default 50)",
                                },
                            },
                            "required": ["channel_id"],
                        },
                    },
                    {
                        "name": "discord_draft_reply",
                        "description": "Draft or post a reply to a Discord channel.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "channel_id": {
                                    "type": "string",
                                    "description": "The Discord channel ID to post to",
                                },
                                "message": {
                                    "type": "string",
                                    "description": "The message content to draft/post",
                                },
                            },
                            "required": ["channel_id", "message"],
                        },
                    },
                ]
            },
        }
    elif method == "tools/call":
        params = request.get("params")
        if not isinstance(params, dict):
            params = {}
        tool_name = params.get("name")
        args = params.get("arguments")
        if not isinstance(args, dict):
            args = {}

        try:
            if tool_name == "discord_channel_summarize":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": tool_discord_channel_summarize(args),
                }
            elif tool_name == "discord_draft_reply":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": tool_discord_draft_reply(args),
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
        except Exception as e:  # noqa: BLE001 - tool boundary: serialize error into MCP error content
            print(f"discord-mcp: tool error: {e}\n{traceback.format_exc()}", file=sys.stderr)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps({"error": str(e)}),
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
        except json.JSONDecodeError:
            continue
        try:
            res = handle_request(req)
            sys.stdout.write(json.dumps(res) + "\n")
            sys.stdout.flush()
        except Exception as e:  # noqa: BLE001 - protocol loop boundary: report and continue
            print(f"discord-mcp: request handling failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
