"""Regression tests for SchemaValidator non-finite, bool, huge-int, and JSON-pointer guards."""

from __future__ import annotations

from hummbl_governance.schema_validator import SchemaValidator


def test_schema_validator_rejects_nan_and_infinity_numbers() -> None:
    schema = {"type": "number", "minimum": 0, "maximum": 100}
    for bad in (float("nan"), float("inf"), float("-inf")):
        errors = SchemaValidator.validate(bad, schema)
        assert errors, f"expected {bad!r} to fail validation"
        assert "finite" in errors[0]

    # Also reject non-finite floats when schema omits 'type' and only uses minimum/maximum.
    assert SchemaValidator.validate(float("nan"), {"minimum": 0, "maximum": 100})


def test_schema_validator_ignores_minimum_maximum_for_bool_and_handles_huge_int() -> None:
    # JSON Schema ignores numeric keywords on non-numeric types (like bool) when type is omitted.
    assert SchemaValidator.validate(True, {"minimum": 5}) == []
    # Huge integer must not raise OverflowError when checking finiteness.
    assert SchemaValidator.validate(10**400, {"type": "integer", "minimum": 0}) == []


def test_schema_validator_rejects_negative_and_leading_zero_json_pointer_array_indices() -> None:
    schema = {
        "$defs": {
            "items": [{"type": "string"}, {"type": "integer"}],
        },
        "$ref": "#/$defs/items/-1",
    }
    errors_neg = SchemaValidator.validate(42, schema)
    assert errors_neg
    assert "not a valid array index" in errors_neg[0]

    schema_lz = {
        "$defs": {
            "items": [{"type": "string"}, {"type": "integer"}],
        },
        "$ref": "#/$defs/items/01",
    }
    errors_lz = SchemaValidator.validate(42, schema_lz)
    assert errors_lz
    assert "not a valid array index" in errors_lz[0]
