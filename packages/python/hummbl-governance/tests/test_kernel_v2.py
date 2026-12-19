# Copyright 2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the Base120 Micro-Kernel (v2.0) and Commutation Invariants."""

import dataclasses
import hashlib
import hmac
import json
import time
import unittest

from hummbl_governance.kernel_v2 import (
    QUORUM_RECEIPT_ACTOR,
    BarrierStatus,
    Base120Coordinate,
    Base120Family,
    Base120MicroKernel,
    CapabilityToken,
    GuardedAutomaton,
    LedgerReceipt,
    ProjectionFunctor,
    QuorumBarrier,
    SeverityLevel,
)


class TestBase120MicroKernel(unittest.TestCase):

    def setUp(self) -> None:
        self.kernel = Base120MicroKernel(release_key=b"test-operator-secret")

    def test_base120_coordinates(self) -> None:
        coord = Base120Coordinate(Base120Family.SYSTEMS, 1)
        self.assertEqual(str(coord), "SY1")
        with self.assertRaises(ValueError):
            Base120Coordinate(Base120Family.INVERSION, 25)

    def test_sy_monotonic_automaton(self) -> None:
        auto = self.kernel.automaton
        self.assertEqual(auto.state.severity, SeverityLevel.DISENGAGED)

        # Autonomous upgrade to HALT_ALL
        auto.transition("ANOMALY", SeverityLevel.HALT_ALL, "Drift detected")
        self.assertEqual(auto.state.severity, SeverityLevel.HALT_ALL)

        # Autonomous downgrade must be blocked
        with self.assertRaises(PermissionError):
            auto.transition("NORMAL", SeverityLevel.DISENGAGED, "Try unhalt")

        # Downgrade with valid operator release token succeeds
        # (Fix Round 2, 2566: generate_release_token now also binds the target;
        # the call site names it -- no assertion in this test is changed.)
        token = auto.generate_release_token(auto.state, SeverityLevel.DISENGAGED)
        auto.transition("NORMAL", SeverityLevel.DISENGAGED, "Operator resolved", release_token=token)
        self.assertEqual(auto.state.severity, SeverityLevel.DISENGAGED)

    def test_security_secrets_fail_closed(self) -> None:
        with self.assertRaises(ValueError):
            GuardedAutomaton("ROOT_GOVERNOR")
        with self.assertRaises(ValueError):
            GuardedAutomaton("ROOT_GOVERNOR", release_key=b"")
        with self.assertRaises(ValueError):
            ProjectionFunctor.redact_pseudonymize({"email": "a@example.com"}, {"email"})

    def test_re_causal_ledger_integrity(self) -> None:
        ledger = self.kernel.ledger
        r1 = ledger.append("agent_01", "write_file", {"path": "a.txt"})
        r2 = ledger.append("agent_01", "deploy_saas", {"env": "prod"})

        self.assertEqual(r1.sequence_id, 1)
        self.assertEqual(r2.sequence_id, 2)
        self.assertEqual(r2.prev_hash, r1.receipt_hash)
        self.assertTrue(ledger.verify_integrity())

        # Canonical JSON prevents delimiter collisions and binds coordinate
        h_a = LedgerReceipt.compute_receipt_hash(1, "agent:admin", "deploy", "p", "0" * 64, 1.0, "RE1")
        h_b = LedgerReceipt.compute_receipt_hash(1, "agent", "admin:deploy", "p", "0" * 64, 1.0, "RE1")
        h_c = LedgerReceipt.compute_receipt_hash(1, "agent:admin", "deploy", "p", "0" * 64, 1.0, "SY1")
        self.assertNotEqual(h_a, h_b)
        self.assertNotEqual(h_a, h_c)

    def test_p_capability_token_attenuation(self) -> None:
        root_token = self.kernel.issue_token(
            issuer="operator",
            subject="orchestrator",
            depth=3,
            allowed_scopes=("saas:create", "saas:deploy", "db:write"),
            lifetime_seconds=3600,
        )

        # Child token must attenuate depth and scope
        child_token = self.kernel.attenuate_token(
            root_token,
            new_subject="worker_agent",
            sub_scopes={"saas:create", "db:write"},
            lifetime_seconds=600,
        )

        self.assertEqual(child_token.depth, 2)
        self.assertEqual(child_token.issuer, "orchestrator")
        self.assertEqual(child_token.subject, "worker_agent")
        self.assertEqual(set(child_token.allowed_scopes), {"db:write", "saas:create"})

        # Cannot expand scope
        with self.assertRaises(PermissionError):
            self.kernel.attenuate_token(child_token, "sub_worker", {"admin:root"}, 300)

        # Tampered token via dataclasses.replace is rejected
        tampered = dataclasses.replace(child_token, allowed_scopes=("admin:root",))
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(tampered, "deploy", "admin:root", {})

        # Forged unsigned token is rejected
        forged = CapabilityToken(
            token_id="tok_forged",
            issuer="operator",
            subject="attacker",
            depth=1,
            max_depth=1,
            allowed_scopes=("saas:deploy",),
            expiry=time.time() + 300,
        )
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(forged, "deploy", "saas:deploy", {})

    def test_co_quorum_barrier(self) -> None:
        op_key = b"operator-hmac-key"
        sec_key = b"security-officer-hmac-key"
        barrier = QuorumBarrier(
            barrier_id="bar_001",
            action_intent="production_fleet_promotion",
            required_signers={"operator", "security_officer"},
            signer_keys={"operator": op_key, "security_officer": sec_key},
        )

        # Unauthorized, empty, and forged proofs must all fail
        self.assertFalse(barrier.submit_signature("unauthorized_agent", "sig_123"))
        self.assertFalse(barrier.submit_signature("operator", ""))
        self.assertFalse(barrier.submit_signature("operator", "forged_sig"))

        op_proof = barrier.sign_approval("operator", op_key)
        sec_proof = barrier.sign_approval("security_officer", sec_key)
        self.assertTrue(barrier.submit_signature("operator", op_proof))
        self.assertEqual(barrier.status.value, "PENDING")

        self.assertTrue(barrier.submit_signature("security_officer", sec_proof))
        self.assertEqual(barrier.status.value, "APPROVED")

    def test_in_constraint_predicates(self) -> None:
        pred = self.kernel.predicates
        ok, msg = pred.assert_falsifiability({"hypothesis": "model X is better", "falsifier": "accuracy < 0.90"})
        self.assertTrue(ok)

        bad_ok, bad_msg = pred.assert_falsifiability({"hypothesis": "infinite growth"})
        self.assertFalse(bad_ok)

    def test_de_projection_functors(self) -> None:
        proj = self.kernel.projections
        payload = {"user_id": "usr_123", "email": "john@example.com", "action": "login"}
        redacted = proj.redact_pseudonymize(payload, pii_fields={"email"}, salt="test-redaction-salt")

        self.assertEqual(redacted["user_id"], "usr_123")
        self.assertTrue(redacted["email"].startswith("[PSEUDO_"))

    def test_cross_generator_commutation_tensor(self) -> None:
        """Test commutation between Automaton (SY), Filter (P), and Ledger (RE)."""
        token = self.kernel.issue_token(
            issuer="operator",
            subject="worker_01",
            depth=1,
            allowed_scopes=("saas:deploy", "ops:audit"),
            lifetime_seconds=300,
        )

        # 1. Healthy execution succeeds and emits receipt
        receipt = self.kernel.execute_governed_action(
            token=token,
            action="deploy",
            scope="saas:deploy",
            payload={"cluster": "us-east-1"},
        )
        self.assertEqual(receipt.sequence_id, 1)

        # 2. Scope violation fails closed without state mutation
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(
                token=token,
                action="nuke_db",
                scope="admin:destructive",
                payload={},
            )
        self.assertEqual(self.kernel.ledger.height, 1)  # No receipt emitted

        # 3. HALT_NONCRITICAL blocks noncritical actions but permits critical actions
        self.kernel.automaton.transition("DEGRADED", SeverityLevel.HALT_NONCRITICAL, "Budget warning")
        with self.assertRaises(RuntimeError):
            self.kernel.execute_governed_action(
                token=token,
                action="deploy",
                scope="saas:deploy",
                payload={"cluster": "us-east-1"},
            )
        crit_receipt = self.kernel.execute_governed_action(
            token=token,
            action="audit_logging",
            scope="ops:audit",
            payload={"event": "degraded_audit"},
        )
        self.assertEqual(crit_receipt.sequence_id, 2)

        # 4. Automaton preemption (EMERGENCY) blocks all actions regardless of capability
        self.kernel.automaton.transition("EMERGENCY_HALT", SeverityLevel.EMERGENCY, "Intrusion alert")
        with self.assertRaises(RuntimeError):
            self.kernel.execute_governed_action(
                token=token,
                action="audit_logging",
                scope="ops:audit",
                payload={},
            )
        self.assertEqual(self.kernel.ledger.height, 2)  # Still 2, fail-closed preserved

    def test_security_round2_nan_lifetime_cross_kernel_and_quorum_hardening(self) -> None:
        # 1. NaN / inf / non-positive lifetime rejected; NaN expiry fails closed
        for bad_lt in (float("nan"), float("inf"), 0.0, -10.0):
            with self.assertRaises(ValueError):
                self.kernel.issue_token("op", "worker", ("s",), lifetime_seconds=bad_lt)
        nan_tok = CapabilityToken(
            token_id="tok_nan",
            issuer="op",
            subject="w",
            depth=1,
            max_depth=1,
            allowed_scopes=("s",),
            expiry=float("nan"),
        )
        self.assertFalse(nan_tok.is_valid_for("s"))

        # 2. Cross-kernel token replay blocked even with identical release_key
        other = Base120MicroKernel(release_key=b"test-operator-secret")
        tok = self.kernel.issue_token("op", "worker", ("saas:deploy",))
        with self.assertRaises(PermissionError):
            other.execute_governed_action(tok, "deploy", "saas:deploy", {})

        # 3. QuorumBarrier hides signer_keys from repr and ignores unverified pre-populated entries
        op_key = b"op-secret-key"
        sec_key = b"sec-secret-key"
        barrier = QuorumBarrier(
            barrier_id="bar_002",
            action_intent="deploy",
            required_signers={"operator", "security_officer"},
            signer_keys={"operator": op_key, "security_officer": sec_key},
            collected_signatures={"security_officer": "forged_prepopulated"},
        )
        self.assertNotIn("op-secret-key", repr(barrier))
        op_proof = barrier.sign_approval("operator", op_key)
        self.assertTrue(barrier.submit_signature("operator", op_proof))
        self.assertEqual(barrier.status.value, "PENDING")

        # 4. CausalLedger.verify_integrity catches _latest_hash divergence
        self.kernel.ledger.append("a", "act", {})
        self.assertTrue(self.kernel.ledger.verify_integrity())
        self.kernel.ledger._latest_hash = "f" * 64
        self.assertFalse(self.kernel.ledger.verify_integrity())


