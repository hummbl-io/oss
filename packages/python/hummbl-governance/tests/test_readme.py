# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""The README is the PyPI page, so its examples must run and its links must work there.

Examples fenced as ``python`` are executed. Use ``py`` for a fragment that
cannot run by itself.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
EXAMPLES = re.findall(r"^```python\n(.*?)^```", README, re.S | re.M)
REPO = re.compile(
    r"https://(?:github\.com/hummbl-io/oss/blob|raw\.githubusercontent\.com/hummbl-io/oss)"
    r"/main/packages/python/hummbl-governance/([^)#\s]+)"
)


def _run(code: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    path = os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH", "")]))
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": path},
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize("code", EXAMPLES, ids=[f"example-{i}" for i in range(1, len(EXAMPLES) + 1)])
def test_example_runs(code: str, tmp_path: Path) -> None:
    result = _run(code, tmp_path)
    assert result.returncode == 0, result.stderr


def test_first_example_prints_what_the_readme_shows(tmp_path: Path) -> None:
    shown = re.search(r"^```text\n(.*?)^```", README, re.S | re.M)
    assert shown is not None
    assert _run(EXAMPLES[0], tmp_path).stdout == shown.group(1)


def test_links_are_absolute() -> None:
    targets = re.findall(r"\]\(([^)\s]+)\)", README)
    relative = [t for t in targets if not t.startswith(("https://", "http://", "#", "mailto:"))]
    assert relative == [], "PyPI cannot resolve relative links"


def test_links_into_this_package_exist() -> None:
    targets = REPO.findall(README)
    assert targets
    assert [t for t in targets if not (ROOT / t).exists()] == []
