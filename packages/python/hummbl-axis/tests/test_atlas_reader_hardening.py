"""Regression tests for hummbl_axis.atlas_reader numeric and corrupt-JSON guards."""

from __future__ import annotations

from pathlib import Path

from hummbl_axis.atlas_reader import (
    _parse_confidence,
    extract_claimed_counts,
    load_json_inventory,
)


def test_parse_confidence_clamps_to_unit_interval() -> None:
    assert _parse_confidence("250") == 1.0
    assert _parse_confidence("85%") == 0.85
    assert _parse_confidence("0.42") == 0.42


def test_extract_claimed_counts_ignores_booleans_and_nonfinite_floats() -> None:
    inventory = {
        "verified": True,
        "stale": False,
        "repos": 12,
        "nan_top": float("nan"),
        "stats": {"ok": True, "inf_stat": float("inf"), "atoms": 42},
        "counts": {"enabled": False, "skills": 10},
    }
    claimed = extract_claimed_counts(inventory)
    assert claimed == {"repos": 12, "atoms": 42, "skills": 10}


def test_load_json_inventory_returns_empty_dict_on_corrupt_json(tmp_path: Path) -> None:
    bad = tmp_path / "corrupt.json"
    bad.write_text("{not valid json", encoding="utf-8")
    assert load_json_inventory(bad) == {}
