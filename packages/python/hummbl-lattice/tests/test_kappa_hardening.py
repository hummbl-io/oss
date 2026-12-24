# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression tests for hummbl_lattice.kappa hardening."""

from __future__ import annotations

from pathlib import Path

import pytest
from hummbl_lattice.kappa import KappaCalculator, _interpret_kappa


@pytest.mark.parametrize("bad_k", [float("nan"), float("inf"), float("-inf"), True, False])
def test_interpret_kappa_handles_nonfinite_and_bool(bad_k):
    assert _interpret_kappa(bad_k) == "undefined"


def test_load_ratings_handles_empty_or_invalid_confidence(tmp_path: Path):
    csv_path = tmp_path / "ratings.csv"
    csv_path.write_text(
        "item_id,rater_id,classification,confidence,language,item_language\n"
        "i1,r1,reasoning_operator,,,\n"
        "i1,r2,reasoning_operator,bad,,\n",
        encoding="utf-8",
    )
    calc = KappaCalculator()
    result = calc.compute(csv_path)
    assert result.n_items == 1
    assert result.kappa == 1.0


def test_per_item_agreement_does_not_count_unknown_as_domain_knowledge():
    calc = KappaCalculator()
    items = calc._per_item_agreement(
        [
            {"item_id": "i1", "rater_id": "r1", "classification": "reasoning_operator"},
            {"item_id": "i1", "rater_id": "r2", "classification": "unknown_label"},
            {"item_id": "i1", "rater_id": "r3", "classification": "unknown_label"},
        ]
    )
    assert len(items) == 1
    assert items[0].reasoning_count == 1
    assert items[0].knowledge_count == 0
    assert items[0].majority == "reasoning_operator"
