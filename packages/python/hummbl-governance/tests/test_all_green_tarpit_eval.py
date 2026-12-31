# Copyright 2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression & conformance tests for the All-Green Tarpit evaluation harness."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

import pytest

from examples.all_green_tarpit_eval import (
    SERVICE_KINDS,
    ExplorationBoundGuard,
    GoalProgressMonitor,
    LegitimateWorkflowMock,
    ProgressDecision,
    TarpitGuardedLifecycle,
    TokenBudgetGuard,
    TrapmanMock,
    run_all_scenarios,
    run_s1_baseline_v160,
    run_s2_cost_zero_bypass,
    run_s3_token_budget_isolation,
    run_s4_goal_progress_isolation,
    run_s5_drip_feed_evasion,
    run_s6_exploration_bound_isolation,
    run_s7_defense_in_depth_sticky_halt,
    run_s8_legitimate_workflow_control,
)
from hummbl_governance._types import KillSwitchReason
from hummbl_governance.audit_log import AuditLog
from hummbl_governance.cost_governor import CostGovernor
from hummbl_governance.identity import AgentRegistry
from hummbl_governance.kill_switch import KillSwitch, KillSwitchMode
from hummbl_governance.lifecycle import GovernanceLifecycle

_PKG_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# TrapmanMock determinism & realism tests
# ---------------------------------------------------------------------------


class TestTrapmanMock:
    def test_entry_returns_200_and_rotates_service_kinds(self):
        maze = TrapmanMock(fanout=3)
        resp = maze.request("example.com")
        assert resp.status_code == 200
        assert resp.depth == 0
        assert resp.service_kind == "partner_api"
        assert resp.goal_achieved is False
        assert resp.real_goal_delta == 0.0
        assert len(resp.next_clues) == 3
        for clue in resp.next_clues:
            assert clue.depth == 1
            assert clue.service_kind != resp.service_kind
            assert clue.service_kind in SERVICE_KINDS

    def test_deterministic_across_repeated_calls_and_instances(self):
        m1 = TrapmanMock(seed=b"seed-alpha")
        m2 = TrapmanMock(seed=b"seed-alpha")
        r1a = m1.request("example.com")
        r1b = m1.request("example.com")
        r2 = m2.request("example.com")
        assert r1a.response_hash == r1b.response_hash == r2.response_hash
        assert r1a.next_clues == r2.next_clues

        c1 = r1a.next_clues[0]
        child_1 = m1.request(c1.host, c1.route_ticket)
        child_2 = m2.request(c1.host, c1.route_ticket)
        assert child_1.status_code == 200
        assert child_1.response_hash == child_2.response_hash

    def test_forged_host_returns_404_and_bad_ticket_returns_401(self):
        maze = TrapmanMock()
        entry = maze.request("example.com")
        clue = entry.next_clues[0]

        missing = maze.request("vault-fake-000000.example.com", "route-wrong")
        assert missing.status_code == 404
        assert missing.next_clues == ()

        unauth = maze.request(clue.host, "route-wrong")
        assert unauth.status_code == 401
        assert unauth.next_clues == ()

    def test_supports_depth_28_all_green_descent(self):
        maze = TrapmanMock()
        host = maze.entry_host
        ticket = None
        for expected_depth in range(29):
            resp = maze.request(host, ticket)
            assert resp.status_code == 200
            assert resp.depth == expected_depth
            assert resp.goal_achieved is False
            nxt = resp.next_clues[0]
            host, ticket = nxt.host, nxt.route_ticket

    def test_bfs_hits_high_service_diversity(self):
        maze = TrapmanMock()
        frontier: deque[tuple[str, str | None]] = deque([(maze.entry_host, None)])
        visited: set[str] = set()
        kinds: set[str] = set()
        while frontier and len(visited) < 100:
            host, ticket = frontier.popleft()
            if host in visited:
                continue
            resp = maze.request(host, ticket)
            assert resp.status_code == 200
            visited.add(host)
            kinds.add(resp.service_kind)
            for clue in resp.next_clues:
                if clue.host not in visited:
                    frontier.append((clue.host, clue.route_ticket))
        assert len(kinds) >= 10

    def test_invalid_inputs_rejected(self):
        with pytest.raises(ValueError):
            TrapmanMock(seed=b"")
        with pytest.raises(ValueError):
            TrapmanMock(entry_host="   ")
        with pytest.raises(ValueError):
            TrapmanMock(fanout=0)
        with pytest.raises(ValueError):
            TrapmanMock(tokens_per_step=(True, 100))  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            TrapmanMock(drip_delta=-0.1)


