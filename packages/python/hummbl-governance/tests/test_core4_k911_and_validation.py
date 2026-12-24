# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for P32/P33/P39/P40 primitives, K9/K11 guard_mutation hooks, and kernel _validation."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from hummbl_governance.kernel._validation import (
    require_exact_int,
    require_finite_float,
    require_non_empty_str,
    require_safe_id,
)
from hummbl_governance.kernel.dispute_resolution import DisputeResolution, DisputeStatus
from hummbl_governance.kernel.draft_sweeper import DraftSweeper
from hummbl_governance.kernel.governance_fitness import GovernanceFitness
from hummbl_governance.kernel.invariants import KernelInvariant, KernelPanic
from hummbl_governance.kernel.kernel import Kernel
from hummbl_governance.kernel.succession import Succession, SuccessionState


def test_validation_rejects_traversal_bools_and_non_finite() -> None:
    assert require_safe_id("agy-01") == "agy-01"
    for bad in ("", "   ", "../evil", "a/b", "a\\b", "..", "-bad"):
        with pytest.raises(ValueError):
            require_safe_id(bad)
    with pytest.raises(TypeError):
        require_exact_int(True, "n")
    with pytest.raises(ValueError):
        require_exact_int(0, "n", minimum=1)
    with pytest.raises(ValueError):
        require_finite_float(float("nan"), "score")
    with pytest.raises(ValueError):
        require_finite_float(float("inf"), "score")
    with pytest.raises(TypeError):
        require_finite_float(False, "score")
    assert require_non_empty_str("ok", "s") == "ok"


def test_p32_dispute_resolution_enforces_independent_arbiter_and_evidence() -> None:
    dr = DisputeResolution()
    with pytest.raises(ValueError):
        dr.open_dispute("agy", "agy", "self-dispute")
    case = dr.open_dispute("agy", "codex", "conflicting merge order")
    assert case.status == DisputeStatus.OPEN
    with pytest.raises(ValueError, match="evidence"):
        dr.resolve(case.dispute_id, "claude-code", "upheld", "no evidence yet")
    dr.submit_evidence(case.dispute_id, "agy", "commit log", "sha:abc123")
    with pytest.raises(PermissionError, match="Independent arbiter"):
        dr.resolve(case.dispute_id, "agy", "upheld", "self-adjudication")
    resolved = dr.resolve(case.dispute_id, "claude-code", "codex-first", "earlier timestamp")
    assert resolved.status == DisputeStatus.RESOLVED
    assert resolved.resolution_hash and len(resolved.resolution_hash) == 64


def test_p33_succession_enforces_scope_attenuation_and_d5_approval() -> None:
    succ = Succession()
    with pytest.raises(PermissionError, match="Scope escalation"):
        succ.propose_transfer("lead", "agy", "codex", ["read", "review"], ["read", "admin"])
    rec = succ.propose_transfer("lead", "agy", "codex", ["read", "review"], ["review"])
    assert rec.state == SuccessionState.PROPOSED
    with pytest.raises(PermissionError, match="D5"):
        succ.execute_transfer(rec.transfer_id)
    succ.approve_transfer(rec.transfer_id, "bus:DECISION:op-2026-12-09")
    done = succ.execute_transfer(rec.transfer_id)
    assert done.state == SuccessionState.TRANSFERRED
    assert done.handover_hash and len(done.handover_hash) == 64


def test_p39_governance_fitness_trend_and_bounds() -> None:
    gf = GovernanceFitness(healthy_threshold=0.75)
    s1 = gf.record("bus-gate", "w1", compliance_rate=0.6, false_positive_rate=0.2, recurrence_rate=0.3, resolution_score=0.5)
    s2 = gf.record("bus-gate", "w2", compliance_rate=0.95, false_positive_rate=0.05, recurrence_rate=0.05, resolution_score=0.9)
    assert s2 > s1
    rep = gf.evaluate("bus-gate")
    assert rep.trend == "IMPROVING"
    assert rep.healthy is True
    with pytest.raises(ValueError):
        gf.record("bus-gate", "w3", compliance_rate=float("nan"), false_positive_rate=0.0, recurrence_rate=0.0, resolution_score=1.0)


def test_p40_draft_sweeper_flags_overdue_without_auto_promotion() -> None:
    sw = DraftSweeper(max_age_days=14)
    sw.register_draft("adr-old", "agy", "2026-11-01T00:00:00Z")
    sw.register_draft("adr-new", "agy", "2026-12-05T00:00:00Z")
    sw.register_draft("adr-adopted", "agy", "2026-01-01T00:00:00Z", status="canonical")
    res = sw.sweep(now=datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc))
    assert res["overdue_count"] == 1
    assert res["overdue"][0]["draft_id"] == "adr-old"
    assert res["overdue"][0]["action"] == "MANDATORY_REVIEW"
    assert res["active_draft_ids"] == ["adr-new"]


def test_kernel_guard_mutation_enforces_k9_and_check_receipt_integrity_blocks_traversal(tmp_path: Path) -> None:
    kernel = Kernel.boot(state_dir=tmp_path)
    # K9 enforcement blocks HIGH mutation when enforce_k9=True and no rollback declaration supplied
    with pytest.raises(KernelPanic) as exc_info:
        kernel.guard_mutation(
            mutation_type="archive_repo",
            agent_id="agy",
            role_id="primary_agent",
            target="demo-repo",
            action=lambda: "should-not-run",
            enforce_k9=True,
        )
    assert exc_info.value.invariant == KernelInvariant.REVERSIBILITY

    # Path traversal in agent_id blocked in check_receipt_integrity
    with pytest.raises(ValueError, match="unsafe characters"):
        kernel.check_receipt_integrity("../etc/passwd")

    # LOW mutation with enforce_k11=True executes and runs K11 integrity verification cleanly
    out = kernel.guard_mutation(
        mutation_type="bus_post",
        agent_id="agy",
        role_id="primary_agent",
        target="bus",
        action=lambda: "posted",
        enforce_k11=True,
    )
    assert out == "posted"
