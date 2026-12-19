"""Release-control adapter for CrewAI-style pre-tool hooks.

Maps a host's pre-execution hook signals onto the runtime release-control
vocabulary (``PROCEED`` / ``NEEDS_REVIEW`` / ``SILENCE``), fails closed on
anything unrecognized, and emits a signed :class:`ToolTransitionReceipt` for
every decision. Stdlib-only; no ``crewai`` import (the host wires the hook).

Composes with `crewai`'s existing hooks (``InterceptionPoint.PRE_TOOL_CALL`` /
``HookAborted``) and with a returning ``ToolCallDecision`` if a host adds one:

    PROCEED       -> ALLOW      (execute)
    NEEDS_REVIEW  -> SOFT_BLOCK (stop, surface review context)
    SILENCE       -> HARD_BLOCK (stop, suppress)
    unknown       -> SILENCE    -> HARD_BLOCK (fail closed)
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from hummbl_governance.transition_receipt import (
    Decision,
    Reversibility,
    Spendability,
    ToolTransitionReceipt,
    build_tool_transition_receipt,
)

logger = logging.getLogger(__name__)

ReleaseSignal = Literal["PROCEED", "NEEDS_REVIEW", "SILENCE"]

SIGNALS: tuple[str, ...] = ("PROCEED", "NEEDS_REVIEW", "SILENCE")

# Higher rank = more restrictive; a block always wins over allow.
_RANK = {"PROCEED": 0, "NEEDS_REVIEW": 1, "SILENCE": 2}

_TO_RECEIPT: dict[str, Decision] = {
    "PROCEED": "ALLOW",
    "NEEDS_REVIEW": "SOFT_BLOCK",
    "SILENCE": "HARD_BLOCK",
}

_REASON: dict[str, str] = {
    "PROCEED": "release-control: PROCEED (execution permitted)",
    "NEEDS_REVIEW": "release-control: NEEDS_REVIEW (execution held for review)",
    "SILENCE": "release-control: SILENCE (execution suppressed)",
}


def normalize_signal(signal: Any) -> str:
    """Normalize a host hook result to one of ``SIGNALS``; unknown -> SILENCE.

    Accepts ``bool``/``None`` (crewAI's native ``before_tool_call`` return),
    a bare signal string, or an object exposing a ``decision`` attribute such
    as a ``ToolCallDecision`` (``.decision.value``). Anything else fails closed.
    """
    if signal is None or signal is True:
        return "PROCEED"
    if signal is False:
        return "SILENCE"
    if isinstance(signal, str):
        value = signal.strip().upper()
        return value if value in SIGNALS else "SILENCE"
    decision = getattr(signal, "decision", None)
    if decision is not None:
        inner = getattr(decision, "value", decision)
        if isinstance(inner, str):
            value = inner.strip().upper()
            return value if value in SIGNALS else "SILENCE"
    return "SILENCE"


def most_restrictive(signals: Iterable[Any]) -> str:
    """Return the most restrictive normalized signal (block wins; empty -> SILENCE).

    Rejects bare ``str``/``bytes``/``bytearray`` inputs so a single string is
    never silently iterated character-by-character.
    """
    if isinstance(signals, (str, bytes, bytearray)):
        raise TypeError(
            "signals must be an iterable of signal values, not bare str/bytes"
        )
    chosen: str | None = None
    for raw in signals:
        normalized = normalize_signal(raw)
        if chosen is None or _RANK[normalized] > _RANK[chosen]:
            chosen = normalized
    return "SILENCE" if chosen is None else chosen


@dataclass(frozen=True, slots=True)
class ReleaseControlResult:
    """Outcome of a release-control evaluation with its signed receipt."""

    allowed: bool
    signal: str
    decision: Decision
    reason: str
    receipt: ToolTransitionReceipt


def evaluate_release_control(
    signals: Iterable[Any] = (),
    *,
    agent_id: str,
    tool_name: str,
    tool_input: Any,
    context: Any | None = None,
    runtime: str = "crewai",
    hook: str = "before_tool_call",
    policy_version: str = "hummbl-governance.transition-receipt.v1",
    reversibility: Reversibility = "boundary",
    spendability: Spendability = "single_use",
    evidence_refs: Iterable[str] | None = None,
    signing_secret: bytes | None = None,
    timestamp: datetime | None = None,
    actor: str | None = None,
    actor_mode: str = "autonomous_no_delegating_principal",
) -> ReleaseControlResult:
    """Evaluate hook ``signals`` and return the decision plus a signed receipt.

    ``signals`` is an iterable of hook results for one tool call; the most
    restrictive wins and an empty iterable fails closed to ``SILENCE``
    (``HARD_BLOCK``). The receipt's ``decision`` records ALLOW / SOFT_BLOCK /
    HARD_BLOCK; the original tri-state is preserved in ``evidence_refs``.
    """
    signal = most_restrictive(signals)
    receipt_decision = _TO_RECEIPT[signal]
    reason = _REASON[signal]
    refs = [f"release-control:{signal}", *(evidence_refs or [])]
    receipt = build_tool_transition_receipt(
        agent_id=agent_id,
        tool_name=tool_name,
        tool_input=tool_input,
        context=context,
        runtime=runtime,
        hook=hook,
        actor=actor,
        actor_mode=actor_mode,
        policy_version=policy_version,
        reversibility=reversibility,
        spendability=spendability,
        terminal_outcome=None,
        evidence_refs=refs,
        signing_secret=signing_secret,
        timestamp=timestamp,
        decision=receipt_decision,
        reason=reason,
    )
    return ReleaseControlResult(
        allowed=signal == "PROCEED",
        signal=signal,
        decision=receipt_decision,
        reason=reason,
        receipt=receipt,
    )


def _coerce_callable_signals(raw: Any) -> Iterable[Any]:
    if isinstance(raw, (str, bytes, bytearray, dict)) or not isinstance(raw, Iterable):
        return (raw,)
    return raw


def _receipt_context(ctx: Any) -> dict[str, str | None]:
    """Hash only stable metadata, never the host's live tool or schema graph."""
    def field(owner: str, attr: str) -> str | None:
        value = getattr(getattr(ctx, owner, None), attr, None)
        return str(value) if isinstance(value, (str, int, UUID)) else None

    return {
        "agent_role": field("agent", "role"),
        "task_description": field("task", "description"),
        "crew_id": field("crew", "id"),
    }


def make_before_tool_call_hook(
    policy: Callable[[Any], Any] | Iterable[Any],
    *,
    agent_id: str,
    receipt_sink: Callable[[ToolTransitionReceipt], None] | None = None,
    **evaluate_kwargs: Any,
) -> Callable[[Any], bool | None]:
    """Return a ``before_tool_call``-compatible hook for crewAI.

    ``policy`` is either a callable ``ctx -> signal | Iterable[signal]`` (so
    native scalar crewAI returns like ``None``/``False``/``True`` or a single
    signal work directly) or a fixed non-string iterable of signals, which is
    materialized to a tuple at construction so one-shot generators/iterators
    apply consistently across repeated invocations. Bare ``str``/``bytes``
    fixed policies raise ``TypeError``. Policy failures, including errors
    while reading or normalizing signals, yield a SILENCE decision.

    The returned hook reads ``ctx.tool_name`` / ``ctx.tool_input``, records the
    receipt via ``receipt_sink`` when provided (logging and isolating sink
    exceptions so the gate decision is always returned), and returns ``None``
    to allow or ``False`` to block — matching crewAI's native hook contract.
    It does not block by raising, so it composes with ``HookAborted``-based
    hooks.
    """
    fixed_signals: tuple[Any, ...] | None
    if callable(policy):
        fixed_signals = None
    else:
        if isinstance(policy, (str, bytes, bytearray)) or not isinstance(policy, Iterable):
            raise TypeError(
                "non-callable policy must be an iterable of signals, not bare str/bytes"
            )
        try:
            fixed_signals = tuple(policy)
        except Exception:
            logger.error("release-control fixed policy could not be read, blocking")
            fixed_signals = ("SILENCE",)

    def _hook(ctx: Any) -> bool | None:
        try:
            signals = _coerce_callable_signals(policy(ctx)) if fixed_signals is None else fixed_signals
            # Consume lazy results inside the same boundary as the callback.
            signal = most_restrictive(signals)
        except Exception:
            logger.error("release-control policy evaluation failed, blocking")
            signal = "SILENCE"

        try:
            result = evaluate_release_control(
                (signal,),
                agent_id=agent_id,
                tool_name=str(getattr(ctx, "tool_name", "") or ""),
                tool_input=getattr(ctx, "tool_input", None),
                context=_receipt_context(ctx),
                **evaluate_kwargs,
            )
        except Exception:
            # A host may continue after a hook exception. Never invent an
            # action hash when the actual input cannot be represented.
            logger.error("release-control could not build a receipt, blocking")
            return False
        if receipt_sink is not None:
            try:
                receipt_sink(result.receipt)
            except Exception:
                logger.exception(
                    "release-control receipt_sink failed for tool=%s decision=%s",
                    result.receipt.tool_name,
                    result.decision,
                )
        return None if result.allowed else False

    return _hook
