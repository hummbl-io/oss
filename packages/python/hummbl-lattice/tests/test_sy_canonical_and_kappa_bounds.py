"""Regression tests for SY='Systems' and Fleiss kappa eligible denominator/filters (FW-FV-LATTICE-01)."""
from __future__ import annotations

from hummbl_lattice.kappa import KappaCalculator
from hummbl_lattice.models import FAMILY_NAMES


def test_sy_family_name_is_systems_not_synthesis() -> None:
    assert FAMILY_NAMES["SY"] == "Systems"


def test_kappa_denominator_skips_singleton_items_and_filters_ambiguous_outliers() -> None:
    calc = KappaCalculator()
    ratings = [
        {"item_id": "i1", "rater_id": "r1", "classification": "reasoning_operator", "confidence": 1.0},
        {"item_id": "i1", "rater_id": "r2", "classification": "reasoning_operator", "confidence": 1.0},
        {"item_id": "i2", "rater_id": "r1", "classification": "domain_knowledge", "confidence": 1.0},
        {"item_id": "i2", "rater_id": "r2", "classification": "domain_knowledge", "confidence": 1.0},
        {"item_id": "singleton", "rater_id": "r1", "classification": "reasoning_operator", "confidence": 1.0},
    ]
    res = calc._compute(ratings)
    assert res.p_observed == 1.0
    assert res.ambiguous_items == []
    assert res.outlier_raters == []
