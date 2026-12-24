# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Differential Conformance Oracle: Lean 4 governance specs <-> Python runtime.

Checks runtime behavior of `hummbl-governance` against two explicitly scoped
Lean 4 specification surfaces:

  1. Canonical executable trace reference (`hummbl-io/hummbl-formalization`,
     Lean 4.34.1, 4-kernel-verified, `admit.py`-frozen):
       - `KillSwitchExhibit` (mode-action matrix + 6 multi-step command traces)
       - `CostGovernorExhibit` (7 discrete spend/exhaustion/overflow traces;
         within-budget agreement verified live, pre-spend admission ceiling gap
         recorded as a strict `@pytest.mark.xfail`)
     Reference fixture vendored verbatim from `hummbl-io/hummbl-formalization#118`
     (`tests/conformance/fixtures/kill_switch_cost_governor_traces.json`,
     commit `9ebde5db8738f7387608a03828f288b551ce569d`).

  2. In-repo coupled safety properties (`packages/lean/hummbl-formalization/`
     `HummblFormalization/GovernanceStateMachines.lean`, Lean 4.36.0):
       - Monotonic scope attenuation & expired-root rejection (Theorems 1.1-1.4)
       - Fail-closed absorption of `KillSwitch.EMERGENCY` + `SafetyLatch` (Theorems 2.1-2.3)
       - `CircuitBreaker` OPEN/HALF_OPEN single-probe mutex (Theorem 3.4)
       - Lean proof hygiene (pinned `lean-toolchain`, zero `sorry`/`axiom`, live `lean` check)

Epistemic scope:
  - Passing these tests establishes **agreement on tested cases**, not proof of
    runtime equivalence.
  - All spec-to-runtime gaps covered below (3-tier vs 2-tier `KillSwitch`,
    `CostGovernor` pre-spend admission / decimal float vs `Nat` / daily UTC
    reset, and `CircuitBreaker` single-probe mutex) were identified by **manual
    comparison**.

Refs: FW-FV-OSS-LEAN-CI-01, FW-FV-CONFORM-01, hummbl-io/oss#684,
      hummbl-io/hummbl-formalization#118
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from hummbl_governance.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerOpen,
    CircuitBreakerState,
)
from hummbl_governance.cost_governor import CostGovernor
from hummbl_governance.delegation import DelegationTokenManager, TokenBinding
from hummbl_governance.delegation_context import DelegationContextManager
from hummbl_governance.kill_switch import (
    KillSwitch,
    KillSwitchAuthorizationError,
    KillSwitchMode,
)
from .kill_switch_helpers import CREDENTIAL, operator_switch

_TRACE_FIXTURE_PATH = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "lean_conformance"
    / "kill_switch_cost_governor_traces.json"
)


def _load_trace_fixture() -> dict[str, Any]:
    return json.loads(_TRACE_FIXTURE_PATH.read_text(encoding="utf-8"))


_TRACE_FIXTURE = _load_trace_fixture()

_LEAN_TO_PY_KS_MODE: dict[str, KillSwitchMode] = {
    "normal": KillSwitchMode.DISENGAGED,
    "haltNoncritical": KillSwitchMode.HALT_NONCRITICAL,
    "haltAll": KillSwitchMode.HALT_ALL,
    "emergency": KillSwitchMode.EMERGENCY,
}

_KS_TRACES = _TRACE_FIXTURE["kill_switch"]["traces"]
_CG_TRACES = _TRACE_FIXTURE["cost_governor"]["traces"]
_CG_WITHIN_BUDGET_TRACES = [
    t for t in _CG_TRACES if all(s["decision"] == "accepted" for s in t["steps"])
]
_CG_PRESPEND_REJECT_TRACES = [
    t for t in _CG_TRACES if any(s["decision"] == "rejected" for s in t["steps"])
]


