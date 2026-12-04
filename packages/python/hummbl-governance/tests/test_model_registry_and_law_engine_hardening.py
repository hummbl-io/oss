"""Regression tests for kernel.model_registry and kernel.law_engine hardening."""

from __future__ import annotations

from pathlib import Path

import pytest

from hummbl_governance.kernel.law_engine import LawEngine
from hummbl_governance.kernel.model_registry import ModelRegistry


def test_model_registry_lineage_terminates_on_cycle(tmp_path: Path) -> None:
    reg = ModelRegistry(registry_path=str(tmp_path / "models.jsonl"))
    reg.register(model_id="m-a", task="lm", params_m=1.0, checkpoint_path="a", parent_id="m-b")
    reg.register(model_id="m-b", task="lm", params_m=1.0, checkpoint_path="b", parent_id="m-a")

    chain = reg.lineage("m-a")
    assert [m.model_id for m in chain] == ["m-b", "m-a"]


def test_model_registry_best_skips_bool_and_nan_and_find_rejects_bare_str_tags(tmp_path: Path) -> None:
    reg = ModelRegistry(registry_path=str(tmp_path / "models.jsonl"))
    reg.register(model_id="m-bool", task="lm", params_m=1.0, checkpoint_path="a", metrics={"loss": True})
    reg.register(model_id="m-nan", task="lm", params_m=1.0, checkpoint_path="b", metrics={"loss": float("nan")})
    reg.register(model_id="m-good", task="lm", params_m=1.0, checkpoint_path="c", metrics={"loss": 2.5})

    best = reg.best("loss", higher_is_better=False)
    assert best is not None
    assert best.model_id == "m-good"

    with pytest.raises(TypeError, match="tags must be a sequence"):
        reg.find(tags="v1")  # type: ignore[arg-type]


def test_law_engine_skips_non_dict_yaml_and_guards_malformed_evaluate_and_get_law(tmp_path: Path) -> None:
    (tmp_path / "SL-BAD.yaml").write_text("- not-a-mapping\n", encoding="utf-8")
    (tmp_path / "SL-07.yaml").write_text("id: SL-07\ntitle: Depth\n", encoding="utf-8")

    engine = LawEngine(atlas_dir=tmp_path)
    assert "SL-07" in engine.laws
    assert engine.get_law(["unhashable"]) is None  # type: ignore[arg-type]
    assert engine.evaluate("not-a-dict") == []  # type: ignore[arg-type]
    assert engine.evaluate({"agent_id": "agy", "payload": "not-a-dict"}) == []
