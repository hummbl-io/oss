"""Regression tests for arcana RELEASE.gate hardening."""

from __future__ import annotations

import argparse
from pathlib import Path
from unittest.mock import patch

import pytest
from RELEASE import gate


def test_lingua_receipt_detects_uppercase_http_scheme():
    receipt = gate.lingua_receipt("See HTTP://example.com for details.")
    assert receipt["status"] == "hold"
    assert "insecure-link" in receipt["warnings"]


@pytest.mark.parametrize("raw,expected", [("true", True), ("YES", True), ("1", True), ("false", False), ("0", False), ("no", False)])
def test_parse_bool_flag_accepts_valid_values(raw: str, expected: bool):
    assert gate._parse_bool_flag(raw) is expected


@pytest.mark.parametrize("bad", ["maybe", "fals", ""])
def test_parse_bool_flag_rejects_invalid_values(bad: str):
    with pytest.raises(argparse.ArgumentTypeError):
        gate._parse_bool_flag(bad)


def test_write_outputs_uses_atomic_fsync(tmp_path: Path):
    article = tmp_path / "article.md"
    article.write_text("# Clean Article\n\nSome content.\n", encoding="utf-8")
    bundle = gate.build_release_gate_bundle(article)
    with patch("RELEASE.gate.os.fsync") as mock_fsync:
        json_path, md_path = gate.write_outputs(bundle, tmp_path / "out")
        assert mock_fsync.call_count == 2
    assert json_path.is_file()
    assert md_path.is_file()