def _find_lean_pkg(start: Path) -> "Path | None":
    """Locate packages/lean/hummbl-formalization by walking up from this file.

    Returns None in a package-only context (e.g. the docker-test job that copies
    just hummbl-governance to /app), where the monorepo layout is absent and a
    fixed ``parents[N]`` index would raise ``IndexError`` at collection time.
    """
    anchor = Path("packages") / "lean" / "hummbl-formalization"
    for parent in start.parents:
        candidate = parent / anchor
        if candidate.is_dir():
            return candidate
    return None


_LEAN_PKG = _find_lean_pkg(Path(__file__).resolve())


def _strip_lean_comments(src: str) -> str:
    # Remove block comments /- ... -/ and line comments -- ...
    no_block = re.sub(r"/-.*?-/", "", src, flags=re.DOTALL)
    return re.sub(r"--[^\n]*", "", no_block)


# ---------------------------------------------------------------------------
# Part 1: Retained GovernanceStateMachines.lean oracle tests (oss#684)
# ---------------------------------------------------------------------------


def test_lean_theorem1_delegation_monotonic_attenuation_matches_python() -> None:
    """Lean Theorem 1.2/1.3: child DelegationContext can never widen ops or exceed max_depth."""
    tok_mgr = DelegationTokenManager(secret=b"conformance-secret")
    token = tok_mgr.create_token(
        issuer="orchestrator",
        subject="worker-1",
        ops_allowed=["read", "write"],
        binding=TokenBinding("task-1", "contract-1"),
    )
    ctx_mgr = DelegationContextManager()
    root = ctx_mgr.create_context_from_token(
        token,
        tok_mgr,
        expected_issuer="orchestrator",
        expected_subject="worker-1",
        expected_task_id="task-1",
        expected_contract_id="contract-1",
        max_depth=2,
    )
    child = ctx_mgr.delegate(root.token_id, operations=("read",))
    assert set(child.operations).issubset(set(root.operations))
    assert child.depth == root.depth + 1
    assert child.depth <= root.max_depth

    # Attempting scope escalation or exceeding max_depth must fail closed
    with pytest.raises((ValueError, PermissionError)):
        ctx_mgr.delegate(root.token_id, operations=("read", "admin"))

    grandchild = ctx_mgr.delegate(child.token_id, operations=("read",))
    with pytest.raises((ValueError, PermissionError)):
        ctx_mgr.delegate(grandchild.token_id, operations=("read",))


def test_lean_theorem1_4_expired_token_forbids_authorization() -> None:
    """Lean Theorem 1.4: expired token cannot authorize any action."""
    mgr = DelegationTokenManager(secret=b"conformance-secret")
    token = mgr.create_token(
        issuer="orch",
        subject="worker",
        ops_allowed=["read"],
        binding=TokenBinding("t1", "c1"),
        expiry_minutes=1,
    )
    from dataclasses import replace

    expired = replace(token, expiry="2020-01-01T00:00:00Z")
    # Re-sign expired timestamp to test pure expiry check (not signature failure)
    from hummbl_governance.delegation import _compute_signature

    signed_expired = replace(
        expired, signature=_compute_signature(expired.to_dict(), b"conformance-secret")
    )
    assert mgr.check_least_privilege(signed_expired, "read")[0] is False


def test_lean_theorem2_kill_switch_emergency_blocks_all_tasks() -> None:
    """Lean Theorem 2.2/2.3: KillSwitch.EMERGENCY blocks both critical and non-critical tasks."""
    ks = KillSwitch()
    ks.engage(KillSwitchMode.EMERGENCY, reason="conformance-test", triggered_by="oracle")
    assert ks.mode == KillSwitchMode.EMERGENCY
    assert ks.check_task_allowed("critical_task").get("allowed") is False
    assert ks.check_task_allowed("noncritical_task").get("allowed") is False


