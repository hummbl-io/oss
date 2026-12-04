"""Unit tests for hummbl_cognition.hrsi_bridge_server input and auth boundaries."""

from __future__ import annotations

import io
import json
from email.message import Message

import pytest

from hummbl_cognition.hrsi_bridge_server import HRSIBridgeHandler


class _HarnessHandler(HRSIBridgeHandler):
    """In-memory BaseHTTPRequestHandler harness without opening sockets."""

    def __init__(self, path: str, headers: dict[str, str], body: bytes) -> None:
        self.path = path
        self.client_address = ("127.0.0.1", 12345)
        self.headers = Message()
        for k, v in headers.items():
            self.headers[k] = v
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status_code: int | None = None
        self.response_headers: dict[str, str] = {}

    def send_response(self, code: int, message: str | None = None) -> None:
        self.status_code = code

    def send_header(self, keyword: str, value: str) -> None:
        self.response_headers[keyword.lower()] = value

    def end_headers(self) -> None:
        return None

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        self.status_code = code

    def json_body(self) -> dict:
        return json.loads(self.wfile.getvalue().decode("utf-8"))


def test_negative_content_length_rejected_with_400(monkeypatch):
    monkeypatch.setenv("HRSI_BRIDGE_TOKEN", "test-bridge-token")
    h = _HarnessHandler(
        "/hrsi",
        {"Authorization": "Bearer test-bridge-token", "Content-Length": "-1"},
        b'{"cogstate":"AVAILABLE"}',
    )
    h.do_POST()
    assert h.status_code == 400
    assert "non-negative" in h.json_body()["error"]


def test_non_dict_json_body_rejected_with_400(monkeypatch):
    monkeypatch.setenv("HRSI_BRIDGE_TOKEN", "test-bridge-token")
    payload = b'["not", "an", "object"]'
    h = _HarnessHandler(
        "/hrsi",
        {"Authorization": "Bearer test-bridge-token", "Content-Length": str(len(payload))},
        payload,
    )
    h.do_POST()
    assert h.status_code == 400
    assert "JSON object" in h.json_body()["error"]


def test_boolean_score_rejected_with_400(monkeypatch):
    monkeypatch.setenv("HRSI_BRIDGE_TOKEN", "test-bridge-token")
    payload = json.dumps({
        "cogstate": "AVAILABLE",
        "safety": True,
        "mattering": 4,
        "connection": 4,
        "hule": "calm",
    }).encode("utf-8")
    h = _HarnessHandler(
        "/hrsi",
        {"Authorization": "Bearer test-bridge-token", "Content-Length": str(len(payload))},
        payload,
    )
    h.do_POST()
    assert h.status_code == 400
    assert "not boolean" in h.json_body()["error"]


def test_missing_credentials_fails_closed_with_503(monkeypatch):
    monkeypatch.delenv("HRSI_BRIDGE_TOKEN", raising=False)
    monkeypatch.delenv("HRSI_BRIDGE_TOKEN_FILE", raising=False)
    payload = b"{}"
    h = _HarnessHandler("/hrsi", {"Content-Length": str(len(payload))}, payload)
    h.do_POST()
    assert h.status_code == 503
