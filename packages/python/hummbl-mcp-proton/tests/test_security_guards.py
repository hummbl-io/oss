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

"""Security regression tests for hummbl-mcp-proton."""

from __future__ import annotations

import proton_mcp_server as srv


def test_mail_search_rejects_zero_negative_limit_and_crlf_query(monkeypatch):
    def _must_not_connect():
        raise AssertionError("get_imap_client must not be called on invalid input")

    monkeypatch.setattr(srv, "get_imap_client", _must_not_connect)
    for bad in (
        {"query": "ALL", "limit": 0},
        {"query": "ALL", "limit": -5},
        {"query": "ALL", "limit": 1000},
        {"query": "ALL", "limit": True},
        {"query": "ALL\r\nLOGOUT", "limit": 5},
    ):
        res = srv.tool_proton_mail_search(bad)
        assert "error" in res
        assert "traceback" not in res


def test_mail_send_blocks_crlf_header_injection(monkeypatch):
    def _must_not_connect():
        raise AssertionError("get_smtp_client must not be called on CRLF input")

    monkeypatch.setattr(srv, "get_smtp_client", _must_not_connect)
    res_to = srv.tool_proton_mail_send(
        {"to": "a@example.com\r\nBcc: evil@example.com", "subject": "hi", "body": "x"}
    )
    assert "error" in res_to
    res_subj = srv.tool_proton_mail_send(
        {"to": "a@example.com", "subject": "hi\nX-Injected: 1", "body": "x"}
    )
    assert "error" in res_subj


def test_drive_list_blocks_flag_injection_and_calendar_bounds_days(monkeypatch):
    def _must_not_run(*_a, **_k):
        raise AssertionError("subprocess.run must not be called on invalid input")

    monkeypatch.setattr(srv.subprocess, "run", _must_not_run)
    for bad_path in ("--delete", "-f", "", "/a\nb"):
        res = srv.tool_proton_drive_list({"path": bad_path})
        assert "error" in res

    for bad_days in (0, -3, 9999, True):
        res = srv.tool_proton_calendar_events({"days": bad_days})
        assert "error" in res
