"""Tests for shared input-validation guards in hummbl_governance._types (oss#656)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from hummbl_governance._types import require_type, resolve_within


class TestResolveWithin:
    def test_resolves_valid_name_with_suffix(self, tmp_path: Path) -> None:
        resolved = resolve_within(tmp_path, "agent-1", suffix=".jsonl", field="agent_id")
        assert resolved == tmp_path.resolve() / "agent-1.jsonl"

    @pytest.mark.parametrize(
        "bad_name",
        [
            "",
            "   ",
            ".",
            "..",
            "../secret",
            "..\\secret",
            "sub/agent",
            "sub\\agent",
            "a..b",
            "agent\x00id",
        ],
    )
    def test_rejects_invalid_or_traversal_names(self, tmp_path: Path, bad_name: str) -> None:
        with pytest.raises(ValueError, match="agent_id"):
            resolve_within(tmp_path, bad_name, suffix=".jsonl", field="agent_id")

    @pytest.mark.parametrize("bad_type", [None, 123, ["agent"], {"id": "a"}])
    def test_rejects_non_string_name(self, tmp_path: Path, bad_type: object) -> None:
        with pytest.raises(ValueError, match="Invalid role_id"):
            resolve_within(tmp_path, bad_type, suffix=".md", field="role_id")  # type: ignore[arg-type]

    def test_rejects_symlink_escape_outside_base(self, tmp_path: Path) -> None:
        base = tmp_path / "base"
        base.mkdir()
        outside = tmp_path / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        link = base / "escape.txt"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            pytest.skip("Symlink creation requires elevated privileges on this host")
        with pytest.raises(ValueError, match="escapes base directory"):
            resolve_within(base, "escape", suffix=".txt", field="target")


class TestRequireType:
    def test_accepts_expected_type_and_returns_value(self) -> None:
        assert require_type("ok", str, field="name") == "ok"
        assert require_type(42, int, float, field="count") == 42

    def test_rejects_bool_when_int_requested(self) -> None:
        with pytest.raises(TypeError, match="count must be int, got bool"):
            require_type(True, int, field="count")

    def test_accepts_bool_when_explicitly_allowed(self) -> None:
        assert require_type(False, bool, field="flag") is False

    def test_accepts_bool_when_object_requested(self) -> None:
        assert require_type(True, object, field="obj") is True

    def test_rejects_mismatched_type(self) -> None:
        with pytest.raises(TypeError, match="schema must be str, got int"):
            require_type(123, str, field="schema")

    def test_requires_at_least_one_type(self) -> None:
        with pytest.raises(ValueError, match="at least one"):
            require_type("x")