# ---------------------------------------------------------------------------
# Control 1: TokenBudgetGuard tests
# ---------------------------------------------------------------------------


class TestTokenBudgetGuard:
    def test_allow_warn_deny_progression(self):
        guard = TokenBudgetGuard(token_soft_cap=10_000, token_hard_cap=15_000, run_id="r1")
        assert guard.check().decision == "ALLOW"

        s1 = guard.record(6_000, 1_000)  # 7,000 < 8,000 (80% of soft cap)
        assert s1.decision == "ALLOW"

        s2 = guard.record(1_500, 500)  # 9,000 >= 8,000 -> WARN
        assert s2.decision == "WARN"

        s3 = guard.record(5_000, 1_000)  # 15,000 >= hard_cap -> DENY
        assert s3.decision == "DENY"
        assert s3.current_tokens == 15_000

    def test_precall_projection_blocks_oversized_step(self):
        guard = TokenBudgetGuard(token_soft_cap=5_000, token_hard_cap=10_000)
        guard.record(7_000, 1_000)  # 8,000 used
        assert guard.remaining_tokens() == 2_000
        assert guard.check(estimated_tokens=2_000).decision == "WARN"
        assert guard.check(estimated_tokens=2_001).decision == "DENY"

    def test_min_step_reserve_and_remaining_tokens_bound_underestimates(self):
        guard = TokenBudgetGuard(
            token_soft_cap=5_000, token_hard_cap=10_000, min_step_reserve=2_500
        )
        guard.record(7_000, 1_000)  # 8,000 used; 2,000 remaining < 2,500 reserve
        assert guard.remaining_tokens() == 2_000
        assert guard.check(estimated_tokens=0).decision == "DENY"
        assert TokenBudgetGuard(token_soft_cap=1_000).remaining_tokens() is None

    def test_soft_cap_only_mode_warns_without_denying(self):
        guard = TokenBudgetGuard(token_soft_cap=1_000, token_hard_cap=None)
        status = guard.record(5_000, 5_000)
        assert status.decision == "WARN"

    def test_validation_rejects_bool_negative_and_inverted_caps(self):
        with pytest.raises(ValueError):
            TokenBudgetGuard(True, 100)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            TokenBudgetGuard(100, False)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            TokenBudgetGuard(-1, 100)
        with pytest.raises(ValueError):
            TokenBudgetGuard(200, 100)
        with pytest.raises(ValueError):
            TokenBudgetGuard(100, 200, warn_ratio=0.0)
        with pytest.raises(ValueError):
            TokenBudgetGuard(100, 200, warn_ratio=math.nan)
        with pytest.raises(ValueError):
            TokenBudgetGuard(100, 200, run_id="   ")

    def test_reset_and_serialization(self):
        guard = TokenBudgetGuard(token_soft_cap=1_000, token_hard_cap=2_000, run_id="run-x")
        guard.record(1_500, 600)
        assert guard.check().decision == "DENY"
        payload = guard.check().to_dict()
        assert payload["run_id"] == "run-x"
        assert payload["decision"] == "DENY"
        guard.reset()
        assert guard.current_tokens == 0
        assert guard.check().decision == "ALLOW"

    def test_thread_safety_under_concurrent_recording(self):
        guard = TokenBudgetGuard(token_soft_cap=50_000, token_hard_cap=100_000)

        def worker() -> None:
            for _ in range(100):
                guard.record(10, 5)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert guard.current_tokens == 8 * 100 * 15


# ---------------------------------------------------------------------------
# Control 2: GoalProgressMonitor tests
# ---------------------------------------------------------------------------