def test_lean_theorem3_circuit_breaker_open_half_open_mutex() -> None:
    """Lean Theorem 3.4: CircuitBreaker trips to OPEN after failure threshold and never occupies both states."""
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout=60.0)
    assert cb.state == CircuitBreakerState.CLOSED
    for _ in range(2):
        with pytest.raises(RuntimeError):
            cb.call(lambda: (_ for _ in ()).throw(RuntimeError("fault")))
    assert cb.state == CircuitBreakerState.OPEN
    assert cb.state != CircuitBreakerState.HALF_OPEN


def test_lean_package_hygiene_and_live_compile() -> None:
    """Verify lean-toolchain is pinned, zero sorry/axiom escapes, and compile with lean if installed."""
    if _LEAN_PKG is None:
        pytest.skip("packages/lean/hummbl-formalization not present in this checkout")
    toolchain = _LEAN_PKG / "lean-toolchain"
    assert toolchain.is_file(), "packages/lean/hummbl-formalization/lean-toolchain must exist"
    assert toolchain.read_text(encoding="utf-8").strip().startswith("leanprover/lean4:")

    lean_files = [
        _LEAN_PKG / "HummblFormalization" / "GovernanceStateMachines.lean",
        _LEAN_PKG / "HummblFormalization" / "Basic.lean",
    ]
    for lf in lean_files:
        code_only = _strip_lean_comments(lf.read_text(encoding="utf-8"))
        assert not re.search(r"\bsorry\b", code_only), f"sorry found in {lf}"
        assert not re.search(r"(?m)^\s*axiom\s+", code_only), f"custom axiom found in {lf}"

    lean_bin = shutil.which("lean")
    if lean_bin:
        for lf in lean_files:
            proc = subprocess.run([lean_bin, str(lf)], capture_output=True, text=True, timeout=120)
            assert proc.returncode == 0, f"lean failed on {lf}:\n{proc.stdout}\n{proc.stderr}"


# ---------------------------------------------------------------------------
# Part 2: Canonical hummbl-formalization (v4.34.1) differential traces
#         Scope: KillSwitchExhibit + CostGovernorExhibit + documented deltas
# ---------------------------------------------------------------------------


_EXPECTED_MODULE_SHA256: dict[str, str] = {
    "HummblFormalization/KillSwitchExhibit.lean": (
        "441598c00d78c392d187162d6907bfbf70438606af312cc2f37e5f55da058678"
    ),
    "HummblFormalization/CostGovernorExhibit.lean": (
        "1a457c4cfb303398a3fba73156cdf00bbc1f418e8fece5480bb0a021eb22baa3"
    ),
}


class _PrespendAdmissionGapError(AssertionError):
    """Raised exclusively when real CostGovernor exceeds Lean's pre-spend ceiling."""


def test_lean_formalization_fixture_provenance_and_delta_catalog() -> None:
    """Verify vendored hummbl-formalization fixture provenance and documented manual-comparison deltas."""
    assert _TRACE_FIXTURE["schema"] == "hummbl.lean-conformance-traces.v0.1"
    assert _TRACE_FIXTURE["reference_repo"] == "hummbl-io/hummbl-formalization"
    assert _TRACE_FIXTURE["lean_toolchain"] == "leanprover/lean4:v4.34.1"
    assert _TRACE_FIXTURE["module_sha256"] == _EXPECTED_MODULE_SHA256
    scope = _TRACE_FIXTURE["epistemic_scope"].lower()
    assert "agreement on tested cases" in scope
    assert "manual comparison" in scope

    assert len(_KS_TRACES) >= 6
    assert len(_CG_WITHIN_BUDGET_TRACES) >= 2
    assert len(_CG_PRESPEND_REJECT_TRACES) >= 5

    delta_ids = {entry["id"] for entry in _TRACE_FIXTURE["manual_comparison_deltas"]}
    for expected_id in (
        "kill_switch_tier_granularity",
        "cost_governor_prespend_admission",
        "cost_governor_decimal_vs_nat",
        "cost_governor_daily_utc_reset",
        "circuit_breaker_single_probe_mutex",
        "lamport_clock_max_delta_guard",
        "capability_fence_empty_default",
    ):
        assert expected_id in delta_ids


