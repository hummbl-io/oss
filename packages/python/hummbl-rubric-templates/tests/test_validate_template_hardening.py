"""Regression tests for validate_template bool and non-mapping YAML guards."""

from __future__ import annotations

from pathlib import Path

from hummbl_rubric_templates.validate_template import (
    validate_hard_gates,
    validate_parameters,
    validate_required_outputs,
    validate_template,
    validate_weighted_dimensions,
)


def test_rejects_boolean_scores_and_weights() -> None:
    gate_errors = validate_hard_gates(
        {
            "hard_gates": {
                "g1": {
                    "fail_condition": "x",
                    "max_score_if_failed": True,
                    "severity": "high",
                }
            }
        }
    )
    assert any("invalid max_score_if_failed" in e for e in gate_errors)

    dim_errors = validate_weighted_dimensions(
        {
            "weighted_dimensions": {
                "d1": {
                    "weight": True,
                    "description": "desc",
                    "scoring_anchors": {"1": "low"},
                }
            }
        }
    )
    assert any("invalid weight" in e for e in dim_errors)


def test_handles_non_mapping_root_and_sections(tmp_path: Path) -> None:
    empty_yaml = tmp_path / "empty.yaml"
    empty_yaml.write_text("", encoding="utf-8")
    valid, errors = validate_template(empty_yaml)
    assert valid is False
    assert errors == ["Template root must be a YAML mapping"]

    assert validate_parameters({"parameters": None})
    assert validate_hard_gates({"hard_gates": ["bad"]})
    assert validate_hard_gates({"hard_gates": {"g1": None}})
    assert validate_weighted_dimensions({"weighted_dimensions": None})
    assert validate_weighted_dimensions({"weighted_dimensions": {"d1": "bad"}})
    assert validate_required_outputs({"required_outputs": 123})
