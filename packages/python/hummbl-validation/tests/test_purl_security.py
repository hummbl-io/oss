"""Security and spec-conformance regression tests for hummbl_validation.purl."""

from __future__ import annotations

import pytest

from hummbl_validation.purl import parse


def test_parse_rejects_subpath_traversal_and_backslashes() -> None:
    for bad in (
        "pkg:github/hummbl-io/oss#../../etc/passwd",
        "pkg:github/hummbl-io/oss#src/../secret",
        "pkg:github/hummbl-io/oss#./local",
        "pkg:github/hummbl-io/oss#%2e%2e/secret",
        "pkg:github/hummbl-io/oss#src\\..\\secret",
        "pkg:github/hummbl-io/oss#src\x00file",
    ):
        with pytest.raises(ValueError, match="subpath"):
            parse(bad)

    # Leading/trailing slashes in subpath are normalized per PURL spec
    p = parse("pkg:github/hummbl-io/oss#/src/main.py/")
    assert p.subpath == "src/main.py"


def test_parse_rejects_invalid_type_and_control_chars() -> None:
    for bad in (
        "pkg:123bad/requests",
        "pkg:-bad/requests",
        "pkg:py pi/requests",
        "pkg:pypi/req\nuests",
        "pkg:pypi/requests@1.0\x00",
        "pkg:pypi/../requests",
        "pkg:pypi/..",
    ):
        with pytest.raises(ValueError):
            parse(bad)
