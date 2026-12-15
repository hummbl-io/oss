from __future__ import annotations

import hmac
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .base import BaseNTuple, _thaw_value


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelCandidateTuple(BaseNTuple):
    """A candidate mental model proposed for a transformation.

    Schema: model_candidate.schema.json
    Required tuple_data: transformation_id, mental_model_id, candidate_rank, proposed_by
    """

    transformation_id: str = ""
    mental_model_id: str = ""
    candidate_rank: int = 1
    proposed_by: str = ""
    selection_rationale: Optional[str] = None
    confidence: Optional[float] = None
    tuple_type: str = "MODEL_CANDIDATE"


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelSelectedTuple(BaseNTuple):
    """The mental model selected for a transformation.

    Schema: model_selected.schema.json
    Required tuple_data: transformation_id, mental_model_id, selected_by, selection_rationale
    """

    transformation_id: str = ""
    mental_model_id: str = ""
    selected_by: str = ""
    selection_rationale: str = ""
    candidate_count: Optional[int] = None
    confidence: Optional[float] = None
    tuple_type: str = "MODEL_SELECTED"


@dataclass(frozen=True, slots=True, kw_only=True)
class TransformationCandidateTuple(BaseNTuple):
    """A candidate transformation proposed for a problem.

    Schema: transformation_candidate.schema.json
    Required tuple_data: transformation_id, candidate_rank, proposed_by, selection_rationale
    """

    transformation_id: str = ""
    candidate_rank: int = 1
    proposed_by: str = ""
    selection_rationale: str = ""
    confidence: Optional[float] = None
    tuple_type: str = "TRANSFORMATION_CANDIDATE"


@dataclass(frozen=True, slots=True, kw_only=True)
class TransformationSelectedTuple(BaseNTuple):
    """The transformation selected for a problem.

    Schema: transformation_selected.schema.json
    Required tuple_data: transformation_id, selected_by, selection_rationale
    """

    transformation_id: str = ""
    selected_by: str = ""
    selection_rationale: str = ""
    candidate_count: Optional[int] = None
    confidence: Optional[float] = None
    tuple_type: str = "TRANSFORMATION_SELECTED"


@dataclass(frozen=True, slots=True, kw_only=True)
class HitlOverrideTuple(BaseNTuple):
    """A human-in-the-loop override of a prior tuple decision.

    Schema: hitl_override.schema.json
    Required tuple_data: overridden_tuple_id, override_type, human_actor, override_reason
    """

    overridden_tuple_id: str = ""
    override_type: str = ""
    human_actor: str = ""
    override_reason: str = ""
    replacement_transformation_id: Optional[str] = None
    replacement_mental_model_id: Optional[str] = None
    tuple_type: str = "HITL_OVERRIDE"


@dataclass(frozen=True, slots=True, kw_only=True)
class ReasoningPathTuple(BaseNTuple):
    """A reasoning path constructed from a sequence of transformation steps.

    Schema: reasoning_path.schema.json
    Required tuple_data: path_id, constructed_by, path_steps
    path_steps items: {step_index: int, transformation_id: str, mental_model_id: str}
    """

    path_id: str = ""
    constructed_by: str = ""
    path_steps: List[Dict[str, object]] = field(default_factory=list)
    path_depth: Optional[int] = None
    tuple_type: str = "REASONING_PATH"


@dataclass(frozen=True, slots=True, kw_only=True)
class PathComparisonTuple(BaseNTuple):
    """Comparison of two reasoning paths.

    Schema: path_comparison.schema.json
    Required tuple_data: path_a_id, path_b_id, comparison_basis, preferred_path, decided_by
    """

    path_a_id: str = ""
    path_b_id: str = ""
    comparison_basis: str = ""
    preferred_path: str = ""
    decided_by: str = ""
    notes: Optional[str] = None
    tuple_type: str = "PATH_COMPARISON"


@dataclass(frozen=True, slots=True, kw_only=True)
class TraceEvidenceTuple(BaseNTuple):
    """Evidence supporting or refuting a claim along a reasoning path.

    Schema: trace_evidence_tuple.schema.json
    Required tuple_data: path_id, claim, evidence_status, metric_bundle
    """

    path_id: str = ""
    claim: str = ""
    evidence_status: str = ""
    metric_bundle: Dict[str, object] = field(default_factory=dict)
    notes: Optional[str] = None
    tuple_type: str = "TRACE_EVIDENCE"


