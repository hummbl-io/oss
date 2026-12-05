"""Regression tests for hummbl_heraldry.svg escaping and dimension validation."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from hummbl_heraldry import ArmsGenerator, Grammar
from hummbl_heraldry.svg import (
    render_arms_svg,
    render_fleet_arms_svg,
    render_ics_flag_svg,
)


def _sample_arms(agent_name: str):
    grammar = Grammar()
    arms = ArmsGenerator(grammar).generate(
        agent_name=agent_name,
        trust_tier="TRUSTED",
        role="specialist",
    )
    # Force a non-solid division so clipPath id/url rendering is exercised.
    if arms.division.id == "solid":
        per_pale = next(d for d in grammar.divisions() if d.id == "per_pale")
        other_tincture = next(
            t for t in grammar.tinctures() if t.id != arms.field_tincture.id
        )
        arms.division = per_pale
        arms.division_tincture = other_tincture
    return arms


def test_render_arms_svg_escapes_agent_name_and_sanitizes_clip_id() -> None:
    payload = '"><script>alert(1)</script>'
    svg = render_arms_svg(_sample_arms(payload))
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg
    # Resulting SVG must remain well-formed XML.
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")


@pytest.mark.parametrize("bad_dim", [0, -10, True, False, float("nan"), float("inf")])
def test_render_functions_reject_invalid_dimensions(bad_dim) -> None:
    arms = _sample_arms("agy")
    with pytest.raises(ValueError, match="width|height"):
        render_arms_svg(arms, width=bad_dim, height=240)
    with pytest.raises(ValueError, match="width|height"):
        render_arms_svg(arms, width=200, height=bad_dim)
    with pytest.raises(ValueError, match="width|height"):
        render_fleet_arms_svg(width=bad_dim, height=240)
    with pytest.raises(ValueError, match="width|height"):
        render_ics_flag_svg("STATUS", "blue-white", width=bad_dim, height=40)


def test_render_fleet_and_ics_flags_emit_valid_xml() -> None:
    fleet_svg = render_fleet_arms_svg()
    assert ET.fromstring(fleet_svg).tag.endswith("svg")
    flag_svg = render_ics_flag_svg("STATUS", "red-white-red")
    assert ET.fromstring(flag_svg).tag.endswith("svg")
