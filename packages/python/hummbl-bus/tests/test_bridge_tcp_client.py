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

"""Unit tests for hummbl_bus.bridge_tcp_client."""

from __future__ import annotations

import socket
import sys
import threading
from unittest.mock import MagicMock, patch

import pytest

from hummbl_bus import bridge_tcp_client


def test_post_to_tcp_bridge_sends_escaped_five_column_tsv() -> None:
    received = bytearray()
    ready = threading.Event()
    port_holder: list[int] = []

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port_holder.append(srv.getsockname()[1])

    def accept_once() -> None:
        ready.set()
        conn, _ = srv.accept()
        with conn:
            while chunk := conn.recv(4096):
                received.extend(chunk)
        srv.close()

    t = threading.Thread(target=accept_once, daemon=True)
    t.start()
    ready.wait(timeout=5)

    ok = bridge_tcp_client.post_to_tcp_bridge(
        "127.0.0.1",
        port_holder[0],
        "agy",
        "all",
        "STATUS",
        "line1\tcol2\r\nline2",
    )
    t.join(timeout=5)

    assert ok is True
    line = received.decode("utf-8")
    assert line.endswith("\n")
    parts = line[:-1].split("\t")
    assert len(parts) == 5
    assert parts[0].endswith("Z")
    assert parts[1:5] == ["agy", "all", "STATUS", r"line1 col2\nline2"]


def test_post_to_tcp_bridge_returns_false_on_socket_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_sock = MagicMock()
    mock_sock.connect.side_effect = OSError("connection refused")
    with patch("hummbl_bus.bridge_tcp_client.socket.socket", return_value=mock_sock):
        ok = bridge_tcp_client.post_to_tcp_bridge("127.0.0.1", 9999, "agy", "all", "STATUS", "hi")

    assert ok is False
    assert "connection refused" in capsys.readouterr().err


def test_main_cli_parses_args_and_exits_with_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int, str, str, str, str]] = []

    def fake_ok(*args: object) -> bool:
        calls.append(args)  # type: ignore[arg-type]
        return True

    monkeypatch.setattr(bridge_tcp_client, "post_to_tcp_bridge", fake_ok)
    monkeypatch.setattr(
        sys,
        "argv",
        ["bridge_tcp_client", "127.0.0.1", "8123", "agy", "codex", "STATUS", "hello", "world"],
    )
    with pytest.raises(SystemExit) as exc:
        bridge_tcp_client.main()
    assert exc.value.code == 0
    assert calls == [("127.0.0.1", 8123, "agy", "codex", "STATUS", "hello world")]

    monkeypatch.setattr(bridge_tcp_client, "post_to_tcp_bridge", lambda *a: False)
    with pytest.raises(SystemExit) as exc2:
        bridge_tcp_client.main()
    assert exc2.value.code == 1
