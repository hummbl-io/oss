"""Regression tests for Open Brain HTTP server auth and request-body hardening."""

from __future__ import annotations

import io
import json
from typing import Any

from hummbl_cognition.server import MAX_REQUEST_BODY, _make_handler


class _FakeState:
    def __init__(self) -> None:
        self.reindex_calls = 0
        self.consolidate_calls: list[bool] = []
        self.ingest_calls: list[list[Any]] = []

    def status(self) -> dict[str, Any]:
        return {"ok": True}

    def reindex(self) -> dict[str, Any]:
        self.reindex_calls += 1
        return {"reindexed": True}

    def consolidate(self, *, dry_run: bool = False) -> dict[str, Any]:
        self.consolidate_calls.append(dry_run)
        return {"dry_run": dry_run}

    def ingest(self, entries: list[Any]) -> dict[str, Any]:
        self.ingest_calls.append(entries)
        return {"ingested": len(entries)}


def _invoke(
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
    auth_token: str | None = "secret-token",
    state: _FakeState | None = None,
) -> tuple[int, dict[str, str], dict[str, Any]]:
    st = state if state is not None else _FakeState()
    handler_cls = _make_handler(st, auth_token=auth_token)  # type: ignore[arg-type]
    handler = handler_cls.__new__(handler_cls)
    handler.path = path
    handler.headers = dict(headers or {})
    handler.rfile = io.BytesIO(body)
    handler.wfile = io.BytesIO()
    status_holder: list[int] = []
    resp_headers: dict[str, str] = {}

    def _send_response(code: int, _message: str | None = None) -> None:
        status_holder.append(code)

    def _send_header(key: str, val: str) -> None:
        resp_headers[key] = val

    def _end_headers() -> None:
        return None

    handler.send_response = _send_response
    handler.send_header = _send_header
    handler.end_headers = _end_headers

    if method == "GET":
        handler.do_GET()
    else:
        handler.do_POST()

    return status_holder[0], resp_headers, json.loads(handler.wfile.getvalue().decode("utf-8"))


def test_non_ascii_authorization_returns_401_without_crash() -> None:
    status, headers, payload = _invoke(
        "GET",
        "/status",
        headers={"Authorization": "Bearer \u00e9-non-ascii"},
    )
    assert status == 401
    assert payload == {"error": "unauthorized"}
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("Cache-Control") == "no-store"


def test_oversized_body_returns_413_and_blocks_reindex() -> None:
    state = _FakeState()
    status, _, payload = _invoke(
        "POST",
        "/reindex",
        headers={
            "Authorization": "Bearer secret-token",
            "Content-Length": str(MAX_REQUEST_BODY + 1),
        },
        state=state,
    )
    assert status == 413
    assert "too large" in payload["error"]
    assert state.reindex_calls == 0


def test_invalid_or_negative_content_length_returns_400() -> None:
    for bad_len in ("not-a-number", "-5"):
        state = _FakeState()
        status, _, payload = _invoke(
            "POST",
            "/reindex",
            headers={
                "Authorization": "Bearer secret-token",
                "Content-Length": bad_len,
            },
            state=state,
        )
        assert status == 400
        assert "Content-Length" in payload["error"]
        assert state.reindex_calls == 0


def test_non_object_json_body_returns_400() -> None:
    for raw in (b"[]", b"null", b'"hello"', b"42"):
        status, _, payload = _invoke(
            "POST",
            "/search",
            headers={
                "Authorization": "Bearer secret-token",
                "Content-Length": str(len(raw)),
            },
            body=raw,
        )
        assert status == 400
        assert "object" in payload["error"]


def test_ingest_rejects_non_list_entries() -> None:
    state = _FakeState()
    raw = json.dumps({"entries": "not-a-list"}).encode("utf-8")
    status, _, payload = _invoke(
        "POST",
        "/ingest",
        headers={
            "Authorization": "Bearer secret-token",
            "Content-Length": str(len(raw)),
        },
        body=raw,
        state=state,
    )
    assert status == 400
    assert "entries" in payload["error"]
    assert state.ingest_calls == []


def test_consolidate_rejects_non_bool_dry_run() -> None:
    state = _FakeState()
    raw = json.dumps({"dry_run": "false"}).encode("utf-8")
    status, _, payload = _invoke(
        "POST",
        "/consolidate",
        headers={
            "Authorization": "Bearer secret-token",
            "Content-Length": str(len(raw)),
        },
        body=raw,
        state=state,
    )
    assert status == 400
    assert "dry_run" in payload["error"]
    assert state.consolidate_calls == []


def test_valid_authorized_requests_succeed() -> None:
    state = _FakeState()
    status, headers, payload = _invoke("GET", "/health", auth_token=None, state=state)
    assert status == 200
    assert payload == {"status": "ok"}
    assert headers.get("X-Content-Type-Options") == "nosniff"

    raw = json.dumps({"dry_run": True}).encode("utf-8")
    status, _, payload = _invoke(
        "POST",
        "/consolidate",
        headers={
            "Authorization": "Bearer secret-token",
            "Content-Length": str(len(raw)),
        },
        body=raw,
        state=state,
    )
    assert status == 200
    assert payload == {"dry_run": True}
    assert state.consolidate_calls == [True]
