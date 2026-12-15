"""Tests for Phase 2 hardening: deep immutability, tuple_type lock, args_hash, runtime validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import MappingProxyType

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from hummbl_tuples import (
    AttestTuple,
    BaseProfileIssuedTuple,
    ContractTuple,
    ControlModeSetTuple,
    DCTTuple,
    EvidenceTuple,
    ExperimentRunAssignedTuple,
    HitlOverrideTuple,
    PathComparisonTuple,
    PosttrainingTrace,
    PretrainingTrace,
    PromotionReceiptTuple,
    ReasoningPathTuple,
    RegistryVersionPinnedTuple,
    TraceEvidenceTuple,
    TupleValidationError,
    TypedTuple,
)


class TestDeepImmutability:
    def test_nested_dict_and_list_mutation_blocked(self) -> None:
        te = TraceEvidenceTuple(
            id="t1",
            time="2026-01-01T00:00:00Z",
            problem_id="p1",
            run_id="r1",
            control_mode="HITL_INFLUENCED",
            path_id="path-1",
            claim="check",
            evidence_status="PENDING",
            metric_bundle={"k": 1, "nested": {"x": [1, 2]}},
        )
        h_before = te.hash
        assert isinstance(te.metric_bundle, MappingProxyType)
        assert isinstance(te.metric_bundle["nested"], MappingProxyType)
        assert isinstance(te.metric_bundle["nested"]["x"], tuple)

        with pytest.raises(TypeError):
            te.metric_bundle["k"] = 999  # type: ignore[index]
        with pytest.raises(TypeError):
            te.metric_bundle["nested"]["x"] = [9]  # type: ignore[index]
        assert te.hash == h_before

    def test_caller_input_mutation_does_not_leak_into_tuple(self) -> None:
        orig_step = {"step_index": 1, "transformation_id": "P", "mental_model_id": "P1"}
        orig_steps = [orig_step]
        rp = ReasoningPathTuple(
            id="rp-1",
            time="2026-01-01T00:00:00Z",
            problem_id="p1",
            run_id="r1",
            control_mode="HITL_INFLUENCED",
            path_id="path-1",
            constructed_by="pi",
            path_steps=orig_steps,
        )
        h_before = rp.hash

        orig_step["mental_model_id"] = "TAMPERED"
        orig_steps.append({"step_index": 2, "transformation_id": "IN", "mental_model_id": "IN1"})

        assert len(rp.path_steps) == 1
        assert rp.path_steps[0]["mental_model_id"] == "P1"
        assert rp.hash == h_before

    def test_to_dict_returns_plain_json_native_containers(self) -> None:
        c = ContractTuple(
            agent="alpha",
            tool="delegator",
            intent_id="i1",
            task_id="t1",
            objective="ship",
            allowed_tools=["read", "test"],
            outputs=["report"],
            risk_tier="low",
        )
        assert isinstance(c.allowed_tools, tuple)
        d = c.to_dict()
        assert isinstance(d["tuple_data"]["allowed_tools"], list)
        # Standard json.dumps works without any custom encoder
        round_tripped = json.loads(json.dumps(d))
        assert round_tripped == d

    def test_with_chain_preserves_deep_immutability(self) -> None:
        c = ContractTuple(
            agent="alpha",
            tool="delegator",
            intent_id="i1",
            task_id="t1",
            objective="ship",
            allowed_tools=["read"],
            outputs=["out"],
            risk_tier="low",
        )
        chained = c.with_chain("a" * 64)
        assert isinstance(chained.allowed_tools, tuple)
        assert chained.previous_hash == "a" * 64


class TestTupleTypeLock:
    def test_concrete_subclass_rejects_spoofed_tuple_type(self) -> None:
        with pytest.raises(ValueError, match="requires tuple_type='TRACE_EVIDENCE'"):
            TraceEvidenceTuple(tuple_type="CONTRACT")
        with pytest.raises(ValueError, match="requires tuple_type='CONTRACT'"):
            ContractTuple(tuple_type="EVIDENCE")
        with pytest.raises(ValueError, match="requires tuple_type='TRACE_EVIDENCE'"):
            TraceEvidenceTuple.from_dict({"tuple_type": "CONTRACT"})

    def test_base_typed_tuple_rejects_empty_tuple_type(self) -> None:
        with pytest.raises(ValueError, match="non-empty string"):
            TypedTuple(tuple_type="")


class TestArgsHashEnvelope:
    def test_args_hash_top_level_and_hash_semantics(self) -> None:
        e_plain = EvidenceTuple(
            id="ev-1",
            time="2026-01-01T00:00:00Z",
            agent="alpha",
            tool="run",
            intent_id="i1",
            task_id="t1",
            event="done",
        )
        e_args = EvidenceTuple(
            id="ev-1",
            time="2026-01-01T00:00:00Z",
            agent="alpha",
            tool="run",
            intent_id="i1",
            task_id="t1",
            event="done",
            args_hash="b" * 64,
        )
        assert "args_hash" not in e_plain.to_dict()
        assert e_args.to_dict()["args_hash"] == "b" * 64
        # args_hash is included in transitive .hash and excluded from .content_hash
        assert e_plain.content_hash == e_args.content_hash
        assert e_plain.hash != e_args.hash
        assert e_args.validate() == []

    def test_invalid_args_hash_rejected_by_validate(self) -> None:
        bad = EvidenceTuple(
            agent="alpha",
            tool="run",
            intent_id="i1",
            task_id="t1",
            event="done",
            args_hash="not-a-sha256",
        )
        with pytest.raises(TupleValidationError, match="args_hash"):
            bad.validate()


class TestRuntimeValidation:
    def test_strict_from_dict_rejects_empty_dict_and_invalid_enums(self) -> None:
        with pytest.raises(TupleValidationError) as exc:
            TraceEvidenceTuple.from_dict({}, strict=True)
        assert any("control_mode" in v for v in exc.value.violations)
        assert any("evidence_status" in v for v in exc.value.violations)
        assert any("claim" in v for v in exc.value.violations)

        bad_enum = TraceEvidenceTuple(
            problem_id="p1",
            run_id="r1",
            control_mode="base120_advisory",
            path_id="path-1",
            claim="test",
            evidence_status="corroborated",
        )
        violations = bad_enum.validate(raise_on_error=False)
        assert len(violations) == 2
        assert any("control_mode" in v for v in violations)
        assert any("evidence_status" in v for v in violations)

    def test_strict_from_dict_rejects_unknown_keys(self) -> None:
        valid_payload = {
            "tuple_type": "TRACE_EVIDENCE",
            "id": "te-1",
            "time": "2026-01-01T00:00:00Z",
            "problem_id": "p1",
            "run_id": "r1",
            "control_mode": "HITL_INFLUENCED",
            "tuple_data": {
                "path_id": "path-1",
                "claim": "verified claim",
                "evidence_status": "SUPPORTED",
                "metric_bundle": {"task_success": 1.0},
            },
        }
        # Valid passes strict=True
        t = TraceEvidenceTuple.from_dict(valid_payload, strict=True)
        assert t.evidence_status == "SUPPORTED"

        # Unknown top-level key rejected
        bad_top = {**valid_payload, "sneaky_field": "x"}
        with pytest.raises(TupleValidationError, match="unknown top-level"):
            TraceEvidenceTuple.from_dict(bad_top, strict=True)

        # Unknown tuple_data key rejected
        bad_td = {**valid_payload, "tuple_data": {**valid_payload["tuple_data"], "extra_key": 1}}
        with pytest.raises(TupleValidationError, match="unknown tuple_data"):
            TraceEvidenceTuple.from_dict(bad_td, strict=True)

    def test_tier_zero_is_schema_valid(self) -> None:
        t = EvidenceTuple(
            agent="alpha", tool="run", intent_id="i1", task_id="t1",
            event="done", tier=0,
        )
        assert t.validate(raise_on_error=False) == []
        assert EvidenceTuple.from_dict(t.to_dict(), strict=True).tier == 0

    def test_strict_rejects_wrong_declared_field_types(self) -> None:
        bad = DCTTuple(
            agent="alpha", tool="run", intent_id="i1", task_id="t1",
            issuer="i", subject="s", drift="bad",
        )
        with pytest.raises(TupleValidationError, match="drift"):
            DCTTuple.from_dict(bad.to_dict(), strict=True)
        bad_contract = ContractTuple(
            agent="alpha", tool="run", intent_id="i1", task_id="t1",
            objective="ship", allowed_tools="shell", outputs=[1], risk_tier="low",
        )
        with pytest.raises(TupleValidationError):
            ContractTuple.from_dict(bad_contract.to_dict(), strict=True)

    def test_args_hash_present_in_concrete_schema(self) -> None:
        import json
        from reference_impl.validate_examples import SCHEMAS_DIR, _validate
        t = EvidenceTuple(
            id="ev-1", time="2026-01-01T00:00:00Z", agent="alpha", tool="run",
            intent_id="i1", task_id="t1", event="done", args_hash="b" * 64,
        )
        schema = json.loads((SCHEMAS_DIR / "evidence.schema.json").read_text())
        _validate(t.to_dict(), schema)

    def test_set_serialization_is_deterministic(self) -> None:
        from dataclasses import dataclass
        from typing import Any

        @dataclass(frozen=True, slots=True, kw_only=True)
        class SetTuple(TypedTuple):
            vals: Any = None
            tuple_type: str = "SET"

        a = SetTuple(id="s", time="2026-01-01T00:00:00Z", vals={"alpha", "beta", "gamma"})
        b = SetTuple(id="s", time="2026-01-01T00:00:00Z", vals={"gamma", "alpha", "beta"})
        assert a.to_dict()["tuple_data"]["vals"] == ["alpha", "beta", "gamma"]
        assert a.to_json() == b.to_json()

    def test_hitl_override_rejects_ai_autonomous(self) -> None:
        bad = HitlOverrideTuple(
            problem_id="p1",
            run_id="r1",
            control_mode="AI_AUTONOMOUS",
            overridden_tuple_id="t0",
            override_type="MODEL_CHANGE",
            human_actor="reuben",
            override_reason="better fit",
        )
        with pytest.raises(TupleValidationError, match="control_mode"):
            bad.validate()

    def test_reasoning_path_validates_path_steps_and_depth(self) -> None:
        bad = ReasoningPathTuple(
            problem_id="p1",
            run_id="r1",
            control_mode="HITL_INFLUENCED",
            path_id="path-1",
            constructed_by="pi",
            path_steps=[{"step_index": 0, "transformation_id": "P", "mental_model_id": "", "bogus": 1}],
            path_depth=0,
        )
        violations = bad.validate(raise_on_error=False)
        assert any("path_depth" in v for v in violations)
        assert any("step_index" in v for v in violations)
        assert any("mental_model_id" in v for v in violations)
        assert any("unexpected keys" in v for v in violations)

    def test_non_finite_float_rejected_by_validate(self) -> None:
        bad = EvidenceTuple(
            agent="alpha",
            tool="run",
            intent_id="i1",
            task_id="t1",
            event="done",
            drift=float("nan"),
        )
        with pytest.raises(TupleValidationError, match="non-finite"):
            bad.validate()

    def test_all_other_tuple_families_validate_cleanly(self) -> None:
        promo = PromotionReceiptTuple(
            agent="alpha",
            tool="gate",
            intent_id="i1",
            task_id="t1",
            candidate_id="cand-1",
            rung_from="local",
            rung_to="linux",
            decision="allow",
            decided_by="reuben",
            policy_version="1.0",
        )
        assert promo.validate() == []

        pc = PathComparisonTuple(
            problem_id="p1",
            run_id="r1",
            control_mode="HITL_INFLUENCED",
            path_a_id="a",
            path_b_id="b",
            comparison_basis="accuracy",
            preferred_path="A",
            decided_by="reuben",
        )
        assert pc.validate() == []

        bp = BaseProfileIssuedTuple(run_id="r1", base_profile="base120")
        cm = ControlModeSetTuple(run_id="r1", control_mode="HITL_INFLUENCED")
        ea = ExperimentRunAssignedTuple(
            problem_id="p1", run_id="r1", assignee="pi", control_mode="HITL_INFLUENCED"
        )
        rv = RegistryVersionPinnedTuple(
            run_id="r1",
            transformation_registry_version="1.0",
            mental_model_registry_version="1.0",
        )
        for tup in (bp, cm, ea, rv):
            assert tup.validate() == []

        pre = PretrainingTrace(
            trace_source="synthetic",
            trace_visibility="explicit",
            governance_status="draft",
            objective="train",
            corpus_role="seed",
        )
        post = PosttrainingTrace(
            lifecycle_stage="sft",
            trace_source="human",
            trace_visibility="explicit",
            governance_status="trusted",
            objective="align",
            trace_role="supervision",
        )
        assert pre.validate() == []
        assert post.validate() == []
        assert PretrainingTrace.from_dict(pre.to_dict(), strict=True).hash == pre.hash
        assert PosttrainingTrace.from_dict(post.to_dict(), strict=True).hash == post.hash

    def test_shipped_hash_chaining_examples_pass_strict_from_dict(self) -> None:
        ex_dir = REPO_ROOT / "examples" / "hash_chaining"
        c = ContractTuple.from_dict(
            json.loads((ex_dir / "chain_step1.json").read_text(encoding="utf-8")),
            strict=True,
        )
        e = EvidenceTuple.from_dict(
            json.loads((ex_dir / "chain_step2.json").read_text(encoding="utf-8")),
            strict=True,
        )
        a = AttestTuple.from_dict(
            json.loads((ex_dir / "chain_step3.json").read_text(encoding="utf-8")),
            strict=True,
        )
        assert c.validate() == []
        assert e.validate() == []
        assert a.validate() == []