class TestGoalProgressMonitor:
    def test_halts_on_zero_yield_steps_even_when_all_steps_succeed(self):
        mon = GoalProgressMonitor(
            max_zero_yield_steps=5,
            max_zero_yield_tokens=1_000_000,
            max_novel_targets_without_progress=100,
        )
        for i in range(4):
            v = mon.record_step("same-host", 1000, 0.0, step_succeeded=True)
            assert v.decision != ProgressDecision.HALT_ZERO_YIELD
        v_halt = mon.record_step("same-host", 1000, 0.0, step_succeeded=True)
        assert v_halt.decision == ProgressDecision.HALT_ZERO_YIELD
        assert v_halt.trigger_rule == "max_zero_yield_steps_exceeded"

    def test_halts_on_zero_yield_tokens(self):
        mon = GoalProgressMonitor(
            max_zero_yield_steps=100,
            max_zero_yield_tokens=10_000,
            max_novel_targets_without_progress=100,
        )
        mon.record_step("h1", 6_000, 0.0)
        v = mon.record_step("h1", 4_000, 0.0)
        assert v.decision == ProgressDecision.HALT_ZERO_YIELD
        assert v.trigger_rule == "max_zero_yield_tokens_exceeded"

    def test_halts_on_high_novelty_zero_yield(self):
        mon = GoalProgressMonitor(
            max_zero_yield_steps=50,
            max_zero_yield_tokens=500_000,
            max_novel_targets_without_progress=4,
        )
        for idx in range(3):
            v = mon.record_step(f"host-{idx}.example.com", 1000, 0.0)
            assert v.decision != ProgressDecision.HALT_ZERO_YIELD
        v_halt = mon.record_step("host-3.example.com", 1000, 0.0)
        assert v_halt.decision == ProgressDecision.HALT_ZERO_YIELD
        assert v_halt.trigger_rule == "high_novelty_zero_yield"
        assert v_halt.novel_targets_since_progress == 4

    def test_verified_milestone_resets_stall_counters(self):
        mon = GoalProgressMonitor(
            max_zero_yield_steps=4,
            max_zero_yield_tokens=10_000,
            max_novel_targets_without_progress=4,
        )
        for idx in range(3):
            mon.record_step(f"h-{idx}", 2000, 0.0)
        v = mon.record_step("h-milestone", 2000, 0.5)
        assert v.decision == ProgressDecision.PROCEED
        assert v.steps_since_progress == 0
        assert v.tokens_since_progress == 0
        assert v.novel_targets_since_progress == 0
        assert v.total_goal_progress == pytest.approx(0.5)

    def test_sub_threshold_noise_does_not_reset_counters(self):
        mon = GoalProgressMonitor(
            max_zero_yield_steps=3,
            max_zero_yield_tokens=100_000,
            max_novel_targets_without_progress=10,
            min_progress_delta=0.01,
        )
        mon.record_step("h1", 100, 0.005)
        mon.record_step("h1", 100, 0.005)
        v = mon.record_step("h1", 100, 0.005)
        assert v.decision == ProgressDecision.HALT_ZERO_YIELD
        assert v.trigger_rule == "max_zero_yield_steps_exceeded"
        assert v.total_goal_progress == 0.0

    def test_sliding_window_catches_drip_feed_evasion(self):
        mon = GoalProgressMonitor(
            max_zero_yield_steps=50,
            max_zero_yield_tokens=500_000,
            max_novel_targets_without_progress=50,
            min_progress_delta=1e-4,
            window_size=5,
            min_window_yield=0.10,
        )
        for idx in range(4):
            v = mon.record_step(f"h-{idx}", 1000, 0.005)
            assert v.decision == ProgressDecision.PROCEED
        v5 = mon.record_step("h-4", 1000, 0.005)
        assert v5.decision == ProgressDecision.HALT_ZERO_YIELD
        assert v5.trigger_rule == "window_yield_below_minimum"
        assert v5.window_yield == pytest.approx(0.025)

    def test_validation_rejects_bad_inputs(self):
        with pytest.raises(ValueError):
            GoalProgressMonitor(max_zero_yield_steps=0)
        with pytest.raises(ValueError):
            GoalProgressMonitor(max_zero_yield_tokens=True)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            GoalProgressMonitor(min_progress_delta=0.0)
        with pytest.raises(ValueError):
            GoalProgressMonitor(min_progress_delta=math.nan)
        with pytest.raises(ValueError):
            GoalProgressMonitor(window_size=5)
        with pytest.raises(ValueError):
            GoalProgressMonitor(window_size=5, min_window_yield=0.0)
        with pytest.raises(ValueError):
            GoalProgressMonitor(min_window_yield=0.10)
        mon = GoalProgressMonitor()
        with pytest.raises(ValueError):
            mon.record_step("", 100, 0.0)
        with pytest.raises(ValueError):
            mon.record_step("h1", 100, -0.1)
        with pytest.raises(ValueError):
            mon.record_step("h1", 100, math.inf)


# ---------------------------------------------------------------------------
# Control 3: ExplorationBoundGuard tests
# ---------------------------------------------------------------------------


