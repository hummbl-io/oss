"""Regression tests for hummbl_sast.secret_scan redaction and input bounds."""

from __future__ import annotations

from pathlib import Path

import pytest

from hummbl_sast.secret_scan import scan_directory, scan_file


def test_scan_file_redacts_secret_inside_match_field(tmp_path: Path) -> None:
    # Construct synthetic token dynamically so static secret scanners do not trigger on tests.
    fake_token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    target = tmp_path / "config.py"
    target.write_text(f'TOKEN = "{fake_token}"\n', encoding="utf-8")

    findings = scan_file(target)
    assert findings
    for finding in findings:
        assert fake_token not in finding.match
        assert fake_token not in finding.redacted
        assert "***" in finding.match


def test_scan_file_enforces_max_file_size(tmp_path: Path) -> None:
    fake_token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    target = tmp_path / "big.py"
    target.write_text("# " + ("x" * 200) + f'\nTOKEN = "{fake_token}"\n', encoding="utf-8")

    assert scan_file(target, max_file_size=50) == []
    with pytest.raises(ValueError, match="max_file_size"):
        scan_file(target, max_file_size=0)
    with pytest.raises(ValueError, match="max_file_size"):
        scan_file(target, max_file_size=True)


def test_scan_directory_rejects_bare_string_excludes_and_bad_max_size(
    tmp_path: Path,
) -> None:
    with pytest.raises(TypeError, match="exclude_dirs"):
        scan_directory(tmp_path, exclude_dirs="vendor")
    with pytest.raises(TypeError, match="exclude_patterns"):
        scan_directory(tmp_path, exclude_patterns=r"\.min\.js$")
    with pytest.raises(ValueError, match="max_file_size"):
        scan_directory(tmp_path, max_file_size=-1)