def test_lean_kill_switch_mode_action_matrix_and_tier_delta() -> None:
    """Compare real KillSwitch against KillSwitchExhibit's 4x3 mode-action matrix.

    On the 2-tier aligned projection (safetyCritical -> critical task,
    mutating -> non-critical task), Python agrees across all four modes.
    On (HALT_NONCRITICAL, readOnly), documents the manual-comparison 3-tier vs
    2-tier delta: KillSwitchExhibit allows readOnly while Python queues all
    non-critical tasks (matching oss GovernanceStateMachines.taskAllowed).
    """
    matrix = _TRACE_FIXTURE["kill_switch"]["mode_action_matrix"]
    for lean_mode, expected in matrix.items():
        py_mode = _LEAN_TO_PY_KS_MODE[lean_mode]
        ks = operator_switch()
        if py_mode != KillSwitchMode.DISENGAGED:
            ks.engage(py_mode, reason=f"matrix-{lean_mode}", triggered_by="oracle")
        assert ks.mode == py_mode

        assert ks.check_task_allowed("safety_monitoring")["allowed"] is expected["safetyCritical"]
        assert ks.check_task_allowed("mutating_noncritical_task")["allowed"] is expected["mutating"]

        readonly_result = ks.check_task_allowed("readonly_noncritical_task")
        if py_mode == KillSwitchMode.HALT_NONCRITICAL:
            # Manual-comparison delta: Lean KillSwitchExhibit allows readOnly in
            # haltNoncritical; Python KillSwitch has two tiers (critical vs non-critical).
            assert expected["readOnly"] is True
            assert readonly_result["allowed"] is False
            assert readonly_result["action"] == "queue"
        else:
            assert readonly_result["allowed"] is expected["readOnly"]


@pytest.mark.parametrize("trace", _KS_TRACES, ids=lambda t: t["id"])
def test_lean_kill_switch_traces_agree_with_real_runtime(trace: dict[str, Any]) -> None:
    """Replay Lean KillSwitchExhibit command traces against real hummbl_governance.KillSwitch."""
    ks = operator_switch()
    initial_mode = _LEAN_TO_PY_KS_MODE[trace["initial_mode"]]
    if initial_mode != KillSwitchMode.DISENGAGED:
        ks.engage(initial_mode, reason="trace-init", triggered_by="oracle")
    assert ks.mode == initial_mode

    for idx, step in enumerate(trace["steps"]):
        cmd = step["command"]
        if cmd["kind"] == "engage":
            target = _LEAN_TO_PY_KS_MODE[cmd["target"]]
            if target == KillSwitchMode.DISENGAGED:
                with pytest.raises(ValueError):
                    ks.engage(target, reason=f"step-{idx}", triggered_by="oracle")
            elif target.value < ks.mode.value and target != KillSwitchMode.EMERGENCY:
                # Python raises KillSwitchAuthorizationError rather than silently no-oping,
                # preserving the same sticky monotone mode as Lean's modeMax.
                with pytest.raises(KillSwitchAuthorizationError):
                    ks.engage(target, reason=f"step-{idx}", triggered_by="oracle")
            else:
                ks.engage(target, reason=f"step-{idx}", triggered_by="oracle")
        elif cmd["kind"] == "disengage":
            auth = bool(cmd["authorized"])
            dual_ack = bool(cmd["dualAck"])
            current_event_id = ks.get_status()["event_id"]
            if auth and dual_ack:
                assert cmd["target"] == "normal", (
                    "Python KillSwitch.disengage() always releases to DISENGAGED"
                )
                ks.disengage(
                    "oracle",
                    f"dual-auth-step-{idx}",
                    credential=CREDENTIAL,
                    confirm=True,
                    expected_event_id=current_event_id,
                )
            else:
                supplied_cred = CREDENTIAL if auth else "invalid-operator-credential"
                with pytest.raises(KillSwitchAuthorizationError):
                    ks.disengage(
                        "oracle",
                        f"denied-step-{idx}",
                        credential=supplied_cred,
                        confirm=dual_ack,
                        expected_event_id=current_event_id,
                    )
        else:
            pytest.fail(f"Unexpected command kind: {cmd['kind']!r}")

        expected_mode = _LEAN_TO_PY_KS_MODE[step["mode_after"]]
        assert ks.mode == expected_mode
        assert ks.check_task_allowed("safety_monitoring")["allowed"] is (
            step["action_allowed"]["safetyCritical"]
        )
        assert ks.check_task_allowed("mutating_noncritical_task")["allowed"] is (
            step["action_allowed"]["mutating"]
        )

    assert ks.mode == _LEAN_TO_PY_KS_MODE[trace["final_mode"]]


