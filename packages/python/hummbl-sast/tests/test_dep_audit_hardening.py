"""Regression tests for hummbl_sast.dep_audit parser and OSV response-cap hardening."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from hummbl_sast import dep_audit


def test_parse_pyproject_toml_handles_malformed_sections(tmp_path: Path):
    p = tmp_path / "pyproject.toml"
    p.write_text('[project]\ndependencies = "not-a-list"\n', encoding="utf-8")
    assert dep_audit.parse_pyproject_toml(p) == []

    p2 = tmp_path / "pyproject2.toml"
    p2.write_text(
        '[project]\ndependencies = ["requests>=2.31.0"]\n[project.optional-dependencies]\ndev = ["pytest==8.0.0"]\n',
        encoding="utf-8",
    )
    deps = dep_audit.parse_pyproject_toml(p2)
    assert [(d.name, d.version) for d in deps] == [("requests", "2.31.0"), ("pytest", "8.0.0")]


def test_parse_package_json_handles_non_dict_root_and_sections(tmp_path: Path):
    p = tmp_path / "package.json"
    p.write_text("[]", encoding="utf-8")
    assert dep_audit.parse_package_json(p) == []

    p2 = tmp_path / "package2.json"
    p2.write_text('{"dependencies": null, "devDependencies": {"vitest": 123, "esbuild": "^0.24.0"}}', encoding="utf-8")
    deps = dep_audit.parse_package_json(p2)
    assert [(d.name, d.version) for d in deps] == [("esbuild", "0.24.0")]


def test_parse_go_mod_ignores_comment_lines_in_require_block(tmp_path: Path):
    gomod = tmp_path / "go.mod"
    gomod.write_text(
        "module example.com/app\n\n"
        "require (\n"
        "    // comment line with multiple words\n"
        "    golang.org/x/crypto v0.21.0 // indirect\n"
        ")\n",
        encoding="utf-8",
    )
    deps = dep_audit.parse_go_mod(gomod)
    assert [(d.name, d.version) for d in deps] == [("golang.org/x/crypto", "0.21.0")]


def test_query_osv_rejects_oversized_response():
    mock_resp = MagicMock()
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.read.return_value = b"x" * (dep_audit._MAX_OSV_RESPONSE_BYTES + 1)
    with patch("urllib.request.urlopen", return_value=mock_resp):
        with pytest.raises(dep_audit.DependencyAuditError, match="byte cap"):
            dep_audit.query_osv("requests", "2.31.0", "PyPI")
