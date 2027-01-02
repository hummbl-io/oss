# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Run the README examples for selection, the CLI, and the ledger."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from base120 import cli
from base120.engine import Engine

ROOT = Path(__file__).resolve().parents[1]


def _run_example(tmp_path: Path, heading: str, inspect: str = "") -> str:
    section = (
        (ROOT / "README.md").read_text(encoding="utf-8").split(heading + "\n", 1)[1]
    )
    example = re.search(r"^```python\n(.*?)^```", section, re.DOTALL | re.MULTILINE)
    assert example
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"}
    result = subprocess.run(
        [sys.executable, "-c", example.group(1) + "\n" + inspect],
        cwd=tmp_path,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_first_example_runs(tmp_path: Path) -> None:
    stdout = _run_example(tmp_path, "### Core API")
    assert stdout.startswith("Point-of-View Anchoring\nP\n")
    assert (tmp_path / "base120-ledger.jsonl").exists()


def test_selection_example_runs(tmp_path: Path) -> None:
    _run_example(tmp_path, "### Engine methods")


def test_cli_transcript_matches_generated_output(capsys) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = (
        readme.split("### CLI examples", 1)[1]
        .split("```bash\n", 1)[1]
        .split("```", 1)[0]
    )
    examples = block.split("$ base120 ")[1:]
    assert examples
    for example in examples:
        command, _, output = example.partition("\n")
        args = shlex.split(command)
        assert args[0] in {"get", "prompt"}
        assert cli.main(args) == 0
        assert capsys.readouterr().out.strip() == output.strip()


def test_registry_example_shows_the_lookup_results() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    labels = re.findall(r'print\(models\["(\w+)"\]\["name"\]\)\s*# → (.+)', readme)
    assert labels
    engine = Engine()
    for code, name in labels:
        assert engine.get(code).name == name


def test_ledger_example_links_the_observation_to_the_full_record(
    tmp_path: Path,
) -> None:
    stdout = _run_example(
        tmp_path,
        "## Ledger",
        "import json\nprint(json.dumps([application, observation]))",
    )
    application, observation = json.loads(stdout)
    assert application["evidence_id"] == observation["evidence_id"]
    assert application["problem"] and application["metadata"]["reasoning"]
    assert observation["outcome"]

    summary = json.loads((tmp_path / "decisions.jsonl").read_text(encoding="utf-8"))
    assert set(summary) == {"id", "time", "state", "drift"}
    assert summary["id"] == application["code"] != application["evidence_id"]
    assert summary["state"] == application["recommendation"]
    assert summary["drift"] == round(1 - application["confidence"], 6)