class TestFixRound2(unittest.TestCase):
    """Fix Round 2 (PR #690): attacks 2561-2566, repairs B2-R75-B2-R79."""

    def setUp(self) -> None:
        self.kernel = Base120MicroKernel(release_key=b"test-operator-secret")
        self.op_key = b"operator-hmac-key"
        self.sec_key = b"security-officer-hmac-key"

    def _barrier(self, barrier_id: str = "bar_fix", timeout_seconds: float = 3600.0) -> QuorumBarrier:
        return self.kernel.create_barrier(
            barrier_id=barrier_id,
            action_intent="production_fleet_promotion",
            required_signers={"operator", "security_officer"},
            signer_keys={"operator": self.op_key, "security_officer": self.sec_key},
            timeout_seconds=timeout_seconds,
            authorized_actions={"deploy"},
        )

    def _approve(self, barrier: QuorumBarrier) -> None:
        barrier.submit_signature("operator", barrier.sign_approval("operator", self.op_key))
        barrier.submit_signature(
            "security_officer", barrier.sign_approval("security_officer", self.sec_key)
        )

    def _token(self) -> CapabilityToken:
        return self.kernel.issue_token(
            issuer="operator",
            subject="worker_01",
            depth=1,
            allowed_scopes=("saas:deploy",),
            lifetime_seconds=300,
        )

    @staticmethod
    def _payload_hash(payload: dict) -> str:
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    def test_2561_approved_outcome_appends_exactly_one_receipt(self) -> None:
        barrier = self._barrier()
        ledger = self.kernel.ledger
        self.assertEqual(ledger.height, 0)

        # No premature receipt: a proper subset of signatures appends nothing
        op_proof = barrier.sign_approval("operator", self.op_key)
        self.assertTrue(barrier.submit_signature("operator", op_proof))
        self.assertEqual(barrier.status, BarrierStatus.PENDING)
        self.assertEqual(ledger.height, 0)

        sec_proof = barrier.sign_approval("security_officer", self.sec_key)
        self.assertTrue(barrier.submit_signature("security_officer", sec_proof))
        self.assertEqual(barrier.status, BarrierStatus.APPROVED)
        self.assertEqual(ledger.height, 1)  # exactly +1

        receipt = barrier.terminal_receipt
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt.actor, QUORUM_RECEIPT_ACTOR)
        self.assertEqual(receipt.action, "quorum_approved")
        self.assertEqual(receipt.coordinate, "CO1.RE1")
        # Content binding: payload_hash commits to barrier, intent, outcome,
        # signer set, and per-proof hashes
        expected_payload = {
            "barrier_id": "bar_fix",
            "action_intent": "production_fleet_promotion",
            "outcome": "APPROVED",
            "signers": ["operator", "security_officer"],
            "proof_hashes": {
                "operator": hashlib.sha256(op_proof.encode("utf-8")).hexdigest(),
                "security_officer": hashlib.sha256(sec_proof.encode("utf-8")).hexdigest(),
            },
        }
        self.assertEqual(receipt.payload_hash, self._payload_hash(expected_payload))
        self.assertTrue(ledger.verify_integrity())

        # No double receipt: further submissions and a suspend attempt refuse
        self.assertFalse(barrier.submit_signature("operator", op_proof))
        self.kernel.automaton.transition("EMERGENCY_HALT", SeverityLevel.EMERGENCY, "Intrusion")
        self.assertFalse(self.kernel.suspend_barrier("bar_fix", "too late"))
        self.assertEqual(barrier.status, BarrierStatus.APPROVED)
        self.assertEqual(ledger.height, 1)

    def test_2561_rejected_outcome_appends_exactly_one_receipt(self) -> None:
        barrier = self._barrier(timeout_seconds=0.0)  # already timed out
        ledger = self.kernel.ledger
        proof = barrier.sign_approval("operator", self.op_key)
        self.assertFalse(barrier.submit_signature("operator", proof))
        self.assertEqual(barrier.status, BarrierStatus.REJECTED)
        self.assertEqual(ledger.height, 1)  # exactly +1
        receipt = barrier.terminal_receipt
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt.action, "quorum_rejected")
        self.assertEqual(receipt.coordinate, "CO1.RE1")
        # No double receipt on a second attempt
        self.assertFalse(barrier.submit_signature("operator", proof))
        self.assertEqual(ledger.height, 1)
        self.assertTrue(ledger.verify_integrity())

    def test_2561_2563_suspended_outcome_authentication_state_and_reason(self) -> None:
        barrier = self._barrier()
        ledger = self.kernel.ledger

        # Automaton not halting: kernel suspension refused (state check)
        self.assertFalse(self.kernel.suspend_barrier("bar_fix", "halt preemption"))
        self.assertEqual(barrier.status, BarrierStatus.PENDING)
        self.assertEqual(ledger.height, 0)

        # Unauthenticated suspension refused even during a halt
        self.kernel.automaton.transition("ANOMALY", SeverityLevel.HALT_ALL, "Drift detected")
        self.assertFalse(barrier.suspend("halt preemption", "00" * 32))
        self.assertEqual(barrier.status, BarrierStatus.PENDING)
        self.assertEqual(ledger.height, 0)

        # Authenticated, state-checked suspension succeeds and receipts once
        self.assertTrue(self.kernel.suspend_barrier("bar_fix", "halt preemption"))
        self.assertEqual(barrier.status, BarrierStatus.SUSPENDED)
        self.assertEqual(barrier.suspension_reason, "halt preemption")
        self.assertEqual(ledger.height, 1)  # exactly +1
        receipt = barrier.terminal_receipt
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt.action, "quorum_suspended")
        self.assertEqual(receipt.coordinate, "CO1.RE1")
        # The reason is committed into the receipt's payload
        expected_payload = {
            "barrier_id": "bar_fix",
            "action_intent": "production_fleet_promotion",
            "outcome": "SUSPENDED",
            "signers": [],
            "proof_hashes": {},
            "suspension_reason": "halt preemption",
        }
        self.assertEqual(receipt.payload_hash, self._payload_hash(expected_payload))

        # Terminal: a second suspension refuses, no second receipt
        self.assertFalse(self.kernel.suspend_barrier("bar_fix", "again"))
        self.assertEqual(ledger.height, 1)
        self.assertTrue(ledger.verify_integrity())

        # Fail-closed: a barrier with no configured suspend_key cannot suspend
        solo = QuorumBarrier(
            barrier_id="bar_solo",
            action_intent="deploy",
            required_signers={"operator"},
            signer_keys={"operator": self.op_key},
        )
        self.assertFalse(solo.suspend("reason", "ab" * 32))
        self.assertFalse(solo.suspend("reason"))
        self.assertEqual(solo.status, BarrierStatus.PENDING)

    def test_2561_interleaved_chain_integrity_and_fold_exclusion(self) -> None:
        token = self._token()
        barrier = self._barrier()
        ledger = self.kernel.ledger

        r1 = self.kernel.execute_governed_action(token, "deploy", "saas:deploy", {"n": 1})
        self._approve(barrier)
        r3 = self.kernel.execute_governed_action(
            token, "deploy", "saas:deploy", {"n": 2}, barrier_id="bar_fix"
        )
        self.assertEqual(ledger.height, 3)
        self.assertEqual(r3.sequence_id, 3)
        self.assertTrue(ledger.verify_integrity())  # head check across the interleave

        # DE x RE fold: quorum decisions are governance events, not processing
        doc = ProjectionFunctor.fold_records_of_processing(list(ledger._entries))
        self.assertEqual(doc["total_processing_events"], 2)
        self.assertNotIn("quorum_approved", doc["distinct_actions"])
        self.assertEqual(doc["latest_anchor"], r3.receipt_hash)

    def test_2561_tampered_quorum_receipt_breaks_integrity(self) -> None:
        barrier = self._barrier()
        self._approve(barrier)
        ledger = self.kernel.ledger
        self.assertTrue(ledger.verify_integrity())
        ledger._entries[0] = dataclasses.replace(ledger._entries[0], coordinate="RE1")
        self.assertFalse(ledger.verify_integrity())

    def test_2562_coordinate_stamp_matches_path_taken(self) -> None:
        token = self._token()
        barrier = self._barrier()
        ledger = self.kernel.ledger

        # Non-quorum path: the true Filter-to-Ledger coordinate, not CO1.RE1
        r_plain = self.kernel.execute_governed_action(token, "deploy", "saas:deploy", {})
        self.assertEqual(r_plain.coordinate, "P1.RE1")

        # Consultation before a decision: refused, nothing appended
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(
                token, "deploy", "saas:deploy", {}, barrier_id="bar_fix"
            )
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(
                token, "deploy", "saas:deploy", {}, barrier_id="bar_unknown"
            )
        self.assertEqual(ledger.height, 1)

        # Consultation after APPROVED: quorum coordinate, attesting what occurred
        self._approve(barrier)
        r_quorum = self.kernel.execute_governed_action(
            token, "deploy", "saas:deploy", {}, barrier_id="bar_fix"
        )
        self.assertEqual(r_quorum.coordinate, "CO1.RE1")
        self.assertTrue(ledger.verify_integrity())

    def test_approved_barrier_is_single_use(self) -> None:
        token = self._token()
        barrier = self._barrier()
        ledger = self.kernel.ledger
        self._approve(barrier)

        r1 = self.kernel.execute_governed_action(
            token, "deploy", "saas:deploy", {"n": 1}, barrier_id="bar_fix"
        )
        self.assertEqual(r1.coordinate, "CO1.RE1")
        self.assertIsNotNone(barrier.consumed_receipt)
        self.assertEqual(barrier.consumed_receipt.receipt_hash, r1.receipt_hash)

        # A second consultation of the same APPROVED barrier is refused
        # and appends nothing.
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(
                token, "deploy", "saas:deploy", {"n": 2}, barrier_id="bar_fix"
            )
        self.assertEqual(ledger.height, 2)  # quorum_approved + one governed action

    def test_issue_token_rejects_nonpositive_depth(self) -> None:
        for bad_depth in (0, -1, 1.5, "3", True):
            with self.subTest(depth=bad_depth):
                with self.assertRaises((ValueError, TypeError)):
                    self.kernel.issue_token(
                        issuer="operator",
                        subject="worker_01",
                        depth=bad_depth,
                        allowed_scopes=("saas:deploy",),
                        lifetime_seconds=300,
                    )

        # A depth-1 root delegates exactly one level; the child leaf
        # (depth 0) executes but cannot delegate further.
        root = self.kernel.issue_token(
            issuer="operator",
            subject="worker_01",
            depth=1,
            allowed_scopes=("saas:deploy",),
            lifetime_seconds=300,
        )
        leaf = self.kernel.attenuate_token(
            root, "leaf_agent", {"saas:deploy"}, lifetime_seconds=60
        )
        self.assertEqual(leaf.depth, 0)
        receipt = self.kernel.execute_governed_action(
            leaf, "deploy", "saas:deploy", {}
        )
        self.assertEqual(receipt.sequence_id, 1)
        with self.assertRaises(PermissionError):
            self.kernel.attenuate_token(leaf, "grandchild", {"saas:deploy"}, 30)

    def test_2566_release_token_binds_source_and_target(self) -> None:
        auto = self.kernel.automaton
        auto.transition("ANOMALY", SeverityLevel.HALT_ALL, "Drift detected")

        # A token minted for DISENGAGED does not authorise a different target
        token = auto.generate_release_token(auto.state, SeverityLevel.DISENGAGED)
        with self.assertRaises(PermissionError):
            auto.transition(
                "DEGRADED", SeverityLevel.HALT_NONCRITICAL, "Partial", release_token=token
            )
        self.assertEqual(auto.state.severity, SeverityLevel.HALT_ALL)

        # The bound target succeeds
        auto.transition("NORMAL", SeverityLevel.DISENGAGED, "Resolved", release_token=token)
        self.assertEqual(auto.state.severity, SeverityLevel.DISENGAGED)

        # Old-scheme (source-only) tokens no longer verify
        auto.transition("ANOMALY", SeverityLevel.HALT_ALL, "Drift again")
        state = auto.state
        old_payload = f"{auto.name}:{state.severity.name}:{state.timestamp}".encode("utf-8")
        old_token = hmac.new(b"test-operator-secret", old_payload, hashlib.sha256).hexdigest()
        with self.assertRaises(PermissionError):
            auto.transition(
                "NORMAL", SeverityLevel.DISENGAGED, "Resolved", release_token=old_token
            )

    def test_b2r77_predicate_check_wired_opt_in(self) -> None:
        token = self._token()
        ledger = self.kernel.ledger

        # Predicate supplied and failing: rejected before append, height unchanged
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(
                token,
                "deploy",
                "saas:deploy",
                {},
                required_payload_keys={"cluster"},
            )
        self.assertEqual(ledger.height, 0)

        # Predicate supplied and satisfied: action receipts normally
        receipt = self.kernel.execute_governed_action(
            token,
            "deploy",
            "saas:deploy",
            {"cluster": "us-east-1"},
            required_payload_keys={"cluster"},
        )
        self.assertEqual(receipt.sequence_id, 1)

        # Predicate not supplied: behaviour unchanged (no check performed)
        self.kernel.execute_governed_action(token, "deploy", "saas:deploy", {})
        self.assertEqual(ledger.height, 2)


