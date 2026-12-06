"""Regression tests for hummbl_garage.svg escaping/bounds and goodhart bounds."""

from __future__ import annotations

from dataclasses import replace
import xml.etree.ElementTree as ET

import pytest

from hummbl_garage import Garage, LiveryPreset, WatchFace
from hummbl_garage.goodhart import GamingDetector, TaskOutcome
from hummbl_garage.svg import (
    render_api_gauge_svg,
    render_failure_state_svg,
    render_livery_swatch_svg,
    render_watch_face_svg,
)


def test_svg_renderers_escape_untrusted_text_and_handle_empty_paint_codes() -> None:
    xss = '"><script>alert(1)</script>'
    livery = LiveryPreset(
        id="x",
        name=xss,
        era=xss,
        origin=xss,
        primary="#111111",
        secondary="#222222",
        accent="#333333",
        typography="sans",
        paint_codes=[],
        description=xss,
    )
    livery_svg = render_livery_swatch_svg(livery)
    assert "<script>" not in livery_svg
    assert ET.fromstring(livery_svg).tag.endswith("svg")

    gauge_svg = render_api_gauge_svg(750, xss)
    assert "<script>" not in gauge_svg
    assert ET.fromstring(gauge_svg).tag.endswith("svg")

    face = WatchFace(state=xss, trust_tier=xss, current_task=xss)
    face_svg = render_watch_face_svg(face)
    assert "<script>" not in face_svg
    assert ET.fromstring(face_svg).tag.endswith("svg")

    state = replace(Garage().failure_states()[0], name=xss, icon=xss)
    state_svg = render_failure_state_svg(state)
    assert "<script>" not in state_svg
    assert ET.fromstring(state_svg).tag.endswith("svg")


@pytest.mark.parametrize("bad_dim", [0, -10, True, float("nan")])
def test_svg_renderers_reject_invalid_dimensions_and_score(bad_dim) -> None:
    with pytest.raises(ValueError, match="size"):
        render_watch_face_svg(WatchFace(), size=bad_dim)
    with pytest.raises(ValueError, match="width"):
        render_api_gauge_svg(500, "A", width=bad_dim)
    with pytest.raises(ValueError, match="api_score"):
        render_api_gauge_svg(float("nan"), "A")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_score", [-0.1, 10.1, float("nan"), float("inf"), True])
def test_goodhart_rejects_invalid_quality_score_and_thresholds(bad_score) -> None:
    with pytest.raises(ValueError, match="human_quality_score"):
        TaskOutcome("agy", "t1", "2026-12-04T00:00:00Z", True, bad_score)
    with pytest.raises(ValueError, match="divergence_threshold"):
        GamingDetector(divergence_threshold=float("nan"))
    with pytest.raises(ValueError, match="min_tasks"):
        GamingDetector(min_tasks=0)
    with pytest.raises(ValueError, match="min_tasks"):
        GamingDetector(min_tasks=True)
