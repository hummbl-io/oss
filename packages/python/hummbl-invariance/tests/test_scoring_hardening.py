"""Regression tests for hummbl_invariance.scoring non-finite value guards."""

from __future__ import annotations

import pytest
from hummbl_invariance.scoring import kappa, kendall_tau_b, verdict_for


def test_kappa_returns_none_on_nonfinite_inputs() -> None:
    assert kappa(float("nan"), 0.5) is None
    assert kappa(0.8, float("nan")) is None
    assert kappa(float("inf"), 0.5) is None
    assert kappa(0.8, float("-inf")) is None


def test_kendall_tau_b_rejects_nan_and_infinity() -> None:
    with pytest.raises(ValueError, match="finite"):
        kendall_tau_b([1.0, float("nan"), 3.0], [1.0, 2.0, 3.0])
    with pytest.raises(ValueError, match="finite"):
        kendall_tau_b([1.0, 2.0, 3.0], [1.0, float("inf"), 3.0])


def test_verdict_for_maps_nonfinite_scores_to_untested() -> None:
    assert verdict_for(float("nan"), 0.8, 0.5) == "untested"
    assert verdict_for(float("inf"), 0.8, 0.5) == "untested"
    assert verdict_for(float("-inf"), 0.8, 0.5) == "untested"