@pytest.mark.parametrize("trace", _CG_WITHIN_BUDGET_TRACES, ids=lambda t: t["id"])
def test_lean_cost_governor_within_budget_traces_agree_with_real_runtime(
    trace: dict[str, Any],
) -> None:
    """Replay within-budget CostGovernorExhibit traces against real CostGovernor."""
    budget = float(trace["budget"])
    # Pin a single UTC calendar day at noon to avoid midnight rollover flakes.
    fixed_ts = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    fixed_day = fixed_ts.date()
    gov = CostGovernor(":memory:", soft_cap=budget, hard_cap=budget)
    assert gov.get_daily_spend(fixed_day) == 0.0

    for step in trace["steps"]:
        assert step["decision"] == "accepted"
        gov.record_usage(
            provider="conformance",
            model="lean-oracle",
            tokens_in=0,
            tokens_out=0,
            cost=float(step["cost"]),
            timestamp=fixed_ts,
        )
        expected_state = step["state_after"]
        actual_spend = gov.get_daily_spend(fixed_day)
        assert actual_spend == float(expected_state["spent"])
        assert max(0.0, budget - actual_spend) == float(expected_state["remaining"])

        if datetime.now(timezone.utc).date() == fixed_day:
            status = gov.check_budget_status()
            if expected_state["spent"] >= trace["budget"]:
                assert status.decision == "DENY"
            elif trace["budget"] > 0 and (expected_state["spent"] / trace["budget"]) < 0.8:
                assert status.decision == "ALLOW"

    assert gov.get_daily_spend(fixed_day) == float(trace["final_state"]["spent"])
    assert gov.get_daily_spend(fixed_day) == float(trace["accepted_cost"])


@pytest.mark.xfail(
    strict=True,
    raises=_PrespendAdmissionGapError,
    reason=(
        "Manual-comparison delta (cost_governor_prespend_admission): real "
        "CostGovernor.record_usage() records spend post-hoc without pre-spend "
        "cap rejection, so over-cap requests exceed hard_cap instead of being "
        "rejected before committing. Deferred to separate try_admit_spend "
        "design PR (whole-number units, DB-level locking, reserve-then-settle, "
        "and callers)."
    ),
)
@pytest.mark.parametrize("trace", _CG_PRESPEND_REJECT_TRACES, ids=lambda t: t["id"])
def test_lean_cost_governor_prespend_admission_gap_strict_xfail(
    trace: dict[str, Any],
) -> None:
    """Run real CostGovernor on Lean over-cap traces; strict xfail tracks the pre-spend gap."""
    budget = float(trace["budget"])
    fixed_ts = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    fixed_day = fixed_ts.date()
    gov = CostGovernor(":memory:", soft_cap=budget, hard_cap=budget)

    for step in trace["steps"]:
        gov.record_usage(
            provider="conformance",
            model="lean-oracle",
            tokens_in=0,
            tokens_out=0,
            cost=float(step["cost"]),
            timestamp=fixed_ts,
        )

    actual_spend = gov.get_daily_spend(fixed_day)
    expected_spent = float(trace["final_state"]["spent"])
    # Lean CostGovernorExhibit.withinBudget_trace_preserved & spent_reconciles_acceptedCost:
    if actual_spend > budget or actual_spend != expected_spent:
        raise _PrespendAdmissionGapError(
            f"trace {trace['id']}: post-hoc spend {actual_spend} exceeded "
            f"budget {budget} (Lean reference spent={expected_spent})"
        )