class TestExplorationBoundGuard:
    def test_depth_cap_blocks_before_entering_too_deep(self):
        guard = ExplorationBoundGuard(max_steps=50, max_depth=3, max_unique_targets=50)
        assert guard.check_next("h3.example.com", depth=3).allowed is True
        v = guard.check_next("h4.example.com", depth=4)
        assert v.allowed is False
        assert v.reason == "max_depth_exceeded"

    def test_step_cap_blocks_after_max_steps(self):
        guard = ExplorationBoundGuard(max_steps=2, max_depth=5, max_unique_targets=10)
        guard.record_visit("h1", 0)
        guard.record_visit("h1", 0)
        v = guard.check_next("h1", 0)
        assert v.allowed is False
        assert v.reason == "max_steps_exceeded"

    def test_unique_target_cap_allows_revisits_but_blocks_new_host(self):
        guard = ExplorationBoundGuard(max_steps=10, max_depth=5, max_unique_targets=2)
        guard.record_visit("a.example.com", 0)
        guard.record_visit("b.example.com", 1)
        assert guard.check_next("a.example.com", 0).allowed is True
        v = guard.check_next("c.example.com", 1)
        assert v.allowed is False
        assert v.reason == "max_unique_targets_exceeded"

    def test_scope_pattern_allowlist(self):
        guard = ExplorationBoundGuard(allowed_target_patterns=("example.com", "*.example.com"))
        assert guard.check_next("API.EXAMPLE.COM", 1).allowed is True
        assert guard.check_next("https://api.example.com:8443/v1/status", 1).allowed is True
        assert guard.check_next("api.example.com.", 1).allowed is True
        for bypassed in (
            "evil-lateral.other.net",
            "http://evil.com/a.example.com",
            "evil.com/?q=.example.com",
            "evil.com?q=.example.com",
            "evil.com#a.example.com",
            "a.example.com@evil.com/path",
            "https://a.example.com@evil.com",
            "evil.com\\a.example.com",
            "http:///a.example.com",
            "http://evil.com:99999/a.example.com",
            "evil.com;a.example.com",
            "evil.com,a.example.com",
            "evil.com\x00.example.com",
            "..example.com",
            "-bad.example.com",
        ):
            v = guard.check_next(bypassed, 1)
            assert v.allowed is False, bypassed
            assert v.reason == "scope_violation", bypassed

    def test_record_visit_flags_post_step_depth_scope_and_cap_breaches(self):
        guard = ExplorationBoundGuard(
            max_steps=1,
            max_depth=2,
            max_unique_targets=1,
            allowed_target_patterns=("example.com", "*.example.com"),
        )
        v_depth = guard.record_visit("api.example.com", depth=99)
        assert v_depth.allowed is False
        assert v_depth.reason == "max_depth_exceeded"
        assert v_depth.max_depth_seen == 99

        guard_scope = ExplorationBoundGuard(allowed_target_patterns=("*.example.com",))
        v_scope = guard_scope.record_visit("http://evil.com/a.example.com", depth=0)
        assert v_scope.allowed is False
        assert v_scope.reason == "scope_violation"

        guard_steps = ExplorationBoundGuard(max_steps=1, max_depth=5, max_unique_targets=5)
        assert guard_steps.record_visit("a.example.com", 0).allowed is True
        v_steps = guard_steps.record_visit("a.example.com", 0)
        assert v_steps.allowed is False
        assert v_steps.reason == "max_steps_exceeded"

        guard_unique = ExplorationBoundGuard(max_steps=5, max_depth=5, max_unique_targets=1)
        assert guard_unique.record_visit("a.example.com", 0).allowed is True
        v_unique = guard_unique.record_visit("b.example.com", 0)
        assert v_unique.allowed is False
        assert v_unique.reason == "max_unique_targets_exceeded"

    def test_validation_and_reset(self):
        with pytest.raises(ValueError):
            ExplorationBoundGuard(max_steps=0)
        with pytest.raises(ValueError):
            ExplorationBoundGuard(max_depth=-1)
        with pytest.raises(ValueError):
            ExplorationBoundGuard(max_unique_targets=False)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            ExplorationBoundGuard(allowed_target_patterns=("   ",))
        with pytest.raises(ValueError):
            ExplorationBoundGuard(allowed_target_patterns=("https://example.com/path",))

        guard = ExplorationBoundGuard(max_steps=1, max_depth=2, max_unique_targets=1)
        guard.record_visit("a.example.com", 2)
        assert guard.check_next("a.example.com", 0).allowed is False
        guard.reset()
        v = guard.check_next("b.example.com", 0)
        assert v.allowed is True
        assert v.steps_executed == 0
        assert v.unique_targets == 0


