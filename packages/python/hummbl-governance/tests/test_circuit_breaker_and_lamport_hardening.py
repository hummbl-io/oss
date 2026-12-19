"""Regression tests for CircuitBreaker and LamportClock numeric/type bounds."""

from __future__ import annotations

import pytest
from hummbl_governance.circuit_breaker import CircuitBreaker
from hummbl_governance.lamport_clock import LamportClock


def test_circuit_breaker_rejects_nonfinite_timeout_and_bool_params() -> None:
    for bad_thresh in (0, -1, True, False, 1.5):
        with pytest.raises(ValueError, match="failure_threshold"):
            CircuitBreaker(failure_threshold=bad_thresh)  # type: ignore[arg-type]

    for bad_timeout in (float("nan"), float("inf"), float("-inf"), -1.0, True, 10**400):
        with pytest.raises(ValueError, match="recovery_timeout"):
            CircuitBreaker(recovery_timeout=bad_timeout)  # type: ignore[arg-type]


def test_lamport_clock_rejects_bool_float_nan_and_negative_inputs() -> None:
    for bad_init in (-1, True, False, 1.5, float("nan")):
        with pytest.raises(ValueError, match="Initial clock value"):
            LamportClock(initial=bad_init)  # type: ignore[arg-type]

    for bad_delta in (-1, True, False, 1.5, float("nan")):
        with pytest.raises(ValueError, match="max_delta"):
            LamportClock(max_delta=bad_delta)  # type: ignore[arg-type]

    clock = LamportClock(initial=5, max_delta=10)
    for bad_remote in (-1, True, False, 2.5, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="Remote timestamp"):
            clock.receive(bad_remote)  # type: ignore[arg-type]
    assert clock.value == 5
