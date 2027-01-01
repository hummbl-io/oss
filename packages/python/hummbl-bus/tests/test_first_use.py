# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""What a new user meets first: the README quick start and the bridge command."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from hummbl_bus import bridge_server

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def _block(language: str) -> str:
    match = re.search(rf"^```{language}\n(.*?)^```", README.split("## Quick start", 1)[1], re.S | re.M)
    assert match
    return match.group(1)


def _run(args: list[str], cwd: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BUS_", "COORDINATION_BUS", "FM_"))}
    env.update(PYTHONPATH=str(ROOT / "src"), HOME=str(cwd), USERPROFILE=str(cwd), **extra)
    return subprocess.run([sys.executable, *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=60)


def test_readme_python_example_posts_a_message(tmp_path: Path) -> None:
    result = _run(["-c", _block("python")], tmp_path)
    assert result.returncode == 0, result.stderr
    assert "alice\tbob\tSTATUS\tBuild finished" in result.stdout


def test_readme_command_line_example_posts_a_message(tmp_path: Path) -> None:
    (tmp_path / "agents.json").write_text(_block("json"), encoding="utf-8")
    post = ["-m", "hummbl_bus.bus_writer", "alice", "bob", "STATUS", "Build finished", "--bus"]
    post.append(str(tmp_path / "bus.tsv"))

    refused = _run(post, tmp_path)
    assert refused.returncode != 0
    assert "Set BUS_AGENT_REGISTRY to a JSON file" in refused.stderr

    result = _run(post, tmp_path, BUS_AGENT_REGISTRY="agents.json")
    assert result.returncode == 0, result.stderr
    assert "alice\tbob\tSTATUS\tBuild finished" in (tmp_path / "bus.tsv").read_text(encoding="utf-8")


def test_bridge_command_reads_its_options() -> None:
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts["hummbl-bus-bridge"] == "hummbl_bus.bridge_server:main"


def test_bridge_help_does_not_start_a_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge_server, "run_server", lambda **_: pytest.fail("server started"))
    with pytest.raises(SystemExit) as stop:
        bridge_server.main(["--help"])
    assert stop.value.code == 0


def test_bridge_passes_its_options_on(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(bridge_server, "run_server", lambda **options: calls.append(options))
    assert bridge_server.main(["--port", "9999"]) == 0
    assert calls == [{"port": 9999, "bind_all": False}]


def test_bridge_start_up_text_prints_on_any_console(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class FakeServer:
        def __init__(self, *_: object) -> None: ...

        def serve_forever(self) -> None: ...

    monkeypatch.setattr(bridge_server, "ThreadingHTTPServer", FakeServer)
    monkeypatch.setattr(bridge_server, "get_tailscale_ip", lambda: None)
    monkeypatch.setattr(bridge_server, "_load_bridge_credentials", lambda: None)
    bridge_server.run_server()
    text = capsys.readouterr().out
    assert "FAIL-CLOSED" in text
    assert text.isascii()