@dataclass(frozen=True, slots=True, kw_only=True)
class ReasoningStepTuple(BaseNTuple):
    """A Merkle-DAG, polytomy-native reasoning step tuple.

    Preserves full DAG topology (roots, linear steps, polytomy forks, and
    reticulation / convergent synthesis nodes) with multi-parent transitive
    SHA-256 ``previous_hashes``.

    Schema: reasoning_step.schema.json
    """

    # Layer 4 — Merkle-DAG integrity (optional, top-level envelope)
    previous_hashes: List[str] = field(default_factory=list)
    signature: Optional[str] = None

    # Tuple data — DAG step payload
    trace_id: str = ""
    step_id: str = ""
    step_type: str = "hypothesis"
    content: str = ""
    parent_ids: List[str] = field(default_factory=list)
    children_ids: List[str] = field(default_factory=list)
    branch_kind: str = "ROOT"
    base120_models: List[str] = field(default_factory=list)
    confidence: float = 0.5
    evidence_status: str = "PENDING"
    metadata: Optional[Dict[str, Any]] = None
    tuple_type: str = "REASONING_STEP"

    @classmethod
    def _envelope_fields(cls) -> tuple[str, ...]:
        return (
            "tuple_type",
            "id",
            "time",
            "problem_id",
            "run_id",
            "control_mode",
            "previous_hashes",
            "signature",
        )

    def with_parents(self, parent_hashes: Sequence[str]) -> ReasoningStepTuple:
        """Return a new frozen step linked to ``parent_hashes`` (Merkle-DAG edge)."""
        updates: dict[str, Any] = {f.name: getattr(self, f.name) for f in fields(self)}
        updates["previous_hashes"] = list(parent_hashes)
        return type(self)(**updates)

    def verify_parents(self, expected_hashes: Sequence[str]) -> bool:
        """Constant-time verification of every hash in ``self.previous_hashes``."""
        actual = self.previous_hashes
        if len(actual) != len(expected_hashes):
            return False
        for cur, exp in zip(actual, expected_hashes):
            if not isinstance(cur, str) or not isinstance(exp, str):
                return False
            if not hmac.compare_digest(cur.encode("utf-8"), exp.encode("utf-8")):
                return False
        return True


def verify_dag(steps: Sequence[ReasoningStepTuple]) -> bool:
    """Verify acyclicity and transitive Merkle-DAG hash integrity across ``steps``.

    Checks that:
    - All ``step_id`` values are unique.
    - Every ``parent_id`` exists in ``steps`` and the parent graph is acyclic.
    - Every step's ``previous_hashes`` has the same length as ``parent_ids`` and
      matches ``[by_id[pid].hash for pid in step.parent_ids]`` in constant time.

    Returns True for an empty sequence.
    """
    if not steps:
        return True

    by_id: dict[str, ReasoningStepTuple] = {}
    for step in steps:
        if not step.step_id or step.step_id in by_id:
            return False
        by_id[step.step_id] = step

    # Cycle detection (3-color DFS: 0=unvisited, 1=visiting, 2=visited)
    color: dict[str, int] = {sid: 0 for sid in by_id}

    def _has_cycle_iterative(root: str) -> bool:
        # Explicit stack avoids Python's recursion limit for deep traces.
        stack: list[tuple[str, int]] = [(root, 0)]
        color[root] = 1
        while stack:
            sid, idx = stack[-1]
            parents = by_id[sid].parent_ids
            if idx >= len(parents):
                color[sid] = 2
                stack.pop()
                continue
            pid = parents[idx]
            stack[-1] = (sid, idx + 1)
            if pid not in by_id:
                return True
            if color[pid] == 1:
                return True
            if color[pid] == 0:
                color[pid] = 1
                stack.append((pid, 0))
        return False

    for sid in by_id:
        if color[sid] == 0 and _has_cycle_iterative(sid):
            return False

    # Verify Merkle-DAG parent hash links
    for step in steps:
        expected = [by_id[pid].hash for pid in step.parent_ids]
        if not step.verify_parents(expected):
            return False

    return True


def _classify_branch_kind(
    parent_ids: Sequence[str],
    sibling_counts: Mapping[str, int],
) -> str:
    if len(parent_ids) == 0:
        return "ROOT"
    if len(parent_ids) >= 2:
        return "RETICULATION"
    if sibling_counts.get(parent_ids[0], 0) > 1:
        return "SOFT_POLYTOMY"
    return "LINEAR"


