"""Regression tests for hummbl_compass.compass domain prefix and top_k guards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hummbl_compass.compass import Compass, _domain_prefix


def test_domain_prefix_handles_single_and_two_letter_families():
    assert _domain_prefix("P1") == "P"
    assert _domain_prefix("P16") == "P"
    assert _domain_prefix("SY20") == "SY"
    assert _domain_prefix("IN17") == "IN"


def test_route_matches_perspective_p_family_domain_keywords(tmp_path: Path):
    topo = {
        "schema_version": "2.0.0",
        "repos": [
            {
                "name": "hummbl-narrator",
                "primary_base120": "P5",
                "secondary_base120s": ["P16"],
                "layer": "L0",
                "layer_name": "Meta",
                "description": "generic tool",
                "bridges": [],
                "status": "active",
                "size_category": "small",
            }
        ],
    }
    topo_path = tmp_path / "topo.json"
    topo_path.write_text(json.dumps(topo), encoding="utf-8")
    compass = Compass(topology_path=topo_path)
    results = compass.route("analyze stakeholder empathy", top_k=3)
    assert len(results) == 1
    assert results[0].repo.name == "hummbl-narrator"
    assert any("Base120 domain keyword" in r for r in results[0].reasons)


@pytest.mark.parametrize("bad_k", [0, -1, -5, True, False, 1.5])
def test_route_rejects_invalid_top_k(bad_k):
    compass = Compass()
    with pytest.raises(ValueError, match="top_k"):
        compass.route("governance", top_k=bad_k)


def test_load_topology_rejects_non_object_json(tmp_path: Path):
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        Compass(topology_path=bad)
