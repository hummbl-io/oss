# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression tests for BaseBenchmark config validation, metric finite guards, and median."""

from __future__ import annotations

from typing import Dict

import pytest
from hummbl_governance.benchmark import BaseBenchmark, BenchmarkConfig


class _FixedBenchmark(BaseBenchmark):
    def __init__(self, config: BenchmarkConfig, sequence: list[float]) -> None:
        super().__init__(config)
        self._seq = list(sequence)
        self._idx = 0

    def run_single_iteration(self) -> Dict[str, float]:
        val = self._seq[self._idx % len(self._seq)]
        self._idx += 1
        return {"score": val}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"iterations": 0},
        {"iterations": True},
        {"iterations": 1.5},
        {"warmup_iterations": -1},
        {"warmup_iterations": True},
        {"confidence_level": float("nan")},
        {"confidence_level": 0.0},
        {"confidence_level": 1.0},
        {"confidence_level": True},
        {"bootstrap_samples": 0},
        {"bootstrap_samples": False},
        {"bootstrap_samples": 10.5},
    ],
)
def test_validate_config_rejects_invalid_types_and_bounds(kwargs):
    bench = _FixedBenchmark(BenchmarkConfig(**kwargs), [1.0])
    with pytest.raises(ValueError):
        bench.setup()


def test_even_length_median_is_averaged():
    bench = _FixedBenchmark(
        BenchmarkConfig(iterations=4, warmup_iterations=0, bootstrap_samples=50),
        [1.0, 2.0, 3.0, 4.0],
    )
    res = bench.run()
    assert res.metrics["score"].median == 2.5


def test_nonfinite_metric_iteration_does_not_poison_statistics():
    bench = _FixedBenchmark(
        BenchmarkConfig(iterations=3, warmup_iterations=0, bootstrap_samples=50),
        [1.0, float("nan"), 3.0],
    )
    res = bench.run()
    assert res.metrics["score"].values == [1.0, 3.0]
    assert res.metrics["score"].mean == 2.0
