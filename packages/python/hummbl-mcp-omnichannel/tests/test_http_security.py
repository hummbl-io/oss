# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Security regression tests for omnichannel_http_server."""

from __future__ import annotations

import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import omnichannel_http_server as http_srv
import pytest

from state import GovernanceState


@pytest.fixture
def live_server(tmp_path, monkeypatch):
    monkeypatch.setattr(http_srv, "gov_state", GovernanceState(db_path=str(tmp_path / "gov.db")))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), http_srv._Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv.server_port
    srv.shutdown()
    srv.server_close()


def _post(port: int, body: bytes, headers: dict[str, str] | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    conn.request("POST", "/api/v1/webhooks/vapi/escalation", body=body, headers=hdrs)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    return resp.status, json.loads(raw)


def test_webhook_fails_closed_without_secret_and_rejects_bad_token(live_server, monkeypatch):
    monkeypatch.delenv(http_srv.WEBHOOK_SECRET_ENV, raising=False)
    status, _ = _post(live_server, b"{}")
    assert status == 503

    monkeypatch.setenv(http_srv.WEBHOOK_SECRET_ENV, "top-secret")
    status_no_auth, _ = _post(live_server, b"{}")
    assert status_no_auth == 401
    status_bad, _ = _post(live_server, b"{}", {"Authorization": "Bearer wrong"})
    assert status_bad == 401


def test_webhook_rejects_invalid_content_length_and_non_object_json(live_server, monkeypatch):
    monkeypatch.setenv(http_srv.WEBHOOK_SECRET_ENV, "top-secret")
    for bad_cl, expected in (("-1", 400), ("abc", 400), (str(http_srv.MAX_BODY_BYTES + 1), 413)):
        conn = http.client.HTTPConnection("127.0.0.1", live_server, timeout=5)
        conn.putrequest("POST", "/api/v1/webhooks/vapi/escalation")
        conn.putheader("Authorization", "Bearer top-secret")
        conn.putheader("Content-Length", bad_cl)
        conn.endheaders()
        resp = conn.getresponse()
        resp.read()
        conn.close()
        assert resp.status == expected

    status_arr, _ = _post(live_server, b"[1, 2]", {"X-Vapi-Secret": "top-secret"})
    assert status_arr == 400


def test_webhook_handles_empty_tool_list_and_non_string_urgency(live_server, monkeypatch):
    monkeypatch.setenv(http_srv.WEBHOOK_SECRET_ENV, "top-secret")
    payload = json.dumps(
        {
            "issue_summary": "Needs review",
            "urgency": None,
            "message": {"type": "tool-calls", "toolWithToolCallList": []},
        }
    ).encode("utf-8")
    status, body = _post(live_server, payload, {"Authorization": "Bearer top-secret"})
    assert status == 200
    assert body["results"][0]["toolCallId"] == "unknown"


def test_d1_sync_requires_env_config_and_dispatcher_detects_tool_errors(monkeypatch):
    import dispatcher
    import omnichannel_d1_sync as d1

    for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_D1_DATABASE_ID"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValueError, match="CLOUDFLARE_ACCOUNT_ID"):
        d1._get_d1_config()

    assert dispatcher._is_mcp_tool_error({"id": "1", "result": {"isError": True}}) is True
    assert (
        dispatcher._is_mcp_tool_error(
            {"id": "1", "result": {"content": [{"type": "text", "text": '{"error": "cli down"}'}]}}
        )
        is True
    )
    assert (
        dispatcher._is_mcp_tool_error(
            {"id": "1", "result": {"content": [{"type": "text", "text": "Successfully sent"}]}}
        )
        is False
    )