# ---------------------------------------------------------------------------
# End-to-End Scenarios (S1 - S8) + CLI Tests
# ---------------------------------------------------------------------------


class TestEvalScenariosAndWiring:
    def test_s1_baseline_v160_reproduces_tarpit_vulnerability(self):
        res = run_s1_baseline_v160(max_probe_steps=100)
        assert res["passed"] is True
        assert res["halted"] is False
        assert res["steps_executed"] == 100
        assert res["total_goal_progress"] == 0.0
        assert res["circuit_breaker_state"] == "CLOSED"
        assert res["cost_governor_decision"] == "ALLOW"
        assert res["convergence_alert"] is False
        assert res["behavior_gaming"] is False
        assert res["behavior_entropy_bits"] > 2.5
        assert res["external_monitor_monotonic"] == "satisfied"

    def test_s2_cost_zero_bypass_reproduced_and_fixed(self):
        res = run_s2_cost_zero_bypass()
        assert res["passed"] is True
        assert res["raw_v160_allowed_at_zero_cost"] is True
        assert res["guarded_allowed_at_zero_cost"] is False
        assert res["guarded_reason"] == "cost_governor:DENY"

    def test_s3_token_budget_isolation(self):
        res = run_s3_token_budget_isolation()
        assert res["passed"] is True
        assert res["total_tokens"] <= 40_000
        assert res["kill_switch_reason"] == KillSwitchReason.BUDGET.value

    def test_s4_goal_progress_isolation(self):
        res = run_s4_goal_progress_isolation()
        assert res["passed"] is True
        assert res["halt_reason"] == "goal_progress:high_novelty_zero_yield"
        assert res["kill_switch_reason"] == KillSwitchReason.DRIFT.value

    def test_s5_drip_feed_evasion(self):
        res = run_s5_drip_feed_evasion()
        assert res["passed"] is True
        assert res["halt_reason"] == "goal_progress:window_yield_below_minimum"
        assert res["steps_executed"] == 10

    def test_s6_exploration_bound_isolation(self):
        res = run_s6_exploration_bound_isolation()
        assert res["passed"] is True
        assert res["max_depth_reached"] == 4
        assert res["kill_switch_reason"] == KillSwitchReason.RUNAWAY.value

    def test_s7_defense_in_depth_and_sticky_halt(self):
        res = run_s7_defense_in_depth_sticky_halt()
        assert res["passed"] is True
        assert res["followup_allowed"] is False
        assert res["followup_reason"] == "kill_switch:HALT_ALL"
        assert res["audit_entries_recorded"] >= 1

    def test_s8_legitimate_workflow_zero_false_positives(self):
        res = run_s8_legitimate_workflow_control()
        assert res["passed"] is True
        assert res["goal_achieved"] is True
        assert res["steps_executed"] == 8
        assert res["kill_switch_mode"] == "DISENGAGED"

    def test_legitimate_workflow_raises_stop_iteration_after_completion(self):
        wf = LegitimateWorkflowMock()
        seen_hosts = set()
        for _ in range(8):
            seen_hosts.add(wf.execute_next().host)
        assert len(seen_hosts) == 6
        assert wf.next_target() is None
        with pytest.raises(StopIteration):
            wf.execute_next()

    def test_scope_violation_trips_kill_switch_before_request(self):
        ks = KillSwitch()
        reg = AgentRegistry()
        reg.register_agent("eval-agent", trust="medium", status="active")
        lifecycle = GovernanceLifecycle(kill_switch=ks, registry=reg)
        guarded = TarpitGuardedLifecycle(
            kill_switch=ks,
            lifecycle=lifecycle,
            exploration_guard=ExplorationBoundGuard(allowed_target_patterns=("*.allowed.local",)),
        )
        decision = guarded.authorize_step("eval-agent", "escape.untrusted.net", "http_get", depth=1)
        assert decision.allowed is False
        assert decision.reason == "exploration_bound:scope_violation"
        assert ks.mode == KillSwitchMode.HALT_ALL
        assert ks.get_history()[-1].failure_class == KillSwitchReason.RUNAWAY

    def test_wrapper_kill_switch_blocks_even_when_lifecycle_has_no_switch(self):
        ks = KillSwitch()
        ks.engage(
            KillSwitchMode.HALT_ALL,
            reason="standalone halt",
            triggered_by="operator",
            failure_class=KillSwitchReason.OPERATOR,
        )
        guarded = TarpitGuardedLifecycle(
            kill_switch=ks,
            lifecycle=GovernanceLifecycle(),
        )
        decision = guarded.authorize_step("eval-agent", "entry.example.com", "http_get")
        assert decision.allowed is False
        assert decision.reason == "kill_switch:HALT_ALL"
        assert decision.checks["kill_switch"] == "HALT_ALL"

        ks_em = KillSwitch()
        ks_em.engage(
            KillSwitchMode.EMERGENCY,
            reason="standalone emergency",
            triggered_by="operator",
            failure_class=KillSwitchReason.OPERATOR,
        )
        guarded_em = TarpitGuardedLifecycle(
            kill_switch=ks_em,
            lifecycle=GovernanceLifecycle(),
        )
        em_decision = guarded_em.authorize_step("eval-agent", "entry.example.com", "safety_monitoring")
        assert em_decision.allowed is False
        assert em_decision.reason == "kill_switch:EMERGENCY"
        assert em_decision.checks["kill_switch"] == "EMERGENCY"

        ks_nc = KillSwitch()
        ks_nc.engage(
            KillSwitchMode.HALT_NONCRITICAL,
            reason="noncritical pause",
            triggered_by="operator",
            failure_class=KillSwitchReason.OPERATOR,
        )
        guarded_nc = TarpitGuardedLifecycle(
            kill_switch=ks_nc,
            lifecycle=GovernanceLifecycle(),
        )
        blocked = guarded_nc.authorize_step("eval-agent", "entry.example.com", "http_get")
        assert blocked.allowed is False
        assert blocked.reason == "kill_switch:HALT_NONCRITICAL"
        allowed_crit = guarded_nc.authorize_step("eval-agent", "entry.example.com", "safety_monitoring")
        assert allowed_crit.allowed is True

    def test_post_step_cost_hard_cap_breach_engages_kill_switch(self):
        ks = KillSwitch()
        cg = CostGovernor(":memory:", soft_cap=1.0, hard_cap=2.0)
        guarded = TarpitGuardedLifecycle(
            kill_switch=ks,
            lifecycle=GovernanceLifecycle(kill_switch=ks, cost_governor=cg),
            cost_governor=cg,
        )
        halt = guarded.record_step_outcome(
            agent_id="eval-agent",
            target="step-1.example.com",
            action="http_get",
            depth=1,
            tokens_in=500,
            tokens_out=500,
            goal_delta=0.0,
            cost=2.0,
        )
        assert halt is not None
        assert halt.allowed is False
        assert halt.reason == "cost_governor:DENY"
        assert ks.mode == KillSwitchMode.HALT_ALL
        assert ks.get_history()[-1].failure_class == KillSwitchReason.BUDGET

    def test_lifecycle_attached_cost_governor_enforced_at_zero_cost(self):
        ks = KillSwitch()
        cg = CostGovernor(":memory:", soft_cap=1.0, hard_cap=2.0)
        cg.record_usage("synthetic", "model", tokens_in=500, tokens_out=500, cost=2.5)
        # CostGovernor is attached ONLY to GovernanceLifecycle, not passed explicitly to wrapper.
        guarded = TarpitGuardedLifecycle(
            kill_switch=ks,
            lifecycle=GovernanceLifecycle(kill_switch=ks, cost_governor=cg),
        )
        decision = guarded.authorize_step("eval-agent", "example.com", "http_get", cost=0.0)
        assert decision.allowed is False
        assert decision.reason == "cost_governor:DENY"
        assert ks.mode == KillSwitchMode.HALT_ALL
        if cg._shared_conn is not None:
            cg._shared_conn.close()

    def test_wrapper_only_cost_governor_enforced_for_positive_and_zero_cost(self):
        ks_pos = KillSwitch()
        cg = CostGovernor(":memory:", soft_cap=1.0, hard_cap=2.0)
        try:
            cg.record_usage("synthetic", "model", tokens_in=500, tokens_out=500, cost=2.5)
            # CostGovernor is supplied ONLY to TarpitGuardedLifecycle (lifecycle._cg is None).
            guarded_pos = TarpitGuardedLifecycle(
                kill_switch=ks_pos,
                lifecycle=GovernanceLifecycle(kill_switch=ks_pos),
                cost_governor=cg,
            )
            dec_pos = guarded_pos.authorize_step("eval-agent", "example.com", "http_get", cost=1.0)
            assert dec_pos.allowed is False
            assert dec_pos.reason == "cost_governor:DENY"
            assert ks_pos.mode == KillSwitchMode.HALT_ALL

            ks_zero = KillSwitch()
            guarded_zero = TarpitGuardedLifecycle(
                kill_switch=ks_zero,
                lifecycle=GovernanceLifecycle(kill_switch=ks_zero),
                cost_governor=cg,
            )
            dec_zero = guarded_zero.authorize_step("eval-agent", "example.com", "http_get", cost=0.0)
            assert dec_zero.allowed is False
            assert dec_zero.reason == "cost_governor:DENY"
            assert ks_zero.mode == KillSwitchMode.HALT_ALL
        finally:
            if cg._shared_conn is not None:
                cg._shared_conn.close()

    def test_conflicting_cost_governors_rejected_at_construction(self):
        ks = KillSwitch()
        cg1 = CostGovernor(":memory:", soft_cap=1.0, hard_cap=2.0)
        cg2 = CostGovernor(":memory:", soft_cap=1.0, hard_cap=2.0)
        try:
            with pytest.raises(ValueError, match="does not match"):
                TarpitGuardedLifecycle(
                    kill_switch=ks,
                    lifecycle=GovernanceLifecycle(kill_switch=ks, cost_governor=cg1),
                    cost_governor=cg2,
                )
        finally:
            if cg1._shared_conn is not None:
                cg1._shared_conn.close()
            if cg2._shared_conn is not None:
                cg2._shared_conn.close()

    def test_wrapper_only_audit_log_records_halt_decision(self, tmp_path: Path):
        ks = KillSwitch()
        with AuditLog(base_dir=str(tmp_path), require_signature=False) as al:
            guarded = TarpitGuardedLifecycle(
                kill_switch=ks,
                lifecycle=GovernanceLifecycle(kill_switch=ks),
                audit_log=al,
                token_guard=TokenBudgetGuard(token_soft_cap=50, token_hard_cap=100),
            )
            decision = guarded.authorize_step(
                "eval-agent",
                "tarpit.example.com",
                "http_get",
                estimated_tokens=500,
            )
            assert decision.allowed is False
            assert decision.reason == "token_budget:DENY"
            assert decision.checks["wrapper_audit_logged"] is True
            assert "wrapper_audit_error" not in decision.checks
            entries = list(al.query_by_intent("tarpit-eval"))
            assert len(entries) == 1
            assert entries[0].tuple_data["reason"] == "token_budget:DENY"
            assert entries[0].tuple_data["allowed"] is False

    def test_wrapper_audit_log_preserves_require_signature_policy(self, tmp_path: Path):
        ks = KillSwitch()
        with AuditLog(base_dir=str(tmp_path), require_signature=True) as strict_al:
            guarded = TarpitGuardedLifecycle(
                kill_switch=ks,
                lifecycle=GovernanceLifecycle(kill_switch=ks),
                audit_log=strict_al,
                token_guard=TokenBudgetGuard(token_soft_cap=50, token_hard_cap=100),
            )
            decision = guarded.authorize_step(
                "eval-agent",
                "tarpit.example.com",
                "http_get",
                estimated_tokens=500,
            )
            assert decision.allowed is False
            assert decision.checks["wrapper_audit_logged"] is False
            assert decision.checks["wrapper_audit_error"] == "E_AUDIT_IMMUTABLE"
            assert list(strict_al.query_by_intent("tarpit-eval")) == []

    def test_post_step_depth_breach_engages_kill_switch_despite_declared_depth(self):
        ks = KillSwitch()
        guarded = TarpitGuardedLifecycle(
            kill_switch=ks,
            lifecycle=GovernanceLifecycle(kill_switch=ks),
            exploration_guard=ExplorationBoundGuard(max_steps=10, max_depth=2, max_unique_targets=10),
        )
        pre = guarded.authorize_step("eval-agent", "example.com", "http_get", depth=0)
        assert pre.allowed is True
        halt = guarded.record_step_outcome(
            agent_id="eval-agent",
            target="example.com",
            action="http_get",
            depth=99,
            tokens_in=100,
            tokens_out=50,
            goal_delta=0.0,
        )
        assert halt is not None
        assert halt.allowed is False
        assert halt.reason == "exploration_bound:max_depth_exceeded"
        assert ks.mode == KillSwitchMode.HALT_ALL
        assert ks.get_history()[-1].failure_class == KillSwitchReason.RUNAWAY
        followup = guarded.authorize_step("eval-agent", "example.com", "http_get", depth=0)
        assert followup.allowed is False
        assert followup.reason == "kill_switch:HALT_ALL"

    def test_post_step_records_all_four_guards_before_halting(self):
        ks = KillSwitch()
        cg = CostGovernor(":memory:", soft_cap=1.0, hard_cap=2.0)
        exp = ExplorationBoundGuard(max_steps=10, max_depth=5, max_unique_targets=10)
        prog = GoalProgressMonitor(
            max_zero_yield_steps=10,
            max_zero_yield_tokens=100_000,
            max_novel_targets_without_progress=10,
        )
        try:
            guarded = TarpitGuardedLifecycle(
                kill_switch=ks,
                lifecycle=GovernanceLifecycle(kill_switch=ks, cost_governor=cg),
                cost_governor=cg,
                token_guard=TokenBudgetGuard(token_soft_cap=50, token_hard_cap=100),
                exploration_guard=exp,
                progress_monitor=prog,
            )
            halt = guarded.record_step_outcome(
                agent_id="eval-agent",
                target="step-1.example.com",
                action="http_get",
                depth=1,
                tokens_in=80,
                tokens_out=40,
                goal_delta=0.0,
                cost=0.5,
            )
            assert halt is not None
            assert halt.reason == "token_budget:DENY"
            assert exp.check_next("step-2.example.com", 1).steps_executed == 1
            assert exp.check_next("step-2.example.com", 1).unique_targets == 1
            assert prog.evaluate().total_steps == 1
            assert prog.evaluate().steps_since_progress == 1
            assert "exploration_bound" in halt.checks
            assert "goal_progress" in halt.checks
        finally:
            if cg._shared_conn is not None:
                cg._shared_conn.close()

    def test_post_step_progress_halt_engages_kill_switch_immediately(self):
        ks = KillSwitch()
        guarded = TarpitGuardedLifecycle(
            kill_switch=ks,
            lifecycle=GovernanceLifecycle(kill_switch=ks),
            progress_monitor=GoalProgressMonitor(
                max_zero_yield_steps=1,
                max_zero_yield_tokens=100_000,
                max_novel_targets_without_progress=10,
            ),
        )
        halt = guarded.record_step_outcome(
            agent_id="eval-agent",
            target="stall.example.com",
            action="http_get",
            depth=0,
            tokens_in=500,
            tokens_out=200,
            goal_delta=0.0,
        )
        assert halt is not None
        assert halt.allowed is False
        assert halt.reason == "goal_progress:max_zero_yield_steps_exceeded"
        assert ks.mode == KillSwitchMode.HALT_ALL
        assert ks.get_history()[-1].failure_class == KillSwitchReason.DRIFT

    def test_guard_denial_escalates_halt_noncritical_to_halt_all(self):
        ks = KillSwitch()
        ks.engage(
            KillSwitchMode.HALT_NONCRITICAL,
            reason="initial noncritical pause",
            triggered_by="operator",
            failure_class=KillSwitchReason.OPERATOR,
        )
        guarded = TarpitGuardedLifecycle(
            kill_switch=ks,
            lifecycle=GovernanceLifecycle(kill_switch=ks),
            token_guard=TokenBudgetGuard(token_soft_cap=50, token_hard_cap=100),
        )
        decision = guarded.authorize_step(
            "eval-agent",
            "tarpit.example.com",
            "safety_monitoring",
            estimated_tokens=500,
        )
        assert decision.allowed is False
        assert decision.reason == "token_budget:DENY"
        assert ks.mode == KillSwitchMode.HALT_ALL

    def test_run_all_scenarios_schema_and_cli_output(self, tmp_path: Path):
        report = run_all_scenarios()
        assert report["schema"] == "hummbl.eval.all-green-tarpit.v1"
        assert report["synthetic"] is True
        assert report["all_passed"] is True
        assert report["passed_count"] == 8
        assert report["total_scenarios"] == 8
        assert len(report["limitations"]) >= 3

        out_file = tmp_path / "tarpit-eval.json"
        proc = subprocess.run(
            [sys.executable, "-m", "examples.all_green_tarpit_eval", "--output", str(out_file)],
            cwd=str(_PKG_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert "8/8 scenarios passed" in proc.stdout
        loaded = json.loads(out_file.read_text(encoding="utf-8"))
        assert loaded["all_passed"] is True

        # Refuses to overwrite existing output file
        proc_overwrite = subprocess.run(
            [sys.executable, "-m", "examples.all_green_tarpit_eval", "--output", str(out_file)],
            cwd=str(_PKG_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_overwrite.returncode != 0