def _trace_timestamp_epoch(value: str) -> float:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _format_trace_timestamp(created_at: Any) -> str:
    if isinstance(created_at, (int, float)):
        return datetime.fromtimestamp(float(created_at), tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    if isinstance(created_at, str) and created_at:
        return created_at
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _step_timestamp(raw: Mapping[str, Any], fallback: str) -> str:
    """Preserve a native step timestamp when present, else use the trace time."""
    if "timestamp" in raw and raw["timestamp"] is not None:
        return _format_trace_timestamp(raw["timestamp"])
    return fallback


def from_reasoning_trace_v1(
    trace: Mapping[str, Any],
    *,
    control_mode: str = "HITL_INFLUENCED",
    evidence_status: str = "PENDING",
) -> list[ReasoningStepTuple]:
    """Convert a native HUMMBL ReasoningTrace (v1) dict into a Merkle-DAG of ReasoningStepTuples.

    Topologically sorts steps so every child and reticulation step receives
    real transitive ``previous_hashes`` from its parent tuples.
    Raises ``ValueError`` if the trace contains cycles or dangling parent IDs.
    """
    trace_id = str(trace.get("id") or "")
    problem_id = str(trace.get("domain") or "reasoning_trace")
    ts = _format_trace_timestamp(trace.get("created_at"))
    raw_steps = list(trace.get("steps") or [])
    if not raw_steps:
        return []

    raw_by_id: dict[str, Mapping[str, Any]] = {}
    parents_map: dict[str, list[str]] = {}
    sibling_counts: dict[str, int] = {}

    for raw in raw_steps:
        sid = str(raw["id"])
        if sid in raw_by_id:
            raise ValueError(f"Duplicate step id in ReasoningTrace: {sid!r}")
        raw_by_id[sid] = raw
        if "parent_ids" in raw and raw["parent_ids"] is not None:
            pids = [str(p) for p in raw["parent_ids"]]
        elif raw.get("parent_id") is not None:
            pids = [str(raw["parent_id"])]
        else:
            pids = []
        parents_map[sid] = pids
        for pid in pids:
            sibling_counts[pid] = sibling_counts.get(pid, 0) + 1

    for sid, pids in parents_map.items():
        for pid in pids:
            if pid not in raw_by_id:
                raise ValueError(f"Step {sid!r} references missing parent {pid!r}")

    # Kahn topological sort preserving original order as tie-breaker
    order_index = {str(raw["id"]): idx for idx, raw in enumerate(raw_steps)}
    indegree = {sid: len(pids) for sid, pids in parents_map.items()}
    children_adj: dict[str, list[str]] = {sid: [] for sid in raw_by_id}
    for sid, pids in parents_map.items():
        for pid in pids:
            children_adj[pid].append(sid)

    ready = sorted([sid for sid, deg in indegree.items() if deg == 0], key=order_index.__getitem__)
    topo: list[str] = []
    while ready:
        cur = ready.pop(0)
        topo.append(cur)
        for child in children_adj[cur]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
                ready.sort(key=order_index.__getitem__)

    if len(topo) != len(raw_steps):
        raise ValueError("ReasoningTrace contains a cycle; Merkle-DAG conversion requires a DAG")

    built: dict[str, ReasoningStepTuple] = {}
    result: list[ReasoningStepTuple] = []

    for sid in topo:
        raw = raw_by_id[sid]
        pids = parents_map[sid]
        prev_hashes = [built[pid].hash for pid in pids]
        meta_raw = dict(raw.get("metadata") or {})
        models = [str(m) for m in meta_raw.pop("base120_models", [])]
        branch_kind = str(raw.get("branch_kind") or _classify_branch_kind(pids, sibling_counts))
        step_status = str(raw.get("evidence_status") or evidence_status)
        raw_confidence = raw.get("confidence")
        confidence = 0.5 if raw_confidence is None else float(raw_confidence)

        tup = ReasoningStepTuple(
            id=f"{trace_id}:{sid}" if trace_id else sid,
            time=_step_timestamp(raw, ts),
            problem_id=problem_id,
            run_id=trace_id or "trace",
            control_mode=control_mode,
            previous_hashes=prev_hashes,
            trace_id=trace_id or "trace",
            step_id=sid,
            step_type=str(raw.get("type") or "hypothesis"),
            content=str(raw.get("content") or ""),
            parent_ids=pids,
            children_ids=[str(c) for c in (raw.get("children_ids") or [])],
            branch_kind=branch_kind,
            base120_models=models,
            confidence=confidence,
            evidence_status=step_status,
            metadata=meta_raw or None,
        )
        built[sid] = tup
        result.append(tup)

    return result


def to_reasoning_trace_v1(
    steps: Sequence[ReasoningStepTuple],
    *,
    topology: str = "graph",
    outcome: str = "COMPLETE",
    tags: Sequence[str] = (),
) -> dict[str, Any]:
    """Convert a sequence of ``ReasoningStepTuple``s back into HUMMBL ReasoningTrace (v1) dict."""
    if not steps:
        return {
            "id": "",
            "topology": topology,
            "domain": "",
            "created_at": "",
            "tags": list(tags),
            "outcome": outcome,
            "steps": [],
        }

    first = steps[0]
    out_steps: list[dict[str, Any]] = []
    for s in steps:
        meta = _thaw_value(s.metadata) if s.metadata else {}
        if s.base120_models:
            meta["base120_models"] = list(s.base120_models)
        entry: dict[str, Any] = {
            "id": s.step_id,
            "type": s.step_type,
            "content": s.content,
            "parent_id": s.parent_ids[0] if len(s.parent_ids) == 1 else None,
            "parent_ids": list(s.parent_ids),
            "children_ids": list(s.children_ids),
            "branch_kind": s.branch_kind,
            "evidence_status": s.evidence_status,
            "previous_hashes": list(s.previous_hashes),
            "hash": s.hash,
            "metadata": meta,
            "timestamp": _trace_timestamp_epoch(s.time),
            "confidence": s.confidence,
        }
        out_steps.append(entry)

    return {
        "id": first.trace_id,
        "topology": topology,
        "domain": first.problem_id,
        "created_at": first.time,
        "tags": list(tags),
        "outcome": outcome,
        "steps": out_steps,
    }
