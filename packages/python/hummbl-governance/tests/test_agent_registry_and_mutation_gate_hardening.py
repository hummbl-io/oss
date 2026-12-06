"""Regression tests for kernel.agent_registry and kernel.mutation_gate hardening."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from hummbl_governance.kernel.agent_registry import (
    AgentEntry,
    validate_promotion_gate,
    validate_supersession,
    validate_transition,
)
from hummbl_governance.kernel.mutation_gate import MutationGate, MutationLevel


def test_agent_registry_transition_rejects_unknown_statuses_even_for_terminal() -> None:
    with pytest.raises(ValueError, match="unknown current status"):
        validate_transition("bogus", "retired")
    with pytest.raises(ValueError, match="unknown current status"):
        validate_transition(["active"], "retired")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown proposed status"):
        validate_transition("active", "unknown")

    validate_transition("active", "retired")
    validate_transition("candidate_pending", "active_bootstrap")


def test_agent_registry_promotion_gate_requires_exact_true_and_non_blank_approver() -> None:
    for truthy_non_bool in ("false", 1, ["yes"]):
        with pytest.raises(ValueError, match="operator_approval must be True"):
            validate_promotion_gate(
                "candidate_pending", "active_bootstrap", truthy_non_bool, "op-1"  # type: ignore[arg-type]
            )

    with pytest.raises(ValueError, match="approver_id"):
        validate_promotion_gate("candidate_pending", "active_bootstrap", True, "   ")

    # Unhashable proposed must not raise TypeError
    validate_promotion_gate("candidate_pending", ["active"], False, "")  # type: ignore[arg-type]
    validate_promotion_gate("candidate_pending", "active_bootstrap", True, "op-1")


def test_agent_registry_supersession_rejects_whitespace_successor() -> None:
    entry = AgentEntry(
        schema_version="1.0.0",
        agent_id="old-agent",
        timestamp="2026-12-04T10:00:00Z",
        display_name="Old Agent",
        status="superseded",
        sender_class="non_sender",
        trust_class="medium",
        role="Legacy",
        superseded_by="   ",
    )
    with pytest.raises(ValueError, match="superseded_by is empty"):
        validate_supersession(entry)


def test_mutation_gate_classify_unhashable_and_list_decisions_corrupt_lines(tmp_path: Path) -> None:
    fake_kernel = SimpleNamespace(authority=None, state_dir=tmp_path)
    gate = MutationGate(fake_kernel)

    # Non-string / unhashable mutation_type fails closed to HIGH instead of raising TypeError
    assert gate.classify(["bus_post"]) == MutationLevel.HIGH  # type: ignore[arg-type]
    assert gate.classify(None) == MutationLevel.HIGH  # type: ignore[arg-type]
    assert gate.classify("bus_post") == MutationLevel.LOW

    # Corrupt JSONL line and non-dict line in gate_log are skipped gracefully
    gate.gate_log.write_text(
        '{"agent_id": "agy", "permitted": true}\n'
        '{corrupt json\n'
        '["not-a-dict"]\n'
        '{"agent_id": "codex", "permitted": false}\n',
        encoding="utf-8",
    )
    assert len(gate.list_decisions()) == 2
    assert len(gate.list_decisions(agent_id="agy", permitted=True)) == 1
