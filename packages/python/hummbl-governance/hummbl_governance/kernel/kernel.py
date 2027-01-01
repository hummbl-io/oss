# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Kernel — Main orchestrator for all seven engines.

The Kernel is the operating system of the fleet. It guarantees
invariants K1-K11 through seven specialized engines plus K9-K11
enforcement via rollback, recovery, and integrity primitives.
"""

from __future__ import annotations

import hmac
import logging
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, TypeVar


from .authority_engine import AuthorityCheck, AuthorityEngine
from .doctrine_engine import DoctrineEngine
from .evidence_engine import EvidenceEngine
from .identity_engine import IdentityEngine
from ._validation import require_safe_id
from .invariants import KernelInvariant, KernelPanic
from .law_engine import LawEngine
from .mutation_gate import MutationGate, MutationRequest, GateResult
from .receipt_engine import Receipt, ReceiptEngine
from .receipt_integrity_monitor import raise_on_integrity_violation
from .recovery_verifier import raise_on_recovery_violation
from .rollback import raise_on_rollback_violation
from .schedule_engine import ScheduleEngine
from .sequence_engine import SequenceEngine

T = TypeVar("T")

# Best-effort corpus adapter import
try:
    from ..corpus_adapter import CorpusAdapter
except ImportError:
    CorpusAdapter = None  # type: ignore[misc,assignment]

logger = logging.getLogger(__name__)

def _default_state_dir() -> Path:
    """Return the default Kernel state directory.

    Resolution order:
    1. HUMMBL_KERNEL_STATE_DIR environment variable
    2. XDG_DATA_HOME/hummbl-governance/kernel (Unix)
    3. ~/.local/share/hummbl-governance/kernel (fallback)
    """
    if env_dir := os.environ.get("HUMMBL_KERNEL_STATE_DIR"):
        return Path(env_dir)
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "hummbl-governance" / "kernel"
    return Path.home() / ".local" / "share" / "hummbl-governance" / "kernel"


DEFAULT_STATE_DIR = _default_state_dir()


class Kernel:
    """The Governance Kernel for multi-agent AI systems.

    Usage:
        kernel = Kernel.boot()
        receipt = kernel.receipt.create(agent_id="devin", action_type="STATUS")
        violations = kernel.law.evaluate(receipt.__dict__)
        kernel.receipt.store(receipt)
    """

    def __init__(
        self, state_dir: Path | None = None, enforce_identity: bool = True
    ) -> None:
        """Initialize the Kernel.

        Args:
            state_dir: Directory for kernel state files.
            enforce_identity: When True (default), wire the identity engine
                into the receipt engine to enforce K3 (ghost-agent rejection).
                Set to False explicitly to opt out for backward compatibility
                with callers that cannot yet wire identity enforcement.
        """
        self.state_dir = state_dir or DEFAULT_STATE_DIR
        self.state_dir.mkdir(parents=True, exist_ok=True)

        # Wire corpus adapter if HUMMBL_CORPUS_DIR is set
        corpus_dir = os.environ.get("HUMMBL_CORPUS_DIR")
        corpus_adapter = None
        if corpus_dir and CorpusAdapter is not None:
            try:
                corpus_adapter = CorpusAdapter(
                    corpus_dir=Path(corpus_dir),
                    state_dir=self.state_dir,
                )
            except Exception:
                logger.warning(
                    "Failed to initialize CorpusAdapter for dir %s; continuing without corpus ingestion",
                    corpus_dir,
                    exc_info=True,
                )

        # Initialize all seven engines + doctrine
        # Identity engine is created first so it can be wired into the
        # receipt engine for K3 ghost-agent enforcement (issue K3-01).
        self.identity = IdentityEngine(self.state_dir)
        self.receipt = ReceiptEngine(
            self.state_dir,
            corpus_adapter=corpus_adapter,
            identity_engine=self.identity if enforce_identity else None,
        )
        self.law = LawEngine()
        self.sequence = SequenceEngine(self.state_dir)
        self.evidence = EvidenceEngine()
        self.authority = AuthorityEngine(self.state_dir)
        self.schedule = ScheduleEngine(self.state_dir)
        self.doctrine = DoctrineEngine(
            self.state_dir, receipt_verifier=self.verify_promotion_receipt
        )
        self.mutation_gate = MutationGate(
            self,
            receipt_verifier=self.verify_decision_receipt,
            distinct_approver_verifier=self.verify_distinct_approvers,
            receipt_reader=self._read_decision,
        )

        self.booted = False
        self.boot_receipt_id: str = ""

    @classmethod
    def boot(cls, state_dir: Path | None = None) -> "Kernel":
        """Boot the Kernel through its 8-phase sequence.

        Returns an initialized and validated Kernel instance.
        Raises KernelPanic if any phase fails.
        """
        kernel = cls(state_dir)
        kernel._boot_sequence()
        return kernel

    def _boot_sequence(self) -> None:
        """Execute the 7-phase Kernel boot sequence."""
        logger.info("KERNEL BOOT: Phase 0 — Hardware/OS check")
        # Phase 0: Basic system check
        if not os.access(self.state_dir, os.W_OK):
            raise KernelPanic(
                KernelInvariant.RECEIPT,
                f"State directory not writable: {self.state_dir}",
            )

        logger.info("KERNEL BOOT: Phase 1 — Identity bootstrap")
        # Phase 1: Verify identity registry
        if not self.identity.registry_file.exists():
            logger.warning("Identity registry not found; creating empty registry")
            self.identity.registry_file.touch()

        # Register the kernel itself as a built-in identity so it can
        # create boot receipts when K3 identity enforcement is active.
        if "kernel" not in self.identity._identities:
            self.identity.register(
                agent_id="kernel",
                trust_tier="TRUSTED",
                capabilities=["boot", "receipt"],
            )

        logger.info("KERNEL BOOT: Phase 2 — Law bootstrap")
        # Phase 2: Verify scaling law atlas
        if not self.law.laws:
            logger.warning("Scaling Law Atlas not found; operating in degraded mode")

        logger.info("KERNEL BOOT: Phase 3 — Receipt engine init")
        # Phase 3: Verify receipt storage
        self.receipt.receipts_dir.mkdir(parents=True, exist_ok=True)

        logger.info("KERNEL BOOT: Phase 4 — Role registration")
        # Phase 4: Load active roles from identity engine
        for agent_id, identity in self.identity._identities.items():
            for role_id in identity.active_roles:
                logger.info(f"  Registered role {role_id} for {agent_id}")

        logger.info("KERNEL BOOT: Phase 5 — Bus init")
        # Phase 5: Verify bus connectivity (simplified)
        # In full implementation, verify TSV integrity and bridge

        logger.info("KERNEL BOOT: Phase 6 — Loop start")
        # Phase 6: Register default schedules
        # Officer roles will register their own loops

        logger.info("KERNEL BOOT: Phase 7 — Doctrine bootstrap")
        # Phase 7: Verify doctrine engine and promotion graph
        self.doctrine.doctrine_dir.mkdir(parents=True, exist_ok=True)
        logger.info(
            "  Doctrine promotion graph: %s stages, %s valid edges",
            len(self.doctrine._valid_promotions),
            sum(len(v) for v in self.doctrine._valid_promotions.values()),
        )

        logger.info("KERNEL BOOT: Phase 8 — Handoff")
        # Phase 8: Post KERNEL_BOOT receipt
        seq_id = self.sequence.next("kernel")
        receipt = self.receipt.create(
            agent_id="kernel",
            action_type="KERNEL_BOOT",
            payload={
                "phase": 8,
                "laws_loaded": len(self.law.laws),
                "doctrine_stages": len(self.doctrine._valid_promotions),
                "identities_loaded": len(self.identity._identities),
                "schedules_loaded": len(self.schedule._schedules),
            },
            law_checks=["SL-07"],
            sequence_id=seq_id,
        )
        self.boot_receipt_id = self.receipt.store(receipt)
        self.booted = True

        logger.info(f"KERNEL BOOT COMPLETE: receipt={self.boot_receipt_id}")

    def health(self) -> dict[str, Any]:
        """Return Kernel health status."""
        if not self.booted:
            return {"status": "NOT_BOOTED", "healthy": False}

        law_healthy = len(self.law.laws) > 0 and not getattr(self.law, "degraded", False)
        engine_health = {
            "receipt_engine": True,
            "law_engine": law_healthy,
            "identity_engine": self.identity.registry_file.exists(),
            "sequence_engine": self.sequence.counters_file.exists(),
            "evidence_engine": True,
            "authority_engine": True,  # Engine healthy even if no exercises yet
            "schedule_engine": True,  # Engine healthy even if no schedules yet
        }

        all_healthy = all(engine_health.values())
        degraded_reasons: list[str] = []
        if not law_healthy:
            reason = getattr(self.law, "degraded_reason", None) or "no scaling laws loaded"
            degraded_reasons.append(f"law_engine: {reason}")

        return {
            "status": "HEALTHY" if all_healthy else "DEGRADED",
            "healthy": all_healthy,
            "booted": self.booted,
            "boot_receipt_id": self.boot_receipt_id,
            "engines": engine_health,
            "laws_loaded": len(self.law.laws),
            "degraded_reasons": degraded_reasons,
            "identities_loaded": len(self.identity._identities),
            "schedules_active": len(self.schedule._schedules),
        }

    def create_receipt(
        self,
        agent_id: str,
        action_type: str,
        payload: dict[str, Any] | None = None,
        law_checks: list[str] | None = None,
        evidence_grade: str = "UNGRADED",
    ) -> Receipt:
        """Create a receipt with automatic sequence_id assignment.

        This is the primary syscall for agent actions. The kernel grades
        ``payload["claims"]`` itself. ``evidence_grade`` can lower that grade,
        never raise it, and is ignored when there are no claims.
        """
        if not self.booted:
            raise KernelPanic(
                KernelInvariant.RECEIPT,
                "Kernel not booted; cannot create receipts",
            )

        # K3: Require explicit registration before receipt creation.
        # Ghost agents (unregistered agent_id) are rejected by the
        # ReceiptEngine. The Kernel does NOT auto-register — agents
        # must be explicitly registered via identity.register() before
        # they can create receipts.

        # K4: Assign sequence_id
        seq_id = self.sequence.next(agent_id)

        # K1: Get previous receipt hash for chain
        last_receipt = self.receipt.last_for_agent(agent_id)
        prev_hash = last_receipt.compute_hash() if last_receipt else ""

        # K5: Record the kernel's own grade, or the caller's if it is lower.
        grade = self.evidence.grade_receipt_claims(payload)
        ranks = ("A", "B", "C")
        if grade in ranks and evidence_grade in ranks:
            grade = ranks[max(ranks.index(grade), ranks.index(evidence_grade))]

        receipt = self.receipt.create(
            agent_id=agent_id,
            action_type=action_type,
            payload=payload or {},
            law_checks=law_checks or [],
            evidence_grade=grade,
            prev_receipt_hash=prev_hash,
            sequence_id=seq_id,
        )
        return receipt

    def store_receipt(self, receipt: Receipt, strict_law: bool = False) -> str:
        """Store a receipt and evaluate against laws.

        Args:
            receipt: The receipt to store.
            strict_law: If True, law violations raise KernelPanic (K2 strict
                mode). If False (default), violations are logged as warnings
                but the receipt is still stored (advisory mode).

        Returns:
            The stored receipt ID.

        Raises:
            KernelPanic: If strict_law=True and any law violations are found.
        """
        # K2: Evaluate against laws
        violations = self.law.evaluate(receipt.__dict__)
        if violations:
            if strict_law:
                raise KernelPanic(
                    KernelInvariant.LAW,
                    f"Receipt {receipt.receipt_id} has {len(violations)} law violations "
                    f"(strict_law mode): {violations}",
                    agent_id=receipt.agent_id,
                )
            logger.warning(
                f"Receipt {receipt.receipt_id} has {len(violations)} law violations"
            )

        receipt_id = self.receipt.store(receipt)

        # Update identity last_receipt_time
        identity = self.identity.resolve(receipt.agent_id)
        if identity:
            identity.last_receipt_time = receipt.timestamp
            self.identity._save_identities()

        return receipt_id

    # Active non-probationary tiers from IdentityEngine.TRUST_TIERS.
    # PROBATIONARY and REVOKED (and any unrecognized tier) fail closed.
    _ADMISSIBLE_TRUST_TIERS: frozenset[str] = frozenset(
        {"OWNER", "TRUSTED", "MEDIUM-HIGH", "MEDIUM"}
    )

    def admit_proposal(
        self,
        proposal: dict[str, Any],
        *,
        agent_id: str,
        is_proposer: bool = False,
    ) -> Receipt:
        """Validate a state-transition proposal via admission_control and record receipt.

        Wires ``validate_admission`` directly into the Kernel syscall surface
        (remediating the Kernel half of hummbl-io/oss#517 Finding 2).
        Fails closed before minting any receipt when:
        - the kernel is not booted,
        - ``agent_id`` is unregistered, lacks an admissible trust tier (e.g.
          ``PROBATIONARY`` or ``REVOKED``), or has no declared capabilities,
        - ``proposal`` fails schema or gateway-emitted field validation, or
        - ``proposal["executor"]["actor_id"]`` does not match ``agent_id``.
        """
        from .admission_control import validate_admission

        if not self.booted:
            raise KernelPanic(
                KernelInvariant.RECEIPT,
                "Kernel not booted; cannot admit proposals",
            )

        identity = self.identity.resolve(agent_id)
        if identity is None:
            raise KernelPanic(
                KernelInvariant.IDENTITY,
                f"Unregistered agent {agent_id!r} cannot admit proposals",
                agent_id=agent_id,
            )
        if identity.trust_tier not in self._ADMISSIBLE_TRUST_TIERS:
            raise KernelPanic(
                KernelInvariant.AUTHORITY,
                f"Agent {agent_id!r} with trust tier {identity.trust_tier!r} "
                f"cannot admit proposals",
                agent_id=agent_id,
            )
        if not any(
            isinstance(cap, str) and cap.strip()
            for cap in identity.capability_vector
        ):
            raise KernelPanic(
                KernelInvariant.AUTHORITY,
                f"Agent {agent_id!r} has no declared capabilities and cannot admit proposals",
                agent_id=agent_id,
            )

        validate_admission(proposal, is_proposer=is_proposer)

        executor = proposal.get("executor")
        proposal_actor = executor.get("actor_id") if isinstance(executor, dict) else None
        if not isinstance(proposal_actor, str) or proposal_actor != agent_id:
            raise KernelPanic(
                KernelInvariant.IDENTITY,
                f"Proposal actor_id {proposal_actor!r} does not match caller "
                f"agent_id {agent_id!r}",
                agent_id=agent_id,
            )

        receipt = self.create_receipt(
            agent_id=agent_id,
            action_type="ADMISSION_GRANTED",
            payload={"proposal": proposal, "is_proposer": is_proposer},
        )
        self.store_receipt(receipt)
        return receipt

    def check_authority(
        self,
        agent_id: str,
        role_id: str,
        authority: str,
        context: dict[str, Any] | None = None,
    ) -> AuthorityCheck:
        """Check if an agent can exercise an authority."""
        check = self.authority.check(
            agent_id=agent_id,
            role_id=role_id,
            authority=authority,
            context=context or {},
        )
        return check

    def exercise_authority(
        self,
        agent_id: str,
        role_id: str,
        authority: str,
        context: dict[str, Any] | None = None,
    ) -> AuthorityCheck:
        """Exercise an authority with full logging."""
        check = self.check_authority(agent_id, role_id, authority, context)

        # Create receipt for the authority exercise
        receipt = self.create_receipt(
            agent_id=agent_id,
            action_type="AUTHORITY_EXERCISE",
            payload={
                "role_id": role_id,
                "authority": authority,
                "permitted": check.permitted,
                "context": context or {},
            },
            law_checks=["SL-07"],
        )
        receipt_id = self.store_receipt(receipt)

        # Log to authority engine
        self.authority.log_exercise(
            agent_id=agent_id,
            role_id=role_id,
            authority=authority,
            check=check,
            receipt_id=receipt_id,
        )

        return check

    # ── Pre-Mutation Gate (K6 enforcement) ──────────────────────

    _DECISION_ACTION_TYPES: frozenset[str] = frozenset(
        {"DECISION", "OPERATOR_DECISION", "APPROVAL"}
    )

    def verify_decision_receipt(self, receipt_id: str) -> bool:
        """Verify an operator DECISION or approver receipt against ReceiptEngine.

        Checks that the receipt exists in the kernel's receipt store, carries a
        valid HMAC-SHA256 signature, and has a decision/approval action_type.
        Fails closed (returns False) on missing, forged, tampered, or
        non-decision receipts.
        """
        try:
            return self.receipt.verify_receipt(
                receipt_id,
                allowed_action_types=self._DECISION_ACTION_TYPES,
            )
        except (KernelPanic, OSError, ValueError):
            logger.warning(
                "Decision receipt verification failed for %r; failing closed",
                receipt_id,
                exc_info=True,
            )
            return False

    def verify_promotion_receipt(self, operator_receipt: dict[str, Any]) -> bool:
        """Verify the operator receipt presented for a doctrine promotion (D5).

        Returns True only when all of these hold:
        - a receipt with this ``receipt_id`` is in the kernel's receipt store,
          has a valid HMAC-SHA256 signature and action_type ``PROMOTE``;
        - the presented signature is the stored one;
        - the agent that issued it is registered with trust tier ``OWNER``.

        Fails closed (returns False) on anything else. Two limits remain:
        - The receipt is not bound to one artifact or stage, so an operator's
          genuine receipt can be presented again for a different promotion.
        - Neither ``create_receipt`` nor ``identity.register`` authenticates its
          caller. Code that can call this Kernel can create a receipt in the
          operator's name or register an ``OWNER``, so keep the Kernel out of
          reach of the agents it governs.
        """
        receipt_id = operator_receipt.get("receipt_id")
        signature = operator_receipt.get("signature")
        if not isinstance(receipt_id, str) or not isinstance(signature, str):
            return False
        try:
            stored = self.receipt.get_by_id(receipt_id)
            if stored is None or stored.action_type != "PROMOTE":
                return False
            if not self.receipt.validate(stored):
                return False
            if not hmac.compare_digest(
                signature.encode("utf-8"), stored.signature.encode("utf-8")
            ):
                return False
            issuer = self.identity.resolve(stored.agent_id)
        except (KernelPanic, OSError, ValueError):
            logger.warning(
                "Promotion receipt verification failed for %r; failing closed",
                receipt_id,
                exc_info=True,
            )
            return False
        return issuer is not None and issuer.trust_tier == "OWNER"

    def _read_decision(self, receipt_id: str) -> dict[str, Any] | None:
        """Read a decision once, and return it only if that copy is valid."""
        receipt = self.receipt.get_by_id(receipt_id)
        if (
            receipt is None
            or receipt.action_type not in self._DECISION_ACTION_TYPES
            or not self.receipt.validate(receipt)
        ):
            return None
        return asdict(receipt)

    def approve_mutation(
        self, approver_id: str, mutation_type: str, target: str, *, accepts_risk: str | None = None
    ) -> str:
        """Record that ``approver_id`` approves one change to one target.

        If the change cannot be undone, ``accepts_risk`` says what they accept.
        It must be the ``risk_description`` in the rollback declaration.

        Returns the receipt ID to pass as ``operator_decision_receipt`` or
        ``second_approver_receipt``. Like ``create_receipt``, this does not
        authenticate its caller.
        """
        payload: dict[str, Any] = {"approved": True, "mutation_type": mutation_type, "target": target}
        if accepts_risk is not None:
            if not isinstance(accepts_risk, str) or not accepts_risk.strip():
                raise ValueError("accepts_risk must describe the risk")
            payload["accepts_risk"] = accepts_risk
        receipt = self.create_receipt(agent_id=approver_id, action_type="DECISION", payload=payload)
        return self.store_receipt(receipt)

    def verify_distinct_approvers(
        self, first_receipt_id: str, second_receipt_id: str
    ) -> bool:
        """Verify two CRITICAL approval receipts belong to distinct approver identities."""
        try:
            return self.receipt.verify_distinct_approvers(
                first_receipt_id,
                second_receipt_id,
                allowed_action_types=self._DECISION_ACTION_TYPES,
            )
        except (KernelPanic, OSError, ValueError):
            logger.warning(
                "Distinct-approver verification failed for %r / %r; failing closed",
                first_receipt_id,
                second_receipt_id,
                exc_info=True,
            )
            return False

    def check_mutation(
        self,
        mutation_type: str,
        agent_id: str,
        role_id: str,
        target: str,
        context: dict[str, Any] | None = None,
        operator_decision_receipt: str | None = None,
        second_approver_receipt: str | None = None,
        rollback_declaration: dict[str, Any] | None = None,
    ) -> GateResult:
        """Check if a mutation is permitted through the pre-mutation gate.

        This is the primary entry point for all production mutations.
        Every mutation (commit, push, archive, delete, etc.) must pass
        through this method before executing.

        Args:
            mutation_type: Type of mutation (e.g. "commit", "archive_repo").
            agent_id: Agent performing the mutation.
            role_id: Role under which the agent is acting.
            target: Target resource (repo name, file path, etc.).
            context: Additional context for authority check.
            operator_decision_receipt: Bus receipt ID for HIGH/CRITICAL mutations.
            second_approver_receipt: Second approver receipt for CRITICAL mutations.
            rollback_declaration: How to undo the change, or who accepts that it
                cannot be undone. Needed for HIGH/CRITICAL mutations (K9).

        Returns:
            GateResult with permitted flag and reason.
        """
        request = MutationRequest(
            mutation_type=mutation_type,
            agent_id=agent_id,
            role_id=role_id,
            target=target,
            context=context or {},
            operator_decision_receipt=operator_decision_receipt,
            second_approver_receipt=second_approver_receipt,
            rollback_declaration=rollback_declaration,
        )
        return self.mutation_gate.check(request)

    def guard_mutation(
        self,
        mutation_type: str,
        agent_id: str,
        role_id: str,
        target: str,
        action: Callable[[], T],
        context: dict[str, Any] | None = None,
        operator_decision_receipt: str | None = None,
        second_approver_receipt: str | None = None,
        *,
        rollback_declaration: dict[str, Any] | None = None,
        enforce_k11: bool = False,
    ) -> T:
        """Execute a mutation only if the gate permits it.

        HIGH and CRITICAL mutations need a valid `rollback_declaration` (K9).
        One supplied for a lower risk is checked too. When `enforce_k11=True`,
        K11 receipt integrity verification runs after `action()`.

        Raises PermissionError if the gate refuses. Refusals are in the gate log.
        """
        request = MutationRequest(
            mutation_type=mutation_type,
            agent_id=agent_id,
            role_id=role_id,
            target=target,
            context=context or {},
            operator_decision_receipt=operator_decision_receipt,
            second_approver_receipt=second_approver_receipt,
            rollback_declaration=rollback_declaration,
        )
        result = self.mutation_gate.guard(request, action)
        if enforce_k11:
            self.check_receipt_integrity(agent_id)
        return result

    # ── K9-K11 Enforcement ─────────────────────────────────────

    def validate_rollback(self, declaration: dict[str, Any]) -> None:
        """Validate a rollback declaration with K9 enforcement.

        Calls raise_on_rollback_violation() which raises KernelPanic(K9)
        if the declaration fails schema or reversibility validation.

        Args:
            declaration: Rollback declaration dict conforming to
                rollback.schema.json.

        Raises:
            KernelPanic: With invariant=K9 if the declaration is invalid.
        """
        raise_on_rollback_violation(declaration)

    def validate_recovery(self, verification: dict[str, Any]) -> None:
        """Validate a recovery verification record with K10 enforcement.

        Calls raise_on_recovery_violation() which raises KernelPanic(K10)
        if the verification fails schema, root-cause, or operator-approval
        validation.

        Args:
            verification: Recovery verification dict conforming to
                recovery_verifier.schema.json.

        Raises:
            KernelPanic: With invariant=K10 if the verification is invalid.
        """
        raise_on_recovery_violation(verification)

    def check_receipt_integrity(self, agent_id: str) -> dict[str, Any]:
        """Check receipt integrity for an agent with K11 enforcement.

        Loads the agent's receipts from the receipt store and runs
        raise_on_integrity_violation(). Sequence gaps (K4), hash-chain
        breaks (K1) and invalid signatures (K3) raise KernelPanic;
        timestamp-only anomalies are reported as warnings in the report.

        Args:
            agent_id: ID of the agent whose receipts are being checked.

        Returns:
            Monitor report dict (if no KernelPanic was raised).

        Raises:
            KernelPanic: With invariant=K11 if sequence gaps, hash-chain
                breaks or invalid signatures are detected.
        """
        safe_id = require_safe_id(agent_id, "agent_id")
        receipt_file = (self.receipt.receipts_dir / f"{safe_id}.jsonl").resolve()
        if self.receipt.receipts_dir.resolve() not in receipt_file.parents:
            raise ValueError(f"Unsafe receipt path resolved for agent_id={agent_id!r}")
        if not receipt_file.exists():
            return {
                "agent_id": agent_id,
                "check_results": {
                    "sequence_check": {"passed": True, "gaps": []},
                    "hash_chain_check": {
                        "passed": True,
                        "chains_verified": 0,
                        "broken_links": [],
                    },
                    "timestamp_check": {
                        "passed": True,
                        "anomalies": [],
                    },
                },
                "panic_triggered": False,
                "panic_details": None,
                "receipt": {"receipt_hash": ""},
            }

        # Read once, so every check below is about the same receipts.
        stored_receipts = self.receipt.list_for_agent(agent_id)
        receipts = [
            # Stored receipts have no receipt_hash field. The monitor needs it
            # to verify the chain.
            {**asdict(stored), "receipt_hash": stored.compute_hash()}
            for stored in stored_receipts
        ]

        # Adjust for 1-based sequence IDs: SequenceEngine starts at 1,
        # but the integrity monitor's check_sequence expects 0-based.
        # If the first receipt has sequence_id=1, shift all by -1.
        if receipts and receipts[0].get("sequence_id") == 1:
            for r in receipts:
                r["sequence_id"] = r.get("sequence_id", 0) - 1

        # Check the stored receipts themselves, not the adjusted copies above.
        invalid_signatures = [
            {
                "receipt_id": stored.receipt_id,
                "receipt_sequence": stored.sequence_id,
                "expected_signer": stored.agent_id,
                "failure_reason": "signature does not match the receipt",
            }
            for stored in stored_receipts
            if not self.receipt.validate(stored)
        ]
        return raise_on_integrity_violation(receipts, agent_id, invalid_signatures)

    def validate_doctrine_amendment(self, amendment: dict[str, Any]) -> None:
        """Validate a doctrine amendment with D7 enforcement.

        Wraps DoctrineEngine.assert_invariant_change_gated() to enforce
        D7 (DOCTRINE_AMENDMENT): no invariant or doctrine amendment may
        take effect without operator approval, evidence, and a recorded
        receipt. Ungated amendments raise KernelPanic.

        Args:
            amendment: A doctrine amendment record dict conforming to
                doctrine_amendment.schema.json. Must have
                authority.operator_approval=True, a non-empty approver_id,
                at least one evidence reference, and a receipt with
                receipt_hash.

        Raises:
            KernelPanic: With invariant=K8 (DOCTRINE) if the amendment
                is ungated or missing required fields.
        """
        self.doctrine.assert_invariant_change_gated(amendment)
