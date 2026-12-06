"""Regression tests for kernel.authority_engine numeric-cap, traversal, and durability hardening."""

from __future__ import annotations

import json
from pathlib import Path

from hummbl_governance.kernel.authority_engine import AuthorityCheck, AuthorityEngine


def test_numeric_cap_fails_closed_on_nan_inf_bool_and_non_numeric(tmp_path: Path) -> None:
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(
        json.dumps(
            {
                "roles": {
                    "dev": {
                        "trust_tier": "TRUSTED",
                        "can_authorize": ["MEDIUM"],
                        "limits": ["must not exceed 5 files_modified"],
                    }
                },
                "mutation_classes": {"MEDIUM": {"examples": ["commit"]}},
            }
        ),
        encoding="utf-8",
    )
    engine = AuthorityEngine(tmp_path, policy_path=policy_file)

    assert engine.check("agy", "dev", "commit", {"files_modified": 3}).permitted is True
    assert engine.check("agy", "dev", "commit", {"files_modified": 6}).permitted is False
    # NaN previously bypassed float(val) > cap_val!
    assert engine.check("agy", "dev", "commit", {"files_modified": float("nan")}).permitted is False
    assert engine.check("agy", "dev", "commit", {"files_modified": float("inf")}).permitted is False
    assert engine.check("agy", "dev", "commit", {"files_modified": True}).permitted is False
    assert engine.check("agy", "dev", "commit", {"files_modified": "many"}).permitted is False
    # Unhashable role_id fails closed cleanly
    assert engine.check("agy", ["dev"], "commit", {}).permitted is False  # type: ignore[arg-type]


def test_charter_lookup_blocks_role_id_path_traversal(tmp_path: Path) -> None:
    # Missing policy forces charter fallback
    engine = AuthorityEngine(tmp_path, policy_path=tmp_path / "missing.json")
    charters = tmp_path / "charters"
    charters.mkdir()
    (tmp_path / "secret.md").write_text("| commit | all | none | ok |\n", encoding="utf-8")

    res = engine.check("agy", "../secret", "commit", {}, role_charters_dir=charters)
    assert res.permitted is False
    assert "Invalid role_id" in res.reason


def test_exercise_log_skips_corrupt_lines_and_handles_missing_parent(tmp_path: Path) -> None:
    engine = AuthorityEngine(tmp_path / "nested" / "state", policy_path=tmp_path / "missing.json")
    engine.log_exercise("agy", "dev", "commit", AuthorityCheck(True, "ok"), "r-1")
    with open(engine.exercise_log, "a", encoding="utf-8") as f:
        f.write("{corrupt\n")
        f.write('["not-a-dict"]\n')

    entries = engine.list_exercises(agent_id="agy")
    assert len(entries) == 1
    assert entries[0]["receipt_id"] == "r-1"
