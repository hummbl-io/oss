"""Regression tests for CostGovernor and ConvergenceDetector numeric/window bounds."""

from __future__ import annotations

import pytest

from hummbl_governance.convergence_guard import ConvergenceDetector
from hummbl_governance.cost_governor import CostGovernor


def test_cost_governor_rejects_invalid_caps_and_retention() -> None:
    for bad in (float("nan"), float("inf"), -1.0, True, 10**400):
        with pytest.raises(ValueError, match="soft_cap"):
            CostGovernor(":memory:", soft_cap=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="hard_cap"):
            CostGovernor(":memory:", hard_cap=bad)  # type: ignore[arg-type]

    for bad_ret in (-1, True, 1.5):
        with pytest.raises(ValueError, match="retention_days"):
            CostGovernor(":memory:", retention_days=bad_ret)  # type: ignore[arg-type]


def test_cost_governor_record_usage_rejects_bool_float_tokens_and_overflow() -> None:
    gov = CostGovernor(":memory:")
    with pytest.raises(ValueError, match="cost"):
        gov.record_usage("p", "m", 10, 5, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="cost"):
        gov.record_usage("p", "m", 10, 5, 10**400)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="tokens_in"):
        gov.record_usage("p", "m", True, 5, 0.1)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="tokens_out"):
        gov.record_usage("p", "m", 10, 1.5, 0.1)  # type: ignore[arg-type]


def test_convergence_detector_rejects_invalid_threshold_and_window_size() -> None:
    for bad_t in (float("nan"), float("inf"), -0.1, 1.5, True, 10**400):
        with pytest.raises(ValueError, match="threshold"):
            ConvergenceDetector(threshold=bad_t)  # type: ignore[arg-type]

    for bad_w in (0, -5, True, 10.5):
        with pytest.raises(ValueError, match="window_size"):
            ConvergenceDetector(window_size=bad_w)  # type: ignore[arg-type]

    det = ConvergenceDetector(threshold=0.3, window_size=10)
    det.record("a1", "read_data")
    with pytest.raises(ValueError, match="threshold"):
        det.check("a1", threshold=float("nan"))