# ---------------------------------------------------------------------------
# Part 3: Documented manual-comparison runtime deltas
#         (decimal float vs Nat, daily UTC reset, CircuitBreaker single-probe)
# ---------------------------------------------------------------------------


def test_cost_governor_documented_decimal_vs_nat_delta() -> None:
    """Document float vs Nat delta found by manual comparison on real CostGovernor."""
    fixed_ts = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    fixed_day = fixed_ts.date()
    gov = CostGovernor(":memory:", soft_cap=10.0, hard_cap=10.0)
    gov.record_usage("conformance", "lean-oracle", 0, 0, 0.1, timestamp=fixed_ts)
    gov.record_usage("conformance", "lean-oracle", 0, 0, 0.2, timestamp=fixed_ts)
    actual = gov.get_daily_spend(fixed_day)
    assert math.isclose(actual, 0.3, rel_tol=1e-12, abs_tol=1e-12)
    # SQLite REAL / Python float arithmetic exhibits IEEE-754 drift absent from Lean Nat.
    assert actual != 0.3


def test_cost_governor_documented_daily_utc_reset_delta() -> None:
    """Document UTC daily-reset delta found by manual comparison on real CostGovernor."""
    gov = CostGovernor(":memory:", soft_cap=100.0, hard_cap=100.0)
    day_one = datetime(2026, 12, 23, 23, 59, 0, tzinfo=timezone.utc)
    day_two = datetime(2026, 12, 24, 0, 1, 0, tzinfo=timezone.utc)

    gov.record_usage("conformance", "lean-oracle", 0, 0, 100.0, timestamp=day_one)
    gov.record_usage("conformance", "lean-oracle", 0, 0, 10.0, timestamp=day_two)

    # Unlike Lean CostGovernorExhibit's single cumulative accumulator, Python
    # aggregates spend per UTC calendar day via get_daily_spend(target_date).
    assert gov.get_daily_spend(date(2026, 12, 23)) == 100.0
    assert gov.get_daily_spend(date(2026, 12, 24)) == 10.0


def test_circuit_breaker_documented_single_probe_mutex_delta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify HALF_OPEN single-probe mutex on real CircuitBreaker.

    Agrees with oss GovernanceStateMachines.cbAdmits (probeInFlight = true) and
    documents the manual-comparison delta vs hummbl-formalization's
    CircuitBreakerExhibit.lean, which does not model an in-flight probe mutex.
    """
    fake_now = [100.0]
    monkeypatch.setattr(
        "hummbl_governance.circuit_breaker.time.monotonic", lambda: fake_now[0]
    )

    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=10.0)
    with pytest.raises(RuntimeError):
        cb.call(lambda: (_ for _ in ()).throw(RuntimeError("trip")))
    assert cb.state == CircuitBreakerState.OPEN

    fake_now[0] = 111.0
    assert cb.state == CircuitBreakerState.HALF_OPEN

    probe_started = threading.Event()
    release_probe = threading.Event()
    probe_result: list[str] = []

    def slow_probe() -> str:
        probe_started.set()
        assert release_probe.wait(timeout=5.0)
        return "recovered"

    worker = threading.Thread(target=lambda: probe_result.append(cb.call(slow_probe)))
    worker.start()
    try:
        assert probe_started.wait(timeout=5.0)
        with pytest.raises(CircuitBreakerOpen, match="half-open probe already in progress"):
            cb.call(lambda: "concurrent-rejected")
    finally:
        release_probe.set()
        worker.join(timeout=5.0)

    assert probe_result == ["recovered"]
    assert cb.state == CircuitBreakerState.CLOSED
