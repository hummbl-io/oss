# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Check the published operator lists and exercise the CLI with controlled edits."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from base120 import cli
from base120._doc_checks import check_operator_names
from base120.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
NAMES = {op.code: op.name for op in Engine().list()}


@pytest.mark.parametrize("filename", ["README.md", "llms.txt"])
def test_documented_operators(filename: str) -> None:
    text = (ROOT / filename).read_text(encoding="utf-8")
    assert len(NAMES) == 120
    assert not check_operator_names(filename, text, NAMES)
    # Check ranges independently of the individual labels.
    for family in Engine().families():
        last = Engine().family_codes(family)[-1]
        ranges = re.findall(rf"\b{family}1[–-]({family}\d+)\b", text)
        assert ranges and all(end == last for end in ranges), (family, ranges)


@pytest.mark.parametrize(
    "example",
    [
        "| **Decomposition** | DE | Tasks | DE5 Dimensional Reduction, DE8 Wrong |",
        "| **Decomposition** | DE | Tasks | What parts? | DE8 Wrong |",
        "DE5 Dimensional Reduction | DE8 Wrong",
        "Step 3 — DE8 (Wrong):",
        "Step 3 — DE8 (Wrong) :",
        '# Step 3 — DE8 (Wrong):\nprint(engine.prompt("DE8", "Plan"))',
    ],
)
def test_correct_list_does_not_mask_mislabeled_example(example: str) -> None:
    names = {"DE5": "Dimensional Reduction", "DE8": "Work Breakdown Structure"}
    doc = "- DE5 Dimensional Reduction\n- DE8 Work Breakdown Structure\n" + example
    assert not check_operator_names(
        "README.md", doc.replace("Wrong", names["DE8"]), names
    )
    errors = check_operator_names("README.md", doc, names)
    assert len(errors) == 1
    assert errors[0].startswith("README.md:3: DE8")
    assert "Wrong" in errors[0] and names["DE8"] in errors[0]


@pytest.mark.parametrize(
    "call",
    [
        'print(engine.prompt("P9", "Question"))',
        '# print(engine.prompt("P4", "Question"))',
        'print(other_engine.prompt("P4", "Question"))',
    ],
)
def test_same_code_must_be_used_in_prompt(call: str) -> None:
    text = (
        "- P4 Lens Shifting\n- P9 Cultural Lens Shifting\n"
        f"# Step 1 — P4 (Lens Shifting):\n{call}"
    )
    errors = check_operator_names(
        "README.md", text, {k: NAMES[k] for k in ("P4", "P9")}
    )
    assert len(errors) == 1 and "prompt for P4" in errors[0]


@pytest.mark.parametrize(
    "text",
    [
        "### Domain DE - Decomposition (DE1-DE20)\n- P4 Lens Shifting",
        "### Decomposition (DE) — DE1–DE20\n- P4 Lens Shifting",
        "- P4 Lens Shifting\n| **Decomposition** | DE | Tasks | P4 Lens Shifting |",
    ],
)
def test_valid_pair_in_wrong_family(text: str) -> None:
    errors = check_operator_names("README.md", text, NAMES)
    assert any("P4 does not belong to family DE" in error for error in errors)


@pytest.mark.parametrize("code", ["P99", "IN999"])
def test_unknown_codes_in_prose(code: str) -> None:
    text = f"- P1 First Principles Framing\nUse {code} next."
    errors = check_operator_names("llms.txt", text, {"P1": NAMES["P1"]})
    assert len(errors) == 1 and code in errors[0]


def test_missing_and_duplicate_entries_are_local_to_each_listing() -> None:
    names = {"DE5": NAMES["DE5"], "DE8": NAMES["DE8"]}
    text = (
        "- DE5 Dimensional Reduction\n- DE5 Dimensional Reduction\n"
        "DE8 Work Breakdown Structure | DE5 Dimensional Reduction"
    )
    errors = check_operator_names("README.md", text, names)
    assert any("duplicate DE5" in error for error in errors)
    assert any("list missing DE8" in error for error in errors)


def test_arrow_and_whitespace_variants() -> None:
    text = "- RE16 Retrospective  →  Prospective Loop"
    assert not check_operator_names("llms.txt", text, {"RE16": NAMES["RE16"]})


def test_verify_docs_rejects_one_bad_copy(tmp_path, monkeypatch, capsys) -> None:
    # Simulate a source tree with the complete registry still present elsewhere.
    monkeypatch.setattr(cli, "__file__", str(tmp_path / "base120" / "cli.py"))
    for filename in ("README.md", "llms.txt"):
        text = (ROOT / filename).read_text(encoding="utf-8")
        (tmp_path / filename).write_text(text, encoding="utf-8")
    readme = tmp_path / "README.md"
    text = readme.read_text(encoding="utf-8")
    readme.write_text(
        text.replace("DE8 Work Breakdown Structure", "DE8 Dimensional Reduction", 1),
        encoding="utf-8",
    )
    assert cli.main(["verify-docs"]) == 1
    out = capsys.readouterr().out
    assert "README.md:" in out and "DE8" in out and "Work Breakdown Structure" in out
