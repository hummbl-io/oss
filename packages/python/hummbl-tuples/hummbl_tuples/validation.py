"""Runtime schema validation for HUMMBL Typed Tuples (stdlib-only).

Enforces the field-level invariants declared in ``schemas/*.schema.json``:
- Required non-empty strings (``minLength: 1``)
- Closed enum constraints (``state``, ``control_mode``, ``evidence_status``, etc.)
- Required non-empty sequences and item structures (e.g., ``ReasoningPathTuple.path_steps``)
- Numeric bounds (``tier >= 1``, ``candidate_rank >= 1``, ``path_depth >= 1``)
- Layer 4 hash pattern (64-char lowercase hex on ``previous_hash`` and ``args_hash``)
- Finite-number check (RFC 8785 forbids ``NaN`` and ``+/-Infinity``)
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .base import TypedTuple

_HEX64_RE = re.compile(r"^[a-f0-9]{64}$")

IDP_STATES: frozenset[str] = frozenset({"ok", "blocked", "error"})
BASEN_CONTROL_MODES: frozenset[str] = frozenset(
    {
        "AI_AUTONOMOUS",
        "AI_PROPOSE_HUMAN_CONFIRM",
        "HITL_INFLUENCED",
        "HITL_CONTROLLED",
        "HOTL_SUPERVISED",
    }
)
HITL_OVERRIDE_CONTROL_MODES: frozenset[str] = frozenset(
    {
        "AI_PROPOSE_HUMAN_CONFIRM",
        "HITL_INFLUENCED",
        "HITL_CONTROLLED",
        "HOTL_SUPERVISED",
    }
)
HITL_OVERRIDE_TYPES: frozenset[str] = frozenset(
    {
        "TRANSFORMATION_CHANGE",
        "MODEL_CHANGE",
        "PATH_PRUNE",
        "PATH_FREEZE",
        "FORCED_SELECTION",
    }
)
EVIDENCE_STATUSES: frozenset[str] = frozenset({"SUPPORTED", "UNSUPPORTED", "MIXED", "PENDING"})
REASONING_STEP_TYPES: frozenset[str] = frozenset(
    {"hypothesis", "action", "observation", "evaluation", "decision", "reflection"}
)
REASONING_BRANCH_KINDS: frozenset[str] = frozenset(
    {"ROOT", "LINEAR", "SOFT_POLYTOMY", "HARD_POLYTOMY", "RETICULATION"}
)
PATH_PREFERENCES: frozenset[str] = frozenset({"A", "B", "TIE", "INCONCLUSIVE"})
PROMOTION_DECISIONS: frozenset[str] = frozenset({"allow", "deny", "hold", "shadow"})
POSTTRAINING_STAGES: frozenset[str] = frozenset(
    {"sft", "preference_optimization", "rl", "eval", "test_time"}
)
TRACE_SOURCES_PRE: frozenset[str] = frozenset(
    {"human", "teacher_model", "execution_derived", "synthetic", "latent", "distilled"}
)
TRACE_SOURCES_POST: frozenset[str] = TRACE_SOURCES_PRE | frozenset({"sampled"})
TRACE_VISIBILITIES: frozenset[str] = frozenset({"explicit", "compressed", "latent", "reconstructed"})
GOVERNANCE_STATUSES: frozenset[str] = frozenset(
    {"draft", "trusted", "provisional", "sanitized", "publishable", "restricted"}
)
TRACE_ROLES: frozenset[str] = frozenset(
    {"supervision", "reward_signal", "debug", "evidence", "safety", "publication"}
)


class TupleValidationError(ValueError):
    """Raised when a TypedTuple fails runtime schema validation."""

    def __init__(self, tuple_cls: str, violations: Sequence[str]) -> None:
        self.tuple_cls = tuple_cls
        self.violations: tuple[str, ...] = tuple(violations)
        summary = "; ".join(self.violations)
        super().__init__(f"{tuple_cls} validation failed ({len(self.violations)} error(s)): {summary}")


@dataclass(frozen=True, slots=True)
class _TupleRules:
    required_nonempty_str: tuple[str, ...] = ()
    enums: tuple[tuple[str, frozenset[str]], ...] = ()
    min_int: tuple[tuple[str, int], ...] = ()
    nonempty_seq: tuple[str, ...] = ()
    hex64_optional: tuple[str, ...] = ()


_IDP_ENV_REQUIRED = ("tuple_type", "id", "time", "state", "agent", "tool", "intent_id", "task_id")
_IDP_ENV_ENUMS = (("state", IDP_STATES),)
_IDP_ENV_HEX64 = ("previous_hash", "args_hash")

_BASEN_ENV_REQUIRED = ("tuple_type", "id", "time", "problem_id", "run_id", "control_mode")
_BASEN_ENV_ENUMS = (("control_mode", BASEN_CONTROL_MODES),)

_NODEZERO_ENV_REQUIRED = ("tuple_type", "id", "time", "run_id")
_NODEZERO_EXP_ENV_REQUIRED = ("tuple_type", "id", "time", "problem_id", "run_id")

_RULES_BY_CLASS: dict[str, _TupleRules] = {
    # IDP governance tuples
    "ContractTuple": _TupleRules(
        required_nonempty_str=(*_IDP_ENV_REQUIRED, "objective", "risk_tier"),
        enums=_IDP_ENV_ENUMS,
        min_int=(("tier", 0),),
        hex64_optional=_IDP_ENV_HEX64,
    ),
    "DCTTuple": _TupleRules(
        required_nonempty_str=(*_IDP_ENV_REQUIRED, "issuer", "subject"),
        enums=_IDP_ENV_ENUMS,
        min_int=(("tier", 0),),
        hex64_optional=_IDP_ENV_HEX64,
    ),
    "DCTXTuple": _TupleRules(
        required_nonempty_str=(*_IDP_ENV_REQUIRED, "event"),
        enums=_IDP_ENV_ENUMS,
        min_int=(("tier", 0),),
        hex64_optional=_IDP_ENV_HEX64,
    ),
    "PromotionReceiptTuple": _TupleRules(
        required_nonempty_str=(
            *_IDP_ENV_REQUIRED,
            "candidate_id",
            "rung_from",
            "rung_to",
            "decision",
            "decided_by",
            "policy_version",
        ),
        enums=(*_IDP_ENV_ENUMS, ("decision", PROMOTION_DECISIONS)),
        min_int=(("tier", 0),),
        hex64_optional=_IDP_ENV_HEX64,
    ),
    "RevocationTuple": _TupleRules(
        required_nonempty_str=(*_IDP_ENV_REQUIRED, "token_id", "subject", "revoked_by", "reason"),
        enums=_IDP_ENV_ENUMS,
        min_int=(("tier", 0),),
        hex64_optional=_IDP_ENV_HEX64,
    ),
    "EvidenceTuple": _TupleRules(
        required_nonempty_str=(*_IDP_ENV_REQUIRED, "event"),
        enums=_IDP_ENV_ENUMS,
        min_int=(("tier", 0),),
        hex64_optional=_IDP_ENV_HEX64,
    ),
    "AttestTuple": _TupleRules(
        required_nonempty_str=(*_IDP_ENV_REQUIRED, "event", "evidence_hash", "verifier_id"),
        enums=_IDP_ENV_ENUMS,
        min_int=(("tier", 0),),
        hex64_optional=_IDP_ENV_HEX64,
    ),
    "SystemTuple": _TupleRules(
        required_nonempty_str=(*_IDP_ENV_REQUIRED, "event"),
        enums=_IDP_ENV_ENUMS,
        min_int=(("tier", 0),),
        hex64_optional=_IDP_ENV_HEX64,
    ),
    # BaseN experiment tuples
    "ModelCandidateTuple": _TupleRules(
        required_nonempty_str=(
            *_BASEN_ENV_REQUIRED,
            "transformation_id",
            "mental_model_id",
            "proposed_by",
        ),
        enums=_BASEN_ENV_ENUMS,
        min_int=(("candidate_rank", 1),),
    ),
    "ModelSelectedTuple": _TupleRules(
        required_nonempty_str=(
            *_BASEN_ENV_REQUIRED,
            "transformation_id",
            "mental_model_id",
            "selected_by",
            "selection_rationale",
        ),
        enums=_BASEN_ENV_ENUMS,
    ),
    "TransformationCandidateTuple": _TupleRules(
        required_nonempty_str=(
            *_BASEN_ENV_REQUIRED,
            "transformation_id",
            "proposed_by",
            "selection_rationale",
        ),
        enums=_BASEN_ENV_ENUMS,
        min_int=(("candidate_rank", 1),),
    ),
    "TransformationSelectedTuple": _TupleRules(
        required_nonempty_str=(
            *_BASEN_ENV_REQUIRED,
            "transformation_id",
            "selected_by",
            "selection_rationale",
        ),
        enums=_BASEN_ENV_ENUMS,
    ),
    "HitlOverrideTuple": _TupleRules(
        required_nonempty_str=(
            *_BASEN_ENV_REQUIRED,
            "overridden_tuple_id",
            "override_type",
            "human_actor",
            "override_reason",
        ),
        enums=(
            ("control_mode", HITL_OVERRIDE_CONTROL_MODES),
            ("override_type", HITL_OVERRIDE_TYPES),
        ),
    ),
    "ReasoningPathTuple": _TupleRules(
        required_nonempty_str=(*_BASEN_ENV_REQUIRED, "path_id", "constructed_by"),
        enums=_BASEN_ENV_ENUMS,
        min_int=(("path_depth", 1),),
        nonempty_seq=("path_steps",),
    ),
    "PathComparisonTuple": _TupleRules(
        required_nonempty_str=(
            *_BASEN_ENV_REQUIRED,
            "path_a_id",
            "path_b_id",
            "comparison_basis",
            "preferred_path",
            "decided_by",
        ),
        enums=(*_BASEN_ENV_ENUMS, ("preferred_path", PATH_PREFERENCES)),
    ),
    "TraceEvidenceTuple": _TupleRules(
        required_nonempty_str=(*_BASEN_ENV_REQUIRED, "path_id", "claim", "evidence_status"),
        enums=(*_BASEN_ENV_ENUMS, ("evidence_status", EVIDENCE_STATUSES)),
    ),
    "ReasoningStepTuple": _TupleRules(
        required_nonempty_str=(
            *_BASEN_ENV_REQUIRED,
            "trace_id",
            "step_id",
            "step_type",
            "content",
            "branch_kind",
            "evidence_status",
        ),
        enums=(
            *_BASEN_ENV_ENUMS,
            ("step_type", REASONING_STEP_TYPES),
            ("branch_kind", REASONING_BRANCH_KINDS),
            ("evidence_status", EVIDENCE_STATUSES),
        ),
    ),
    # Nodezero experiment-control tuples
    "BaseProfileIssuedTuple": _TupleRules(
        required_nonempty_str=(*_NODEZERO_ENV_REQUIRED, "issued_by", "base_profile"),
    ),
    "ControlModeSetTuple": _TupleRules(
        required_nonempty_str=(*_NODEZERO_ENV_REQUIRED, "issued_by", "control_mode"),
        enums=(("control_mode", BASEN_CONTROL_MODES),),
    ),
    "ExperimentRunAssignedTuple": _TupleRules(
        required_nonempty_str=(
            *_NODEZERO_EXP_ENV_REQUIRED,
            "issued_by",
            "assignee",
            "control_mode",
        ),
        enums=(("control_mode", BASEN_CONTROL_MODES),),
    ),
    "RegistryVersionPinnedTuple": _TupleRules(
        required_nonempty_str=(
            *_NODEZERO_ENV_REQUIRED,
            "issued_by",
            "transformation_registry_version",
            "mental_model_registry_version",
        ),
    ),
    # Trace artifacts
    "PretrainingTrace": _TupleRules(
        required_nonempty_str=(
            "id",
            "time",
            "artifact_type",
            "lifecycle_stage",
            "trace_source",
            "trace_visibility",
            "governance_status",
            "objective",
            "corpus_role",
        ),
        enums=(
            ("lifecycle_stage", frozenset({"pretraining"})),
            ("trace_source", TRACE_SOURCES_PRE),
            ("trace_visibility", TRACE_VISIBILITIES),
            ("governance_status", GOVERNANCE_STATUSES),
        ),
    ),
    "PosttrainingTrace": _TupleRules(
        required_nonempty_str=(
            "id",
            "time",
            "artifact_type",
            "lifecycle_stage",
            "trace_source",
            "trace_visibility",
            "governance_status",
            "objective",
            "trace_role",
        ),
        enums=(
            ("lifecycle_stage", POSTTRAINING_STAGES),
            ("trace_source", TRACE_SOURCES_POST),
            ("trace_visibility", TRACE_VISIBILITIES),
            ("governance_status", GOVERNANCE_STATUSES),
            ("trace_role", TRACE_ROLES),
        ),
    ),
}


def _check_finite_numbers(value: Any, path: str, violations: list[str]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            violations.append(f"{path}: non-finite float {value!r} forbidden by RFC 8785")
        return
    if isinstance(value, Mapping):
        for k, v in value.items():
            _check_finite_numbers(v, f"{path}.{k}", violations)
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for i, item in enumerate(value):
            _check_finite_numbers(item, f"{path}[{i}]", violations)


_FIELD_TYPES: dict[str, dict[str, tuple[type, ...]]] = {
    "IDPTuple": {
        "drift": (int, float),
        "tier": (int,),
    },
    "ContractTuple": {
        "allowed_tools": (list, tuple),
        "outputs": (list, tuple),
        "denied_tools": (list, tuple),
        "inputs": (list, tuple),
        "evidence_requirements": (list, tuple),
        "max_subdelegation_depth": (int,),
    },
    "EvidenceTuple": {
        "duration_s": (int, float),
        "warnings_count": (int,),
        "agents_ready": (bool,),
        "budget_exceeded": (bool,),
    },
    "AttestTuple": {
        "passed": (bool,),
        "findings": (list, tuple),
    },
    "DCTTuple": {"ops_allowed": (list, tuple)},
    "SystemTuple": {"ops_allowed": (list, tuple)},
    "DCTXTuple": {"chain_depth": (int,)},
    "ReasoningStepTuple": {
        "parent_ids": (list, tuple),
        "children_ids": (list, tuple),
        "base120_models": (list, tuple),
        "previous_hashes": (list, tuple),
        "metadata": (Mapping,),
    },
}


def _check_declared_types(instance: Any, violations: list[str]) -> None:
    """Catch schema-invalid primitive/container types on strict ingestion."""
    checks = dict(_FIELD_TYPES.get("IDPTuple", {}))
    checks.update(_FIELD_TYPES.get(type(instance).__name__, {}))
    for name, types in checks.items():
        val = getattr(instance, name, None)
        if val is None:
            continue
        if isinstance(val, bool) and bool not in types:
            violations.append(f"{name}: must be {'/'.join(t.__name__ for t in types)}, got bool")
            continue
        if not isinstance(val, types):
            violations.append(
                f"{name}: must be {'/'.join(t.__name__ for t in types)}, got {type(val).__name__}"
            )
            continue
        if isinstance(val, (list, tuple)):
            for idx, item in enumerate(val):
                if not isinstance(item, str):
                    violations.append(f"{name}[{idx}]: must be string, got {type(item).__name__}")


def _validate_path_steps(steps: Any, violations: list[str]) -> None:
    if not isinstance(steps, Sequence) or isinstance(steps, (str, bytes)):
        violations.append("path_steps: must be a non-empty sequence")
        return
    required_keys = {"step_index", "transformation_id", "mental_model_id"}
    for i, step in enumerate(steps):
        if not isinstance(step, Mapping):
            violations.append(f"path_steps[{i}]: must be a mapping")
            continue
        extra = set(step.keys()) - required_keys
        missing = required_keys - set(step.keys())
        if missing:
            violations.append(f"path_steps[{i}]: missing keys {sorted(missing)}")
        if extra:
            violations.append(f"path_steps[{i}]: unexpected keys {sorted(extra)}")
        idx = step.get("step_index")
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 1:
            violations.append(f"path_steps[{i}].step_index: must be integer >= 1, got {idx!r}")
        for key in ("transformation_id", "mental_model_id"):
            val = step.get(key)
            if not isinstance(val, str) or not val:
                violations.append(f"path_steps[{i}].{key}: must be a non-empty string")


def validate_tuple(instance: TypedTuple, *, raise_on_error: bool = True) -> list[str]:
    """Validate ``instance`` against its schema rules.

    Returns a list of human-readable violation strings (empty if valid).
    Raises ``TupleValidationError`` when ``raise_on_error=True`` and violations exist.
    """
    violations: list[str] = []
    cls_name = type(instance).__name__

    # Universal Layer 1 checks
    for name in ("tuple_type", "id", "time"):
        val = getattr(instance, name, None)
        if not isinstance(val, str) or not val:
            violations.append(f"{name}: must be a non-empty string")

    # Finite-number check across all fields
    for f in fields(instance):
        _check_finite_numbers(getattr(instance, f.name), f.name, violations)

    _check_declared_types(instance, violations)

    rules = _RULES_BY_CLASS.get(cls_name)
    if rules is not None:
        for name in rules.required_nonempty_str:
            if name in ("tuple_type", "id", "time"):
                continue  # already checked above
            val = getattr(instance, name, None)
            if not isinstance(val, str) or not val:
                violations.append(f"{name}: must be a non-empty string")

        for name, allowed in rules.enums:
            val = getattr(instance, name, None)
            if val not in allowed:
                violations.append(f"{name}: {val!r} not in {sorted(allowed)}")

        for name, minimum in rules.min_int:
            val = getattr(instance, name, None)
            if val is None:
                continue  # optional int (e.g., path_depth=None)
            if isinstance(val, bool) or not isinstance(val, int) or val < minimum:
                violations.append(f"{name}: must be integer >= {minimum}, got {val!r}")

        for name in rules.nonempty_seq:
            val = getattr(instance, name, None)
            if not isinstance(val, Sequence) or isinstance(val, (str, bytes)) or len(val) == 0:
                violations.append(f"{name}: must be a non-empty sequence")

        for name in rules.hex64_optional:
            val = getattr(instance, name, None)
            if val is not None and (not isinstance(val, str) or not _HEX64_RE.match(val)):
                violations.append(f"{name}: must be 64-char lowercase hex SHA-256, got {val!r}")

    if cls_name == "ReasoningPathTuple" and getattr(instance, "path_steps", None):
        _validate_path_steps(instance.path_steps, violations)

    if cls_name == "ReasoningStepTuple":
        conf = getattr(instance, "confidence", None)
        if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not (0.0 <= float(conf) <= 1.0):
            violations.append(f"confidence: must be number in [0.0, 1.0], got {conf!r}")
        for name in ("parent_ids", "children_ids", "base120_models", "previous_hashes"):
            values = getattr(instance, name, None)
            if not isinstance(values, (list, tuple)):
                violations.append(f"{name}: must be an array, got {type(values).__name__}")
                continue
            for idx, item in enumerate(values):
                if not isinstance(item, str) or not item:
                    violations.append(f"{name}[{idx}]: must be a non-empty string")
        prev_hashes = getattr(instance, "previous_hashes", ())
        if isinstance(prev_hashes, (list, tuple)):
            for idx, h in enumerate(prev_hashes):
                if not isinstance(h, str) or not _HEX64_RE.match(h):
                    violations.append(
                        f"previous_hashes[{idx}]: must be 64-char lowercase hex SHA-256, got {h!r}"
                    )

    if raise_on_error and violations:
        raise TupleValidationError(cls_name, violations)
    return violations
