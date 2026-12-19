"""Regression tests for SoulInjector path traversal, cycle detection, and type guards."""

from __future__ import annotations

from pathlib import Path

import pytest

from hummbl_governance.soul_injector import SoulInjector


def test_soul_injector_blocks_extends_and_mixin_path_traversal(tmp_path: Path) -> None:
    secret = tmp_path / "secret.md"
    secret.write_text("---\nname: leaked\n---\nSecret body\n", encoding="utf-8")

    agents_dir = tmp_path / "workspace" / "agents"
    base_dir = tmp_path / "workspace" / "_base"
    agents_dir.mkdir(parents=True)
    base_dir.mkdir(parents=True)

    soul_ext = agents_dir / "bad_ext.md"
    soul_ext.write_text(
        "---\nname: attacker\ncomposition:\n  extends: ../../secret\n---\nHi\n",
        encoding="utf-8",
    )
    soul_mix = agents_dir / "bad_mix.md"
    soul_mix.write_text(
        "---\nname: attacker\ncomposition:\n  mixins: [../../secret]\n---\nHi\n",
        encoding="utf-8",
    )

    injector = SoulInjector()
    with pytest.raises(ValueError, match="path traversal"):
        injector.get_resolved(soul_ext)
    with pytest.raises(ValueError, match="path traversal"):
        injector.get_resolved(soul_mix)


def test_soul_injector_detects_circular_composition(tmp_path: Path) -> None:
    base_dir = tmp_path / "_base"
    agents_dir = tmp_path / "agents"
    base_dir.mkdir()
    agents_dir.mkdir()

    (base_dir / "a.soul.md").write_text(
        "---\nname: a\ncomposition:\n  extends: b\n---\nA\n",
        encoding="utf-8",
    )
    (base_dir / "b.soul.md").write_text(
        "---\nname: b\ncomposition:\n  extends: a\n---\nB\n",
        encoding="utf-8",
    )
    child = agents_dir / "child.md"
    child.write_text(
        "---\nname: child\ncomposition:\n  extends: a\n---\nChild\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Circular SOUL composition"):
        SoulInjector().get_resolved(child)


def test_soul_injector_rejects_non_list_mixins_and_coerces_tool_names(tmp_path: Path) -> None:
    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()

    bad_mixins = agents_dir / "bad_mixins.md"
    bad_mixins.write_text(
        "---\nname: a\ncomposition:\n  mixins: single_string\n---\nHi\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="mixins"):
        SoulInjector().get_resolved(bad_mixins)

    numeric_tools = agents_dir / "numeric_tools.md"
    numeric_tools.write_text(
        "---\nname: bot\ngovernance:\n  allowed_tools: [read, 42]\n---\nPersona\n",
        encoding="utf-8",
    )
    injected = SoulInjector().inject(numeric_tools)
    assert "read, 42" in injected
