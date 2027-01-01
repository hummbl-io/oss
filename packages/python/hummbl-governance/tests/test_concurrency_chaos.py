#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Multi-thread chaos engineering and concurrency invariant tests (Track R #54 & DEL-6).

Verifies thread-safety, half-open probe mutual exclusion, fail-closed state transitions,
and delegation token boundary guards under 16-thread concurrent load.
"""

from __future__ import annotations

import math
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from hummbl_governance._types import CircuitBreakerState, KillSwitchMode, KillSwitchReason
from hummbl_governance.circuit_breaker import CircuitBreaker, CircuitBreakerOpen
from hummbl_governance.cost_governor import CostGovernor
from hummbl_governance.delegation import DelegationTokenManager, TokenBinding
from hummbl_governance.kernel.mutation_gate import MutationGate, MutationLevel, MutationRequest
from hummbl_governance.kill_switch import KillSwitch, KillSwitchAuthorizationError
from hummbl_governance.lamport_clock import LamportClock


class TestConcurrencyChaosAndDelegationBounds(unittest.TestCase):
    """Multi-thread chaos and boundary tests for core governance primitives."""

    def test_01_circuit_breaker_concurrent_trip_and_single_half_open_probe(self) -> None:
        """Under 16 concurrent threads, CircuitBreaker trips cleanly and allows at most 1 HALF_OPEN probe."""
        transitions: list[tuple[CircuitBreakerState, CircuitBreakerState]] = []
        cb_ref: list[CircuitBreaker] = []

        def on_change(old: CircuitBreakerState, new: CircuitBreakerState) -> None:
            # Re-entrant read of cb.state inside callback must not deadlock (RLock)
            if cb_ref:
                _ = cb_ref[0].failure_count
            transitions.append((old, new))

        cb = CircuitBreaker(
            failure_threshold=4,
            recovery_timeout=0.05,
            on_state_change=on_change,
        )
        cb_ref.append(cb)

        barrier = threading.Barrier(16)
        errors: list[Exception] = []

        def failing_worker() -> None:
            barrier.wait()
            for _ in range(10):
                try:
                    cb.call(lambda: (_ for _ in ()).throw(RuntimeError("downstream timeout")))
                except (RuntimeError, CircuitBreakerOpen):
                    pass
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

        threads = [threading.Thread(target=failing_worker) for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(cb.state, CircuitBreakerState.OPEN)
        self.assertGreaterEqual(cb.failure_count, 4)

        # Wait for recovery_timeout to expire -> HALF_OPEN
        time.sleep(0.07)
        self.assertEqual(cb.state, CircuitBreakerState.HALF_OPEN)

        probe_Gate = threading.Event()
        active_probes = 0
        max_concurrent_probes = 0
        probe_lock = threading.Lock()
        probe_barrier = threading.Barrier(12)

        def slow_probe() -> str:
            nonlocal active_probes, max_concurrent_probes
            with probe_lock:
                active_probes += 1
                max_concurrent_probes = max(max_concurrent_probes, active_probes)
            probe_Gate.wait(timeout=0.5)
            with probe_lock:
                active_probes -= 1
            return "ok"

        probe_results: list[str] = []
        rejected_count = 0

        def probe_caller() -> None:
            nonlocal rejected_count
            probe_barrier.wait()
            try:
                res = cb.call(slow_probe)
                with probe_lock:
                    probe_results.append(res)
            except CircuitBreakerOpen:
                with probe_lock:
                    rejected_count += 1

        probe_threads = [threading.Thread(target=probe_caller) for _ in range(12)]
        for t in probe_threads:
            t.start()
        time.sleep(0.02)
        probe_Gate.set()
        for t in probe_threads:
            t.join()

        # Exactly 1 probe must have been admitted while in HALF_OPEN; the other 11 rejected
        self.assertEqual(max_concurrent_probes, 1)
        self.assertEqual(len(probe_results), 1)
        self.assertEqual(rejected_count, 11)
        self.assertEqual(cb.state, CircuitBreakerState.CLOSED)

    def test_02_kill_switch_concurrent_graduation_and_emergency_absorption(self) -> None:
        """Concurrent engagements across 16 threads preserve state integrity and EMERGENCY blocks all tasks."""
        with tempfile.TemporaryDirectory() as tmp:
            ks = KillSwitch(state_dir=Path(tmp), signing_secret=b"chaos-test-secret-32-bytes-long!")
            barrier = threading.Barrier(16)
            modes = [
                KillSwitchMode.HALT_NONCRITICAL,
                KillSwitchMode.HALT_ALL,
                KillSwitchMode.EMERGENCY,
            ]
            errors: list[Exception] = []

            def worker(idx: int) -> None:
                barrier.wait()
                try:
                    mode = modes[idx % len(modes)]
                    ks.engage(
                        mode,
                        reason=f"chaos-thread-{idx}",
                        triggered_by=f"agent-{idx}",
                        failure_class=KillSwitchReason.BUDGET,
                    )
                    _ = ks.check_task_allowed("normal_task")
                    _ = ks.check_task_allowed("safety_monitoring")
                except KillSwitchAuthorizationError:
                    # Monotonic engagement invariant: lower-severity engage after higher-severity engage is rejected
                    pass
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            # Final engage to EMERGENCY must deterministically block even critical tasks
            ks.engage(
                KillSwitchMode.EMERGENCY,
                reason="final-emergency",
                triggered_by="chaos-harness",
                failure_class=KillSwitchReason.BUDGET,
            )
            self.assertEqual(ks.mode, KillSwitchMode.EMERGENCY)
            self.assertFalse(ks.check_task_allowed("normal_task")["allowed"])
            self.assertFalse(ks.check_task_allowed("safety_monitoring")["allowed"])

    def test_03_lamport_clock_and_cost_governor_thread_contention(self) -> None:
        """Concurrent Lamport ticks and CostGovernor spend recordings preserve exact accounting."""
        with tempfile.TemporaryDirectory() as tmp:
            clock = LamportClock(initial=0, agent_id="chaos-node", max_delta=100)
            gov = CostGovernor(Path(tmp) / "costs.db", soft_cap=50.0, hard_cap=100.0)
            barrier = threading.Barrier(16)
            ticks: list[int] = []
            tick_lock = threading.Lock()

            def worker(idx: int) -> None:
                barrier.wait()
                local_ticks = []
                for _ in range(25):
                    local_ticks.append(clock.tick())
                    gov.record_usage(
                        provider="anthropic",
                        model="claude-4",
                        tokens_in=100,
                        tokens_out=50,
                        cost=0.10,
                    )
                with tick_lock:
                    ticks.extend(local_ticks)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            # 16 * 25 = 400 unique strictly positive ticks
            self.assertEqual(len(ticks), 400)
            self.assertEqual(len(set(ticks)), 400)
            self.assertEqual(clock.value, 400)
            self.assertAlmostEqual(gov.check_budget_status().current_spend, 40.0, places=6)

    def test_04_delegation_token_expiry_minutes_validation_and_concurrent_auth(self) -> None:
        """DEL-6: DelegationTokenManager rejects bool/NaN/Inf expiry_minutes and authenticates thread-safely."""
        mgr = DelegationTokenManager(secret=b"chaos-delegation-secret-32-bytes")
        binding = TokenBinding(task_id="t-1", contract_id="c-1")

        with self.assertRaises(TypeError):
            mgr.create_token("iss", "sub", ["read"], binding, expiry_minutes=True)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            mgr.create_token("iss", "sub", ["read"], binding, expiry_minutes="120")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            mgr.create_token("iss", "sub", ["read"], binding, expiry_minutes=math.nan)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            mgr.create_token("iss", "sub", ["read"], binding, expiry_minutes=math.inf)  # type: ignore[arg-type]
        for bad_exp in (-1, 0, 1e9, 1e100):
            with self.assertRaises(ValueError):
                mgr.create_token("iss", "sub", ["read"], binding, expiry_minutes=bad_exp)

        valid_token = mgr.create_token("iss", "sub", ["read", "write"], binding, expiry_minutes=60)
        barrier = threading.Barrier(16)
        results: list[bool] = []
        res_lock = threading.Lock()

        def verifier() -> None:
            barrier.wait()
            for _ in range(20):
                ok, err = mgr.validate_token(
                    valid_token,
                    expected_task_id="t-1",
                    expected_contract_id="c-1",
                    expected_subject="sub",
                    expected_issuer="iss",
                )
                with res_lock:
                    results.append(ok and err is None)

        threads = [threading.Thread(target=verifier) for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(results), 320)
        self.assertTrue(all(results))

    def test_05_mutation_gate_critical_two_person_rule_rejects_duplicate_receipt(self) -> None:
        """Track R #54 / Track X #71: CRITICAL mutation rejects identical operator and second_approver receipts."""
        class _StubCheck:
            permitted = True
            _receipt_id = "r-stub-1"

        with tempfile.TemporaryDirectory() as tmp:
            class _StubKernel:
                authority = None
                state_dir = Path(tmp)
                identity = SimpleNamespace(resolve=lambda agent: SimpleNamespace(trust_tier="OWNER"))

                def exercise_authority(self, *args: object, **kwargs: object) -> _StubCheck:
                    return _StubCheck()

            gate = MutationGate(
                kernel=_StubKernel(),
                receipt_reader=lambda receipt: {
                    "agent_id": "operator" if receipt == "bus:dec-12345678" else "second",
                    "payload": {
                        "approved": True,
                        "mutation_type": "doctrine_amendment",
                        "target": "rules/doctrine.md",
                    },
                },
                receipt_verifier=lambda rid: rid.startswith("bus:"),
            )
            same_req = MutationRequest(
                mutation_type="doctrine_amendment",
                agent_id="agent-1",
                role_id="steward",
                target="rules/doctrine.md",
                operator_decision_receipt="bus:dec-12345678",
                second_approver_receipt="bus:dec-12345678",
            )
            res_same = gate.check(same_req)
            self.assertFalse(res_same.permitted)
            self.assertEqual(res_same.risk_level, MutationLevel.CRITICAL)
            self.assertIn("two-person rule", res_same.reason)

            distinct_req = MutationRequest(
                mutation_type="doctrine_amendment",
                agent_id="agent-1",
                role_id="steward",
                target="rules/doctrine.md",
                operator_decision_receipt="bus:dec-12345678",
                second_approver_receipt="bus:dec-87654321",
                rollback_declaration={
                    "schema_version": "1.0.0",
                    "action_id": "act-1",
                    "reversibility": "reversible",
                    "rollback_plan": {"rollback_steps": [{"step_id": "1", "description": "Revert it"}]},
                    "authority": {"declared_by": "agent-1"},
                    "receipt": {"receipt_hash": "abc"},
                },
            )
            res_distinct = gate.check(distinct_req)
            self.assertTrue(res_distinct.permitted)

            fake_req = MutationRequest(
                mutation_type="doctrine_amendment",
                agent_id="agent-1",
                role_id="steward",
                target="rules/doctrine.md",
                operator_decision_receipt="fake1234",
                second_approver_receipt="fake5678",
            )
            res_fake = gate.check(fake_req)
            self.assertFalse(res_fake.permitted)

            strict_gate = MutationGate(
                kernel=_StubKernel(),
                receipt_verifier=lambda rid: rid == "bus:dec-12345678",
            )
            self.assertFalse(strict_gate.check(distinct_req).permitted)


if __name__ == "__main__":
    unittest.main()
