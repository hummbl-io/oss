# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression tests for base120.engine and base120.models input validation."""

from __future__ import annotations

import pytest

from base120.engine import Engine
from base120.models import ApplyResult


def test_engine_get_handles_unhashable_and_non_str() -> None:
    engine = Engine()
    assert engine.get(["P1"]) is None  # type: ignore[arg-type]
    assert engine.get(None) is None  # type: ignore[arg-type]
    assert engine.get(123) is None  # type: ignore[arg-type]


def test_engine_list_rejects_non_str_family() -> None:
    engine = Engine()
    with pytest.raises(ValueError, match="family"):
        engine.list(family=123)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_n", [-1, True, False, 1.5, "5"])
def test_engine_select_rejects_invalid_n(bad_n: object) -> None:
    engine = Engine()
    with pytest.raises(ValueError, match="n must be"):
        engine.select("how to design a system", n=bad_n)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_conf", [-0.1, 1.1, float("nan"), float("inf"), float("-inf"), 10**400, -(10**400), True, False, "0.5"]
)
def test_engine_record_and_apply_result_reject_invalid_confidence(bad_conf: object) -> None:
    engine = Engine()
    with pytest.raises(ValueError, match="confidence"):
        engine.record("P1", "prob", "rec", bad_conf)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="confidence"):
        ApplyResult(
            code="P1",
            name="First Principles Framing",
            problem="prob",
            recommendation="rec",
            confidence=bad_conf,  # type: ignore[arg-type]
        )
