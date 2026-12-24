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

"""Security regression tests for hummbl-mcp-voice."""

from __future__ import annotations

import pytest
import voice_mcp_server as srv


def test_call_id_path_traversal_blocked_before_http(monkeypatch, tmp_path):
    monkeypatch.setenv("VAPI_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setenv("VAPI_PRIVATE_API_KEY", "test-key")

    def _must_not_open(*_a, **_k):
        raise AssertionError("urlopen must not be called for invalid call_id")

    monkeypatch.setattr(srv.urllib.request, "urlopen", _must_not_open)
    for bad_id in ("../assistant/123", "abc?foo=1", "abc/def", "a b"):
        with pytest.raises(ValueError, match="call_id"):
            srv.tool_voice_retrieve_call_logs({"call_id": bad_id})
        with pytest.raises(ValueError, match="call_id"):
            srv.tool_voice_download_recording({"call_id": bad_id})


def test_output_path_traversal_blocked(monkeypatch, tmp_path):
    out_dir = tmp_path / "sandbox"
    out_dir.mkdir()
    monkeypatch.setenv("VAPI_OUTPUT_DIR", str(out_dir))
    monkeypatch.setenv("VAPI_PRIVATE_API_KEY", "test-key")

    outside = tmp_path / "escaped.wav"
    for bad_out in ("../escaped.wav", str(outside), "bad\x00.wav"):
        with pytest.raises(ValueError):
            srv.tool_voice_retrieve_call_logs(
                {"call_id": "call_123", "output_path": bad_out}
            )
        with pytest.raises(ValueError):
            srv.tool_voice_download_recording(
                {"call_id": "call_123", "output_path": bad_out}
            )
    assert not outside.exists()
