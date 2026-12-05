"""Regression tests for hummbl_intel posture and fusion input bounds."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from hummbl_intel.fusion import EstimativeProbability, FusedFinding
from hummbl_intel.posture import (
    CollectionPostureReport,
    DisciplinePosture,
    PostureStatus,
    SurfaceStatus,
)
from hummbl_intel.taxonomy import IntelligenceDiscipline


def test_compute_overall_returns_black_when_all_disciplines_black() -> None:
    report = CollectionPostureReport()
    report.add_discipline(
        DisciplinePosture(
            discipline=IntelligenceDiscipline.SIGINT,
            status=PostureStatus.BLACK,
        )
    )
    report.add_discipline(
        DisciplinePosture(
            discipline=IntelligenceDiscipline.OSINT,
            status=PostureStatus.BLACK,
        )
    )
    assert report.compute_overall() == PostureStatus.BLACK


@pytest.mark.parametrize("bad_hours", [0, -1.0, float("nan"), float("inf"), True])
def test_surface_status_rejects_invalid_stale_threshold(bad_hours) -> None:
    with pytest.raises(ValueError, match="stale_threshold_hours"):
        SurfaceStatus(name="bus", stale_threshold_hours=bad_hours)


@pytest.mark.parametrize("bad_count", [-1, True, False, 1.5])
def test_surface_status_rejects_invalid_event_count(bad_count) -> None:
    with pytest.raises(ValueError, match="event_count"):
        SurfaceStatus(name="bus", event_count=bad_count)


def test_surface_status_is_stale_handles_naive_datetime() -> None:
    naive_old = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=48)
    surface = SurfaceStatus(
        name="bus", last_collection=naive_old, stale_threshold_hours=24.0
    )
    assert surface.is_stale() is True


@pytest.mark.parametrize(
    "bad_conf", [-0.1, 1.1, float("nan"), float("inf"), True, False]
)
def test_fused_finding_rejects_invalid_confidence(bad_conf) -> None:
    with pytest.raises(ValueError, match="confidence"):
        FusedFinding(
            conclusion="x",
            probability=EstimativeProbability.LIKELY,
            confidence=bad_conf,
        )
