# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression tests for OutputValidator and HealthProbe input bounds."""

from __future__ import annotations

import pytest
from hummbl_governance.health_probe import HealthCollector, HealthProbe, HealthReport, ProbeResult
from hummbl_governance.output_validator import BlocklistFilter, LengthBounds


@pytest.mark.parametrize("bad", [True, False, 1.5, float("nan"), -1])
def test_length_bounds_rejects_bool_float_and_negative_values(bad) -> None:
    with pytest.raises(ValueError, match="min_chars"):
        LengthBounds(min_chars=bad, max_chars=100)
    with pytest.raises(ValueError, match="max_chars"):
        LengthBounds(min_chars=0, max_chars=bad)


def test_blocklist_filter_rejects_bare_str_and_empty_term() -> None:
    with pytest.raises(TypeError, match="terms"):
        BlocklistFilter("secret")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="non-empty"):
        BlocklistFilter(["ok", ""])


def test_probe_result_and_health_report_validate_bool_and_latency() -> None:
    with pytest.raises(TypeError, match="healthy"):
        ProbeResult(name="db", healthy="false")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="latency_ms"):
        ProbeResult(name="db", healthy=True, latency_ms=float("nan"))
    with pytest.raises(ValueError, match="latency_ms"):
        ProbeResult(name="db", healthy=True, latency_ms=-1.0)
    with pytest.raises(TypeError, match="overall_healthy"):
        HealthReport(overall_healthy="true", probes=[])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="duration_ms"):
        HealthReport(overall_healthy=True, probes=[], duration_ms=float("inf"))


def test_health_collector_handles_invalid_probe_return_type() -> None:
    class _BrokenProbe(HealthProbe):
        @property
        def name(self) -> str:
            return "broken"

        def check(self) -> ProbeResult:
            return None  # type: ignore[return-value]

    report = HealthCollector([_BrokenProbe()]).check_all()
    assert report.overall_healthy is False
    assert len(report.probes) == 1
    assert report.probes[0].healthy is False
    assert "invalid result type" in report.probes[0].message
