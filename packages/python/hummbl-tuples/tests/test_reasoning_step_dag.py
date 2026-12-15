"""Tests for Phase 3: Merkle-DAG polytomy-native ReasoningStepTuple and ReasoningTrace v1 bridge."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from hummbl_tuples import (
    ReasoningStepTuple,
    TupleValidationError,
    from_reasoning_trace_v1,
    to_reasoning_trace_v1,
    verify_dag,
)


def _sample_polytomy_reticulation_trace() -> dict:
    """Diamond/polytomy trace: step-001 -> step-002 -> {step-003, step-004} -> step-005."""
    return {
        "id": "trace-24cdc1dc-9dfa-4c2f-91c9-fbf8aede5aa8",
        "topology": "dag",
        "domain": "epistemology_research_inquiry",
        "created_at": 1797273385,
        "tags": ["base120", "perspective", "inversion", "polytomy"],
        "outcome": "COMPLETE",
        "steps": [
            {
                "id": "step-001",
                "type": "hypothesis",
                "content": "Frame research from baseline Perspective (P1).",
                "parent_id": None,
                "children_ids": ["step-002"],
                "metadata": {"user_prompt": "what is research??", "base120_models": ["P1"]},
                "confidence": 0.85,
            },
            {
                "id": "step-002",
                "type": "evaluation",
                "content": "Demarcate NOT research exclusion boundary.",
                "parent_id": "step-001",
                "children_ids": ["step-003", "step-004"],
                "metadata": {"user_prompt": "what is NOT research?", "base120_models": ["P1", "DE11"]},
                "confidence": 0.8,
            },
            {
                "id": "step-003",
                "type": "evaluation",
                "content": "Invert both sides of the binary demarcation.",
                "parent_id": "step-002",
                "children_ids": ["step-005"],
                "metadata": {"base120_models": ["IN1", "IN18"]},
                "confidence": 0.85,
            },
            {
                "id": "step-004",
                "type": "observation",
                "content": "Binary gate conflates context of discovery with context of justification.",
                "parent_id": "step-002",
                "children_ids": ["step-005"],
                "metadata": {"base120_models": ["P1", "IN18"]},
                "confidence": 0.9,
            },
            {
                "id": "step-005",
                "type": "reflection",
                "content": "Synthesize Perspective and Inversion into a phase-gradient model.",
                "parent_ids": ["step-003", "step-004"],
                "children_ids": [],
                "metadata": {
                    "base120_models": ["P1", "IN1", "CO3"],
                    "lessons_learned": ["Premature falsifiability kills discovery."],
                },
                "confidence": 0.88,
            },
        ],
    }


def test_from_reasoning_trace_v1_preserves_polytomy_and_reticulation() -> None:
    trace = _sample_polytomy_reticulation_trace()
    steps = from_reasoning_trace_v1(trace, control_mode="HITL_INFLUENCED", evidence_status="PENDING")

    assert len(steps) == 5
    by_id = {s.step_id: s for s in steps}

    assert by_id["step-001"].branch_kind == "ROOT"
    assert by_id["step-002"].branch_kind == "LINEAR"
    assert by_id["step-003"].branch_kind == "SOFT_POLYTOMY"
    assert by_id["step-004"].branch_kind == "SOFT_POLYTOMY"
    assert by_id["step-005"].branch_kind == "RETICULATION"

    # Reticulation node commits transitively to BOTH parent hashes
    assert by_id["step-005"].parent_ids == ("step-003", "step-004")
    assert by_id["step-005"].previous_hashes == (by_id["step-003"].hash, by_id["step-004"].hash)

    # All multi-model annotations preserved (unlike flat ReasoningPathTuple)
    assert by_id["step-002"].base120_models == ("P1", "DE11")
    assert by_id["step-005"].base120_models == ("P1", "IN1", "CO3")

    # Every step passes strict runtime validation and full DAG verification
    for s in steps:
        assert s.validate() == []
        rt = ReasoningStepTuple.from_dict(s.to_dict(), strict=True)
        assert rt.hash == s.hash

    assert verify_dag(steps) is True


def test_merkle_dag_detects_ancestor_splice_through_reticulation() -> None:
    """Tampering with root or either fork tine invalidates the convergent synthesis node."""
    steps = from_reasoning_trace_v1(_sample_polytomy_reticulation_trace())
    by_id = {s.step_id: s for s in steps}

    # Tamper step-003 (one tine of the polytomy)
    s3_evil = ReasoningStepTuple(
        id=by_id["step-003"].id,
        time=by_id["step-003"].time,
        problem_id=by_id["step-003"].problem_id,
        run_id=by_id["step-003"].run_id,
        control_mode=by_id["step-003"].control_mode,
        previous_hashes=list(by_id["step-003"].previous_hashes),
        trace_id=by_id["step-003"].trace_id,
        step_id="step-003",
        step_type="evaluation",
        content="TAMPERED INVERSION",
        parent_ids=list(by_id["step-003"].parent_ids),
        children_ids=list(by_id["step-003"].children_ids),
        branch_kind=by_id["step-003"].branch_kind,
        base120_models=list(by_id["step-003"].base120_models),
        confidence=0.85,
        evidence_status="PENDING",
    )
    assert s3_evil.hash != by_id["step-003"].hash

    tampered_dag = [by_id["step-001"], by_id["step-002"], s3_evil, by_id["step-004"], by_id["step-005"]]
    assert verify_dag(tampered_dag) is False

    # Relinking step-005 to s3_evil changes step-005's transitive hash while keeping content_hash stable
    s5_relinked = by_id["step-005"].with_parents([s3_evil.hash, by_id["step-004"].hash])
    assert s5_relinked.content_hash == by_id["step-005"].content_hash
    assert s5_relinked.hash != by_id["step-005"].hash
    assert verify_dag([by_id["step-001"], by_id["step-002"], s3_evil, by_id["step-004"], s5_relinked]) is True


def test_verify_dag_rejects_cycles_duplicates_and_dangling_parents() -> None:
    s1 = ReasoningStepTuple(
        problem_id="p",
        run_id="r",
        control_mode="HITL_INFLUENCED",
        trace_id="tr",
        step_id="s1",
        step_type="hypothesis",
        content="a",
        parent_ids=["s2"],
        previous_hashes=["a" * 64],
        branch_kind="LINEAR",
    )
    s2 = ReasoningStepTuple(
        problem_id="p",
        run_id="r",
        control_mode="HITL_INFLUENCED",
        trace_id="tr",
        step_id="s2",
        step_type="evaluation",
        content="b",
        parent_ids=["s1"],
        previous_hashes=[s1.hash],
        branch_kind="LINEAR",
    )
    assert verify_dag([s1, s2]) is False
    assert verify_dag([s1, s1]) is False

    # Cycle rejected at trace ingestion time too
    cyclic_trace = {
        "id": "tr-cycle",
        "domain": "test",
        "steps": [
            {"id": "a", "type": "hypothesis", "content": "x", "parent_id": "b"},
            {"id": "b", "type": "evaluation", "content": "y", "parent_id": "a"},
        ],
    }
    with pytest.raises(ValueError, match="cycle"):
        from_reasoning_trace_v1(cyclic_trace)


def test_to_reasoning_trace_v1_round_trip_preserves_hashes_and_metadata() -> None:
    trace = _sample_polytomy_reticulation_trace()
    steps = from_reasoning_trace_v1(trace)
    exported = to_reasoning_trace_v1(steps, topology="dag", outcome="COMPLETE", tags=["base120"])

    assert exported["id"] == trace["id"]
    assert exported["domain"] == trace["domain"]
    assert len(exported["steps"]) == 5
    # Re-importing exported trace reproduces identical transitive hashes
    reimported = from_reasoning_trace_v1(exported)
    assert [s.hash for s in reimported] == [s.hash for s in steps]
    assert verify_dag(reimported) is True


def test_native_trace_round_trip_preserves_topology_confidence_and_timestamp() -> None:
    import json
    import sys

    hummbl_pkg = REPO_ROOT.parent / "hummbl"
    if str(hummbl_pkg) not in sys.path:
        sys.path.insert(0, str(hummbl_pkg))
    from hummbl.reasoning import ReasoningTopology, ReasoningTrace

    trace = {
        "id": "tr-native",
        "domain": "d",
        "created_at": 123,
        "steps": [
            {"id": "a", "type": "hypothesis", "content": "x",
             "timestamp": 12.5, "confidence": None},
        ],
    }
    steps = from_reasoning_trace_v1(trace)
    assert steps[0].confidence == 0.5
    assert steps[0].time == "1970-01-01T00:00:12Z"

    exported = to_reasoning_trace_v1(steps)
    assert exported["topology"] == "graph"
    native = ReasoningTrace.from_json(json.dumps(exported))
    assert native.topology is ReasoningTopology.GRAPH
    assert native.steps[0].timestamp == 12.0
    assert native.steps[0].confidence == 0.5


def test_verify_dag_is_order_independent_and_deep() -> None:
    steps = []
    prev: list[str] = []
    for i in range(1100):
        step = ReasoningStepTuple(
            problem_id="p", run_id="r", control_mode="HITL_INFLUENCED",
            trace_id="t", step_id=str(i), content="x",
            parent_ids=[str(i - 1)] if i else [], previous_hashes=prev,
        )
        prev = [step.hash]
        steps.append(step)
    assert verify_dag(steps) is True
    assert verify_dag(list(reversed(steps))) is True


def test_reasoning_step_array_shapes_validated() -> None:
    cases = [
        {"parent_ids": "abc"},
        {"children_ids": [1]},
        {"base120_models": [None]},
        {"previous_hashes": {}},
        {"previous_hashes": None},
    ]
    for kwargs in cases:
        step = ReasoningStepTuple(
            problem_id="p", run_id="r", control_mode="HITL_INFLUENCED",
            trace_id="t", step_id="s", content="c", **kwargs,
        )
        violations = step.validate(raise_on_error=False)
        assert violations, kwargs


def test_reasoning_step_validation_and_schema_presence() -> None:
    schema_path = REPO_ROOT / "schemas" / "reasoning_step.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["properties"]["tuple_type"]["const"] == "REASONING_STEP"

    bad = ReasoningStepTuple(
        problem_id="p",
        run_id="r",
        control_mode="HITL_INFLUENCED",
        previous_hashes=["not-hex"],
        trace_id="tr",
        step_id="s1",
        step_type="bogus_type",
        content="hi",
        branch_kind="INVALID_FORK",
        confidence=1.5,
        evidence_status="PENDING",
    )
    violations = bad.validate(raise_on_error=False)
    assert any("step_type" in v for v in violations)
    assert any("branch_kind" in v for v in violations)
    assert any("confidence" in v for v in violations)
    assert any("previous_hashes[0]" in v for v in violations)

    with pytest.raises(TupleValidationError):
        bad.validate()
