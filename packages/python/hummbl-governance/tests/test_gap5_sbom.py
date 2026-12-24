# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for gap-5 SBOM generation and CI pinning audit."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

# Load scripts via importlib (hyphenated filenames)
_scripts = Path(__file__).parent.parent / "scripts"


def _load_module(filename: str, mod_name: str):
    path = _scripts / filename
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sbom_mod = _load_module("gap5-generate-sbom.py", "gap5_sbom")
pinning_mod = _load_module("gap5-audit-ci-pinning.py", "gap5_pinning")


class TestSBOMGeneration:
    def test_generate_sbom_for_real_repo(self) -> None:
        repo = Path(__file__).parent.parent
        sbom = sbom_mod.generate_sbom(repo)
        assert sbom["bomFormat"] == "CycloneDX"
        assert sbom["specVersion"] == "1.5"
        assert "components" in sbom
        assert len(sbom["components"]) >= 1

    def test_sbom_has_main_component(self) -> None:
        repo = Path(__file__).parent.parent
        sbom = sbom_mod.generate_sbom(repo)
        main = sbom["metadata"]["component"]
        assert main["name"] == "hummbl-governance"
        assert main["version"] == "1.6.0"
        assert main["purl"] == "pkg:pypi/hummbl-governance@1.6.0"

    def test_sbom_counts_runtime_deps(self) -> None:
        """hummbl-governance declares one runtime dependency (hummbl-tuples)."""
        repo = Path(__file__).parent.parent
        sbom = sbom_mod.generate_sbom(repo)
        main = sbom["metadata"]["component"]
        props = {p["name"]: p["value"] for p in main.get("properties", [])}
        assert props.get("hummbl:runtime_deps") == "1"

    def test_sbom_includes_runtime_deps(self) -> None:
        repo = Path(__file__).parent.parent
        sbom = sbom_mod.generate_sbom(repo)
        runtime = [
            c
            for c in sbom["components"]
            if {p["name"]: p["value"] for p in c.get("properties", [])}.get(
                "hummbl:dependency_type"
            )
            == "runtime"
        ]
        assert [c["name"] for c in runtime] == ["hummbl-tuples"]
        assert runtime[0]["scope"] == "required"
        # A range specifier is a constraint, not a resolved version.
        assert "version" not in runtime[0]
        props = {p["name"]: p["value"] for p in runtime[0].get("properties", [])}
        assert props.get("hummbl:version_spec") == ">=0.2.2"
        depends_on = sbom["dependencies"][0]["dependsOn"]
        assert runtime[0]["bom-ref"] in depends_on

    def test_sbom_includes_test_deps(self) -> None:
        repo = Path(__file__).parent.parent
        sbom = sbom_mod.generate_sbom(repo)
        component_names = [c["name"] for c in sbom["components"]]
        assert "pytest" in component_names
        assert "ruff" in component_names

    def test_sbom_missing_pyproject(self, tmp_path: Path) -> None:
        sbom = sbom_mod.generate_sbom(tmp_path)
        assert sbom == {}

    def test_sbom_is_json_serializable(self) -> None:
        repo = Path(__file__).parent.parent
        sbom = sbom_mod.generate_sbom(repo)
        json.dumps(sbom)


class TestCIPinningAudit:
    def test_real_repo_is_pinned(self) -> None:
        """hummbl-governance CI should be fully SHA-pinned."""
        repo = Path(__file__).parent.parent
        violations = pinning_mod.audit_repo(repo)
        assert violations == [], f"Unpinned actions: {violations}"

    def test_detects_floating_tag(self, tmp_path: Path) -> None:
        wf_dir = tmp_path / ".github" / "workflows"
        wf_dir.mkdir(parents=True)
        wf = wf_dir / "ci.yml"
        wf.write_text("steps:\n  - uses: actions/checkout@v4\n")
        violations = pinning_mod.audit_repo(tmp_path)
        assert len(violations) == 1
        assert violations[0]["action"] == "actions/checkout"
        assert violations[0]["ref"] == "v4"

    def test_sha_pinned_is_ok(self, tmp_path: Path) -> None:
        wf_dir = tmp_path / ".github" / "workflows"
        wf_dir.mkdir(parents=True)
        wf = wf_dir / "ci.yml"
        wf.write_text("steps:\n  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n")
        violations = pinning_mod.audit_repo(tmp_path)
        assert violations == []

    def test_detects_main_branch_ref(self, tmp_path: Path) -> None:
        wf_dir = tmp_path / ".github" / "workflows"
        wf_dir.mkdir(parents=True)
        wf = wf_dir / "ci.yml"
        wf.write_text("steps:\n  - uses: actions/checkout@main\n")
        violations = pinning_mod.audit_repo(tmp_path)
        assert len(violations) == 1
        assert violations[0]["ref"] == "main"

    def test_local_action_is_ok(self, tmp_path: Path) -> None:
        wf_dir = tmp_path / ".github" / "workflows"
        wf_dir.mkdir(parents=True)
        wf = wf_dir / "ci.yml"
        wf.write_text("steps:\n  - uses: ./local-action\n")
        violations = pinning_mod.audit_repo(tmp_path)
        assert violations == []

    def test_no_workflows_dir(self, tmp_path: Path) -> None:
        violations = pinning_mod.audit_repo(tmp_path)
        assert violations == []


