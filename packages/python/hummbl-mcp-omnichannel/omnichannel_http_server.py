"""Omnichannel ingress HTTP server -- stdlib only.

Replaces the original FastAPI/uvicorn implementation with
http.server.BaseHTTPRequestHandler + ThreadingHTTPServer.

Endpoints:
    POST /api/v1/webhooks/vapi/escalation  -- Vapi escalation webhook
    GET  /health                            -- health check
"""

import hmac
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from state import GovernanceState

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("omnichannel-ingress")

gov_state = GovernanceState()

_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 18795
MAX_BODY_BYTES = 1_048_576
WEBHOOK_SECRET_ENV = "OMNICHANNEL_WEBHOOK_SECRET"
_VALID_URGENCIES = frozenset({"low", "normal", "high", "critical"})


def _const_eq(given: str, expected: str) -> bool:
    """Constant-time compare safe for non-ASCII input."""
    return hmac.compare_digest(
        given.encode("utf-8", "surrogateescape"),
        expected.encode("utf-8", "surrogateescape"),
    )


def _extract_vapi_args(payload: dict) -> tuple[dict, str]:
    """Extract escalation arguments and tool_call_id from a Vapi or direct payload."""
    args: dict = {}
    tool_call_id = "unknown"

    if "issue_summary" in payload or "transcript_excerpt" in payload:
        return payload, tool_call_id

    message = payload.get("message")
    if isinstance(message, dict) and message.get("type") == "tool-calls":
        tool_list = message.get("toolWithToolCallList")
        if isinstance(tool_list, list):
            for item in tool_list:
                if not isinstance(item, dict):
                    continue
                tool_call = item.get("toolCall")
                if not isinstance(tool_call, dict):
                    continue
                if tool_call_id == "unknown" and isinstance(tool_call.get("id"), str):
                    tool_call_id = tool_call["id"]
                fn = tool_call.get("function")
                if isinstance(fn, dict) and fn.get("name") == "escalate_to_governance_gate":
                    raw_args = fn.get("arguments")
                    if isinstance(raw_args, dict):
                        args = raw_args
                    elif isinstance(raw_args, str):
                        try:
                            parsed = json.loads(raw_args)
                            if isinstance(parsed, dict):
                                args = parsed
                        except json.JSONDecodeError:
                            pass
                    if isinstance(tool_call.get("id"), str):
                        tool_call_id = tool_call["id"]
                    break
    return args, tool_call_id


class _Handler(BaseHTTPRequestHandler):
    """Request handler for omnichannel ingress."""

    def _send_json(self, status: int, body: dict) -> None:
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def _check_auth(self) -> int | None:
        """Return None when authorized, or HTTP error status (503/401) otherwise."""
        expected = os.environ.get(WEBHOOK_SECRET_ENV, "")
        if not expected:
            return 503
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer ") and _const_eq(auth[7:], expected):
            return None
        vapi_secret = self.headers.get("X-Vapi-Secret", "")
        if vapi_secret and _const_eq(vapi_secret, expected):
            return None
        return 401

    def _read_json_object(self) -> tuple[dict | None, int, str]:
        """Parse and bound the JSON object request body."""
        raw_len = self.headers.get("Content-Length", "0")
        try:
            content_length = int(raw_len)
        except ValueError:
            return None, 400, "Invalid Content-Length"
        if content_length < 0:
            return None, 400, "Invalid Content-Length"
        if content_length > MAX_BODY_BYTES:
            return None, 413, "Request body too large"
        raw = self.rfile.read(content_length) if content_length > 0 else b""
        try:
            payload = json.loads(raw) if raw else {}
        except (json.JSONDecodeError, ValueError):
            return None, 400, "Invalid JSON payload"
        if not isinstance(payload, dict):
            return None, 400, "JSON payload must be an object"
        return payload, 200, ""

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {"status": "healthy", "service": "omnichannel-ingress"})
        else:
            self._send_json(404, {"detail": "Not Found"})

    def do_POST(self) -> None:
        if self.path != "/api/v1/webhooks/vapi/escalation":
            self._send_json(404, {"detail": "Not Found"})
            return

        auth_err = self._check_auth()
        if auth_err is not None:
            detail = (
                "Webhook secret not configured"
                if auth_err == 503
                else "Unauthorized"
            )
            self._send_json(auth_err, {"detail": detail})
            return

        payload, status, err = self._read_json_object()
        if payload is None:
            self._send_json(status, {"detail": err})
            return

        logger.info("Received Vapi escalation webhook")
        args, tool_call_id = _extract_vapi_args(payload)

        if not args:
            logger.warning(
                "Could not extract expected tool arguments from payload. "
                "Falling back to raw stringification."
            )
            args = {
                "issue_summary": "Unknown External Escalation",
                "urgency": "high",
                "caller_context": "Vapi Raw Payload",
                "transcript_excerpt": json.dumps(payload),
            }

        raw_urgency = args.get("urgency", "high")
        urgency = raw_urgency.lower() if isinstance(raw_urgency, str) else "high"
        if urgency not in _VALID_URGENCIES:
            urgency = "high"

        content = (
            f"**Voice Escalation Request**\n"
            f"**Summary**: {args.get('issue_summary', 'N/A')}\n"
            f"**Specialist Area**: {args.get('specialist_area', 'General')}\n"
            f"**Caller Context**: {args.get('caller_context', 'N/A')}\n"
            f"**Troubleshooting Attempted**: {args.get('troubleshooting_attempted', 'N/A')}\n\n"
            f"**Transcript Excerpt**:\n{args.get('transcript_excerpt', 'N/A')}"
        )

        try:
            draft = gov_state.create_draft(
                target="triage_queue", urgency=urgency, content=content
            )
            logger.info("Created draft %s successfully.", draft.id)
        except Exception as e:  # noqa: BLE001 - HTTP boundary: return 500 on persistence failure
            logger.error("Failed to create draft: %s", e)
            self._send_json(500, {"detail": "Database write failed"})
            return

        self._send_json(
            200,
            {
                "results": [
                    {
                        "toolCallId": tool_call_id,
                        "result": (
                            "Ticket escalated successfully. A specialist from the "
                            "governance team will review it asynchronously."
                        ),
                    }
                ]
            },
        )

    def log_message(self, fmt: str, *args) -> None:
        # Route through logging instead of stderr
        logger.info(fmt % args)


def main() -> None:
    """Run the omnichannel ingress HTTP server."""
    bind_host = os.environ.get("OMNICHANNEL_BIND_HOST", _DEFAULT_HOST)
    server = ThreadingHTTPServer((bind_host, _DEFAULT_PORT), _Handler)
    logger.info("Omnichannel ingress listening on %s:%d", bind_host, _DEFAULT_PORT)
    server.serve_forever()


if __name__ == "__main__":
    main()
