"""Canonical JSON must refuse input that has no single JSON form."""

from pathlib import Path

import pytest

from hummbl_tuples import canonical as canonical_module
from hummbl_tuples import canonical_json


@pytest.mark.parametrize("raw", [b"ab", bytearray(b"ab"), memoryview(b"ab")])
def test_raw_bytes_are_refused_instead_of_becoming_numbers(raw):
    with pytest.raises(TypeError, match="Unsupported type"):
        canonical_json(raw)
    with pytest.raises(TypeError, match="Unsupported type"):
        canonical_json({"evidence": [raw]})


def test_lists_and_tuples_of_numbers_still_work():
    assert canonical_json([97, 98]) == "[97,98]"
    assert canonical_json((97, 98)) == "[97,98]"


@pytest.mark.parametrize("bad", [{1: "a"}, {"outer": {2: 3}}, {None: 1}, {"a": 1, 2: 2}])
def test_keys_that_are_not_text_are_refused(bad):
    with pytest.raises(TypeError, match="keys must be str"):
        canonical_json(bad)


def test_key_with_half_a_utf16_pair_is_refused():
    with pytest.raises(ValueError, match="lone UTF-16 surrogate"):
        canonical_json({"\ud800": 1})


def test_keys_are_sorted_by_utf16_code_units():
    # U+1F600 sorts before U+FB33 in UTF-16 and after it by code point.
    text = canonical_json({"\ufb33": 1, "\U0001f600": 2})
    assert text == '{"\U0001f600":2,"\ufb33":1}'


def test_source_has_no_damaged_section_signs():
    assert "\u00c2" not in Path(canonical_module.__file__).read_text(encoding="utf-8")
