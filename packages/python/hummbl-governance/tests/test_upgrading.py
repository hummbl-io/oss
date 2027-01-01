# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""The examples in docs/UPGRADING.md must run, and its advice must work."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pytest
from hummbl_governance.kernel import Kernel, KernelPanic
from hummbl_governance.kernel.doctrine_engine import DoctrineEngine

ROOT = Path(__file__).resolve().parents[1]
GUIDE = (ROOT / "docs" / "UPGRADING.md").read_text(encoding="utf-8")
SECTIONS = re.split(r"^## ", GUIDE, flags=re.M)[1:]
EXAMPLES = [
    pytest.param(code, id=f"{section.splitlines()[0]}-{number}")
    for section in SECTIONS
    for number, code in enumerate(re.findall(r"^```python\n(.*?)^```", section, re.S | re.M))
]


def test_every_step_has_an_example() -> None:
    steps = [section for section in SECTIONS if section.startswith("Step ")]
    assert len(steps) >= 2
    assert all("```python" in step for step in steps)


@pytest.mark.parametrize("code", EXAMPLES)
def test_example_runs_twice(code: str, tmp_path: Path) -> None:
    path = os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH", "")]))
    for _ in range(2):  # An existing install already has saved state.
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": path},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr


def test_own_verifier_can_refuse_a_second_use(tmp_path: Path) -> None:
    kernel = Kernel.boot(tmp_path / "state")
    kernel.identity.register("operator", trust_tier="OWNER")
    used: set[str] = set()

    def once(receipt: dict) -> bool:
        if receipt["receipt_id"] in used or not kernel.verify_promotion_receipt(receipt):
            return False
        used.add(receipt["receipt_id"])
        return True

    engine = DoctrineEngine(tmp_path / "doctrine", receipt_verifier=once)
    approval = kernel.create_receipt("operator", "PROMOTE")
    kernel.store_receipt(approval)
    engine.promote("playground", "sandbox", {"id": "a"}, asdict(approval))
    with pytest.raises(KernelPanic, match="failed verification"):
        engine.promote("playground", "sandbox", {"id": "b"}, asdict(approval))
