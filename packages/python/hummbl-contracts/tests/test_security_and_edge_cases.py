"""Security and edge-case tests for hummbl_contracts loader and validator."""

from __future__ import annotations

import pytest

from hummbl_contracts.schema_loader import load_schema, schema_path
from hummbl_contracts.schema_validator import validate


@pytest.mark.parametrize(
    "bad_name",
    [
        "",
        "../pyproject",
        "cognition/../../etc/passwd",
        "/etc/passwd",
        "C:/Windows/win",
        "cognition\\clp.ledger_entry",
        "cognition/./clp.ledger_entry",
        "cognition/bad\x00name",
        "cognition//clp.ledger_entry",
    ],
)
def test_schema_loader_rejects_traversal_and_malformed_names(bad_name: str) -> None:
    with pytest.raises(ValueError):
        load_schema(bad_name)
    with pytest.raises(ValueError):
        schema_path(bad_name)


def test_schema_loader_valid_name_still_resolves() -> None:
    path = schema_path("cognition/clp.ledger_entry")
    assert path.is_file()
    schema = load_schema("cognition/clp.ledger_entry")
    assert isinstance(schema, dict)


@pytest.mark.parametrize("bad_num", [float("nan"), float("inf"), float("-inf")])
def test_validator_rejects_non_finite_floats_under_type_and_bounds(bad_num: float) -> None:
    errs_type = validate(bad_num, {"type": "number", "minimum": 0, "maximum": 100})
    assert errs_type, f"expected type/number error for {bad_num!r}"
    errs_bounds_only = validate(bad_num, {"minimum": 0, "maximum": 100})
    assert errs_bounds_only, f"expected numeric bound error for {bad_num!r}"


def test_validator_fails_closed_on_unknown_or_empty_type() -> None:
    assert validate("hello", {"type": "bogus_type"})
    assert validate("hello", {"type": []})
    assert validate("hello", {"type": ["string", "not_a_type"]})