class TestReviewRound3(unittest.TestCase):
    """PR #690 review round 3: intent binding, actor reservation, instance
    challenges, strict coordinate/severity/timeout validation."""

    def setUp(self) -> None:
        self.kernel = Base120MicroKernel(release_key=b"test-operator-secret")
        self.op_key = b"operator-hmac-key"
        self.sec_key = b"security-officer-hmac-key"

    def _barrier(self, **kw) -> QuorumBarrier:
        args = dict(
            barrier_id="bar_r3",
            action_intent="production_fleet_promotion",
            required_signers={"operator", "security_officer"},
            signer_keys={"operator": self.op_key, "security_officer": self.sec_key},
        )
        args.update(kw)
        return self.kernel.create_barrier(**args)

    def _approve(self, barrier: QuorumBarrier) -> None:
        barrier.submit_signature("operator", barrier.sign_approval("operator", self.op_key))
        barrier.submit_signature(
            "security_officer", barrier.sign_approval("security_officer", self.sec_key)
        )

    def _token(self) -> CapabilityToken:
        return self.kernel.issue_token(
            issuer="operator",
            subject="worker_01",
            depth=1,
            allowed_scopes=("saas:deploy",),
            lifetime_seconds=300,
        )

    def test_barrier_intent_must_match_authorized_action(self) -> None:
        token = self._token()
        barrier = self._barrier()
        self._approve(barrier)
        # intent names a different operation than the requested action
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(
                token, "delete_database", "saas:deploy", {}, barrier_id="bar_r3"
            )
        self.assertEqual(self.kernel.ledger.height, 1)  # only quorum_approved
        # authorized_actions allowlist admits the declared action
        barrier2 = self._barrier(barrier_id="bar_r3b", authorized_actions={"delete_database"})
        self._approve(barrier2)
        receipt = self.kernel.execute_governed_action(
            token, "delete_database", "saas:deploy", {}, barrier_id="bar_r3b"
        )
        self.assertEqual(receipt.coordinate, "CO1.RE1")

    def test_quorum_receipt_actor_is_reserved(self) -> None:
        with self.assertRaises(ValueError):
            self.kernel.issue_token(
                issuer="operator",
                subject="quorum_barrier",
                depth=1,
                allowed_scopes=("saas:deploy",),
                lifetime_seconds=300,
            )
        # attenuated child tokens cannot smuggle the reserved subject either
        parent = self._token()
        child = self.kernel.attenuate_token(
            parent, "quorum_barrier", {"saas:deploy"}, 60.0
        )
        with self.assertRaises(PermissionError):
            self.kernel.execute_governed_action(child, "deploy", "saas:deploy", {})
        # direct ledger appends with the reserved actor are refused
        with self.assertRaises(ValueError):
            self.kernel.ledger.append("quorum_barrier", "read_data", {})
        # quorum_-prefixed actions remain the legitimate use
        self.kernel.ledger.append("quorum_barrier", "quorum_approved", {})

    def test_approval_proof_bound_to_barrier_instance(self) -> None:
        # two standalone barriers sharing id/intent/keys must not cross-verify
        keys = {"operator": self.op_key}
        b1 = QuorumBarrier(
            barrier_id="shared", action_intent="deploy",
            required_signers={"operator"}, signer_keys=keys,
        )
        b2 = QuorumBarrier(
            barrier_id="shared", action_intent="deploy",
            required_signers={"operator"}, signer_keys=keys,
        )
        proof = b1.sign_approval("operator", self.op_key)
        self.assertFalse(b2._is_valid_proof("operator", proof))
        self.assertTrue(b1._is_valid_proof("operator", proof))

    def test_coordinate_index_rejects_non_int(self) -> None:
        for bad in (1.5, True, "3", 0, 21):
            with self.subTest(index=bad):
                with self.assertRaises((ValueError, TypeError)):
                    Base120Coordinate(Base120Family.SYSTEMS, bad)
        self.assertEqual(str(Base120Coordinate(Base120Family.SYSTEMS, 1)), "SY1")
        self.assertEqual(str(Base120Coordinate(Base120Family.SYSTEMS, 20)), "SY20")

    def test_transition_rejects_non_severity(self) -> None:
        auto = GuardedAutomaton("ROOT_GOVERNOR", release_key=b"k" * 16)
        for bad in (float("nan"), 5, "HALT_ALL", True, None):
            with self.subTest(severity=bad):
                with self.assertRaises(TypeError):
                    auto.transition("X", bad, "reason")

    def test_barrier_rejects_nonfinite_timeout(self) -> None:
        for bad in (float("nan"), float("inf"), -1.0, "3600", True):
            with self.subTest(timeout=bad):
                with self.assertRaises((ValueError, TypeError)):
                    QuorumBarrier(
                        barrier_id="b", action_intent="i",
                        required_signers={"s"}, signer_keys={"s": b"k"},
                        timeout_seconds=bad,
                    )
        # zero timeout still constructs (immediate expiry on first submit)
        b = QuorumBarrier(
            barrier_id="b0", action_intent="i",
            required_signers={"s"}, signer_keys={"s": b"k"}, timeout_seconds=0.0,
        )
        self.assertEqual(b.timeout_seconds, 0.0)


if __name__ == "__main__":
    unittest.main()