class TestSBOMDefectFixes:
    """Defect coverage: fabricated license claims + marker leakage (review finding)."""

    def _repo(self, tmp_path: Path, pyproject: str, files: dict | None = None) -> Path:
        (tmp_path / "pyproject.toml").write_text(pyproject)
        for rel, content in (files or {}).items():
            (tmp_path / rel).write_text(content)
        return tmp_path

    def test_license_files_content_detected_not_fabricated(self, tmp_path: Path) -> None:
        repo = self._repo(
            tmp_path,
            '[project]\nname="p"\nversion="1.0.0"\nlicense={license-files=["L"]}\n',
            {"L": "MIT License\n\nPermission is hereby granted, free of charge\n"},
        )
        sbom = sbom_mod.generate_sbom(repo)
        assert sbom["metadata"]["component"]["licenses"] == [{"license": {"id": "MIT"}}]

    def test_undetectable_license_file_not_claimed(self, tmp_path: Path) -> None:
        repo = self._repo(
            tmp_path,
            '[project]\nname="p"\nversion="1.0.0"\nlicense={license-files=["C"]}\n',
            {"C": "All rights reserved.\n"},
        )
        sbom = sbom_mod.generate_sbom(repo)
        main = sbom["metadata"]["component"]
        assert main["licenses"] == []
        props = {p["name"]: p["value"] for p in main["properties"]}
        assert props["hummbl:license_undetected"] == "C"

    def test_a_dual_license_is_one_expression_and_nothing_else(self, tmp_path: Path) -> None:
        """CycloneDX allows one expression or a list of licenses, never both."""
        (tmp_path / "MIT").write_text("Permission is hereby granted, free of charge\n", encoding="utf-8")
        (tmp_path / "pyproject.toml").write_text(
            '[project]\nname="p"\nversion="1.0.0"\nlicense="MIT OR Apache-2.0"\nlicense-files=["MIT"]\n',
            encoding="utf-8",
        )
        main = sbom_mod.generate_sbom(tmp_path)["metadata"]["component"]
        assert main["licenses"] == [{"expression": "MIT OR Apache-2.0"}]
        assert {"name": "hummbl:license_files", "value": "MIT"} in main["properties"]

    def test_marker_stripped_from_dep_version(self, tmp_path: Path) -> None:
        repo = self._repo(
            tmp_path,
            '[project]\nname="p"\nversion="1.0.0"\n'
            '[project.optional-dependencies]\ntest=["dep==2.9.0.post0; python_version >= \'3.8\'"]\n',
        )
        sbom = sbom_mod.generate_sbom(repo)
        dep = sbom["components"][1]
        assert dep["version"] == "2.9.0.post0"
        assert "python_version" not in json.dumps(dep)

    def test_range_dep_omits_version(self, tmp_path: Path) -> None:
        repo = self._repo(
            tmp_path,
            '[project]\nname="p"\nversion="1.0.0"\n'
            '[project.optional-dependencies]\ntest=["dep>=2.0"]\n',
        )
        sbom = sbom_mod.generate_sbom(repo)
        dep = sbom["components"][1]
        assert "version" not in dep
        props = {p["name"]: p["value"] for p in dep["properties"]}
        assert props["hummbl:version_spec"] == ">=2.0"

    def test_runtime_deps_enumerated_and_counted(self, tmp_path: Path) -> None:
        repo = self._repo(
            tmp_path,
            '[project]\nname="p"\nversion="1.0.0"\n'
            'dependencies=["a==1.2.3", "b>=4.0"]\n',
        )
        sbom = sbom_mod.generate_sbom(repo)
        main = sbom["metadata"]["component"]
        props = {p["name"]: p["value"] for p in main["properties"]}
        assert props["hummbl:runtime_deps"] == "2"
        comps = {c["name"]: c for c in sbom["components"]}
        assert comps["a"]["version"] == "1.2.3"
        assert comps["a"]["scope"] == "required"
        assert "version" not in comps["b"]
        depends_on = sbom["dependencies"][0]["dependsOn"]
        assert depends_on == ["pkg:pypi/a@1.2.3", "pkg:pypi/b"]
        bom_refs = {c["bom-ref"] for c in sbom["components"]}
        assert set(depends_on) <= bom_refs

    def test_depends_on_refs_resolve_to_component_bom_refs(self, tmp_path: Path) -> None:
        repo = self._repo(
            tmp_path,
            '[project]\nname="p"\nversion="1.0.0"\n'
            '[project.optional-dependencies]\ntest=["dep==2.9.0", "dep2>=1.0"]\n',
        )
        sbom = sbom_mod.generate_sbom(repo)
        bom_refs = {c["bom-ref"] for c in sbom["components"]}
        depends_on = sbom["dependencies"][0]["dependsOn"]
        assert depends_on == ["pkg:pypi/dep@2.9.0", "pkg:pypi/dep2"]
        assert set(depends_on) <= bom_refs
