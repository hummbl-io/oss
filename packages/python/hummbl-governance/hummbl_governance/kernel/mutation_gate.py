# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Pre-Mutation Gate — intercepts mutations before execution.

Wires the authority engine and approval system into a single gate that
every mutation must pass through. Classifies mutations by risk level,
enforces authority checks, requires operator DECISION receipts for HIGH
actions, and logs every exercise.

This closes gap-1 (#406): the authority engine had zero production call
sites. This module provides the call site.

Mutation classification:
    LOW      — read-only, bus post, receipt creation
    MEDIUM   — commit, PR creation, file write within scope
    HIGH     — archive, delete, force-push, secret rotation, branch protection change
    CRITICAL — org-level change, key rotation, production deploy

Enforcement:
    LOW      — logged, no authority check required
    MEDIUM   — authority check + logged
    HIGH     — authority check + operator DECISION receipt + rollback declaration + logged
    CRITICAL — as HIGH + two-person rule
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

from hummbl_governance.kernel.auth_provider import AuthProvider
from hummbl_governance.kernel.authority_engine import AuthorityCheck
from hummbl_governance.kernel.rollback import Reversibility, validate_rollback_declaration
from hummbl_governance.schema_validator import ValidationError

T = TypeVar("T")


class MutationLevel:
    """Mutation risk levels (mirrors RiskLevel from _types but independent)."""
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


# Mutation type → risk level mapping
_MUTATION_RISK_MAP: dict[str, str] = {
    # LOW — no authority check required
    "bus_post": MutationLevel.LOW,
    "receipt_create": MutationLevel.LOW,
    "file_read": MutationLevel.LOW,
    "status_update": MutationLevel.LOW,
    # MEDIUM — authority check required
    "commit": MutationLevel.MEDIUM,
    "pr_create": MutationLevel.MEDIUM,
    "pr_review": MutationLevel.MEDIUM,
    "file_write": MutationLevel.MEDIUM,
    "branch_create": MutationLevel.MEDIUM,
    "issue_create": MutationLevel.MEDIUM,
    "issue_comment": MutationLevel.MEDIUM,
    # HIGH — authority check + operator DECISION receipt
    "pr_merge": MutationLevel.HIGH,
    "archive_repo": MutationLevel.HIGH,
    "delete_file": MutationLevel.HIGH,
    "delete_branch": MutationLevel.HIGH,
    "force_push": MutationLevel.HIGH,
    "branch_protection_change": MutationLevel.HIGH,
    "secret_rotation": MutationLevel.HIGH,
    "kill_switch_activate": MutationLevel.HIGH,
    # CRITICAL — authority check + operator DECISION + two-person
    "org_change": MutationLevel.CRITICAL,
    "key_rotation": MutationLevel.CRITICAL,
    "production_deploy": MutationLevel.CRITICAL,
    "doctrine_amendment": MutationLevel.CRITICAL,
}


@dataclass
class MutationRequest:
    """A request to perform a mutation."""

    mutation_type: str
    agent_id: str
    role_id: str
    target: str  # repo, file path, or resource identifier
    context: dict[str, Any] = field(default_factory=dict)
    operator_decision_receipt: str | None = None  # bus receipt ID for HIGH/CRITICAL
    second_approver_receipt: str | None = None  # for CRITICAL two-person rule
    rollback_declaration: dict[str, Any] | None = None  # K9, for HIGH/CRITICAL


@dataclass
class GateResult:
    """Result of a pre-mutation gate check."""

    permitted: bool
    risk_level: str
    reason: str
    authority_check: AuthorityCheck | None = None
    receipt_id: str = ""
    logged: bool = False


class MutationGate:
    """Pre-mutation gate that enforces authority checks before mutations.

    Usage:
        gate = MutationGate(kernel)
        result = gate.check(MutationRequest(
            mutation_type="archive_repo",
            agent_id="devin",
            role_id="primary_agent",
            target="hummbl-governance",
            operator_decision_receipt="bus:2026-08-31T23:00:00Z",
        ))
        if not result.permitted:
            raise PermissionError(f"Mutation blocked: {result.reason}")
        # proceed with mutation
    """

    def __init__(
        self,
        kernel: Any,
        *,
        receipt_verifier: Callable[[str], bool] | None = None,
        distinct_approver_verifier: Callable[[str, str], bool] | None = None,
        auth_provider: AuthProvider | None = None,
        receipt_issuer: Callable[[str], str | None] | None = None,
    ) -> None:
        """Initialize the gate with a Kernel instance.

        Args:
            kernel: A booted Kernel instance with authority and receipt engines.
            receipt_verifier: Optional callable(receipt_id) -> bool for external
                receipt verification (e.g. against the receipt store or bus).
            distinct_approver_verifier: Optional callable(first_id, second_id) -> bool
                verifying that two CRITICAL approval receipts belong to distinct
                approver identities (two-person rule).
            auth_provider: Optional AuthProvider used to resolve per-agent
                credentials before permitting MEDIUM+ mutations.
            receipt_issuer: Callable(receipt_id) -> who issued it. Without it,
                HIGH and CRITICAL changes are refused. ``Kernel`` supplies it.
        """
        self.kernel = kernel
        self.authority = kernel.authority
        self.gate_log = kernel.state_dir / "mutation_gate.jsonl"
        self._receipt_verifier = receipt_verifier
        self._distinct_approver_verifier = distinct_approver_verifier
        self._auth_provider = auth_provider
        self._receipt_issuer = receipt_issuer

    def classify(self, mutation_type: str) -> str:
        """Classify a mutation type by risk level.

        Args:
            mutation_type: The type of mutation (e.g. "commit", "archive_repo").

        Returns:
            Risk level string: LOW, MEDIUM, HIGH, or CRITICAL.
        """
        if not isinstance(mutation_type, str):
            return MutationLevel.HIGH
        return _MUTATION_RISK_MAP.get(mutation_type, MutationLevel.HIGH)

    def check(self, request: MutationRequest) -> GateResult:
        """Check if a mutation is permitted.

        This is the main entry point. Every mutation in production code must
        pass through this method before executing.

        Args:
            request: The mutation request with agent, role, target, and context.

        Returns:
            GateResult with permitted flag and reason.
        """
        risk_level = self.classify(request.mutation_type)

        # LOW mutations: log and permit, unless they come with a bad declaration
        if risk_level == MutationLevel.LOW:
            problem = self._k9_problem(request, risk_level)
            result = GateResult(
                permitted=not problem,
                risk_level=risk_level,
                reason=problem or "LOW risk mutation — logged without authority check",
            )
            self._log(request, result)
            return result

        # MEDIUM+ mutations with wired AuthProvider: require resolved agent credential
        resolved_cred = None
        if self._auth_provider is not None:
            try:
                resolved_cred = self._auth_provider.resolve(request.agent_id)
            except Exception as exc:  # noqa: BLE001 - any resolution failure must deny
                # A provider that raises (for example, an unreadable GitHub App key
                # file) must still produce a logged denial, not escape check()/guard().
                # Only the exception type is recorded: its message can carry paths
                # or other credential detail.
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason=(
                        f"AuthProvider raised {type(exc).__name__} while resolving "
                        f"credential for agent {request.agent_id!r}"
                    ),
                )
                self._log(request, result)
                return result
            if resolved_cred is None:
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason=(
                        f"AuthProvider failed to resolve credential for agent "
                        f"{request.agent_id!r}"
                    ),
                )
                self._log(request, result)
                return result

        # MEDIUM+ mutations: require authority check
        authority_name = self._mutation_to_authority(request.mutation_type)
        check = self.kernel.exercise_authority(
            agent_id=request.agent_id,
            role_id=request.role_id,
            authority=authority_name,
            context=request.context,
        )

        if not check.permitted:
            result = GateResult(
                permitted=False,
                risk_level=risk_level,
                reason=f"Authority check failed: {check.reason}",
                authority_check=check,
            )
            self._log(request, result)
            return result

        # HIGH mutations: require operator DECISION receipt
        if risk_level == MutationLevel.HIGH:
            if not request.operator_decision_receipt:
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason="HIGH risk mutation requires operator DECISION receipt — none provided",
                    authority_check=check,
                )
                self._log(request, result)
                return result
            # Verify the receipt exists in the bus (simplified: check non-empty)
            if not self._verify_decision_receipt(request.operator_decision_receipt):
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason=f"Operator DECISION receipt not verified: {request.operator_decision_receipt}",
                    authority_check=check,
                )
                self._log(request, result)
                return result

        # CRITICAL mutations: require operator DECISION + two-person rule
        if risk_level == MutationLevel.CRITICAL:
            if not request.operator_decision_receipt:
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason="CRITICAL risk mutation requires operator DECISION receipt — none provided",
                    authority_check=check,
                )
                self._log(request, result)
                return result
            if not request.second_approver_receipt:
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason="CRITICAL risk mutation requires second approver (two-person rule) — none provided",
                    authority_check=check,
                )
                self._log(request, result)
                return result
            if request.operator_decision_receipt == request.second_approver_receipt:
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason="CRITICAL risk mutation requires two distinct approver receipts (two-person rule)",
                    authority_check=check,
                )
                self._log(request, result)
                return result
            if not self._verify_decision_receipt(request.operator_decision_receipt):
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason=f"Operator DECISION receipt not verified: {request.operator_decision_receipt}",
                    authority_check=check,
                )
                self._log(request, result)
                return result
            if not self._verify_decision_receipt(request.second_approver_receipt):
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason=f"Second approver receipt not verified: {request.second_approver_receipt}",
                    authority_check=check,
                )
                self._log(request, result)
                return result
            if self._distinct_approver_verifier is not None and not self._distinct_approver_verifier(
                request.operator_decision_receipt,
                request.second_approver_receipt,
            ):
                result = GateResult(
                    permitted=False,
                    risk_level=risk_level,
                    reason="CRITICAL risk mutation requires two distinct approver identities (two-person rule)",
                    authority_check=check,
                )
                self._log(request, result)
                return result

        # The approvers must be the right people.
        # K9: HIGH and CRITICAL mutations need a way back, or an approver who
        # accepts that there is none.
        problem = self._approver_problem(request, risk_level) or self._k9_problem(
            request, risk_level
        )
        if problem:
            result = GateResult(
                permitted=False,
                risk_level=risk_level,
                reason=problem,
                authority_check=check,
            )
            self._log(request, result)
            return result

        # All checks passed
        result = GateResult(
            permitted=True,
            risk_level=risk_level,
            reason=f"{risk_level} risk mutation permitted — authority verified",
            authority_check=check,
            receipt_id=getattr(check, "_receipt_id", ""),
        )
        self._log(request, result)
        return result

    def guard(
        self,
        request: MutationRequest,
        action: Callable[[], T],
    ) -> T:
        """Execute an action only if the gate permits it.

        This is the convenience wrapper for synchronous mutation paths.

        Args:
            request: The mutation request.
            action: A callable that performs the mutation.

        Returns:
            The result of the action.

        Raises:
            PermissionError: If the gate blocks the mutation.
        """
        result = self.check(request)
        if not result.permitted:
            raise PermissionError(
                f"Mutation gate blocked {request.mutation_type} on {request.target}: {result.reason}"
            )
        return action()

    def _approvers(self, request: MutationRequest) -> list[str | None]:
        """Who issued the approvals. ``check`` has verified the operator's by now."""
        if self._receipt_issuer is None:
            return []
        approvers = [self._receipt_issuer(request.operator_decision_receipt or "")]
        second = request.second_approver_receipt
        if second and self._verify_decision_receipt(second):
            approvers.append(self._receipt_issuer(second))
        return approvers

    def _approver_problem(self, request: MutationRequest, risk_level: str) -> str:
        """Say why these people cannot approve this change, or return ""."""
        if risk_level not in (MutationLevel.HIGH, MutationLevel.CRITICAL):
            return ""
        if self._receipt_issuer is None:
            return f"{risk_level} risk mutation needs a receipt_issuer to check who approved it"
        operator = self._receipt_issuer(request.operator_decision_receipt or "")
        if not self._is_owner(operator):
            return f"{risk_level} risk mutation needs a DECISION receipt from an OWNER, not {operator!r}"
        if request.agent_id in self._approvers(request) and not self._is_owner(request.agent_id):
            return f"{request.agent_id!r} cannot approve its own {risk_level} risk mutation"
        return ""

    def _is_owner(self, agent_id: str | None) -> bool:
        identity = self.kernel.identity.resolve(agent_id) if agent_id else None
        return identity is not None and identity.trust_tier == "OWNER"

    def _k9_problem(self, request: MutationRequest, risk_level: str) -> str:
        """Say why the rollback declaration is not good enough, or return ""."""
        declaration = request.rollback_declaration
        if declaration is None:
            if risk_level in (MutationLevel.HIGH, MutationLevel.CRITICAL):
                return f"{risk_level} risk mutation requires a rollback declaration (K9) — none provided"
            return ""
        try:
            validate_rollback_declaration(declaration)
        except (ValidationError, ValueError) as exc:
            return f"Rollback declaration is invalid (K9): {exc}"
        if declaration["reversibility"] == Reversibility.IRREVERSIBLE.value:
            acceptor = declaration["irreversibility_acceptance"]["acceptor_id"]
            if acceptor.strip().casefold() == str(request.agent_id).strip().casefold():
                return "The requesting agent cannot accept its own irreversible change (K9)"
            if risk_level in (MutationLevel.HIGH, MutationLevel.CRITICAL):
                if acceptor not in self._approvers(request):
                    return f"{acceptor!r} did not approve this, so cannot accept that it is irreversible (K9)"
        return ""

    def _mutation_to_authority(self, mutation_type: str) -> str:
        """Map a mutation type to an authority name for charter lookup.

        The authority name is the mutation_type itself — role charters define
        which authorities each role can exercise.
        """
        return mutation_type

    def _verify_decision_receipt(self, receipt_id: str) -> bool:
        """Verify that a DECISION receipt is structurally valid and verified.

        Fail-closed: requires a configured ``receipt_verifier`` callback.
        Without a verifier, returns ``False`` so forged receipt strings cannot
        bypass HIGH or CRITICAL mutation gates.
        """
        if not isinstance(receipt_id, str):
            return False
        stripped = receipt_id.strip()
        if receipt_id != stripped or len(stripped) < 8 or any(ch.isspace() for ch in stripped):
            return False
        if self._receipt_verifier is None:
            return False
        return bool(self._receipt_verifier(stripped))

    def _log(self, request: MutationRequest, result: GateResult) -> None:
        """Log a gate decision to the append-only log."""
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mutation_type": request.mutation_type,
            "agent_id": request.agent_id,
            "role_id": request.role_id,
            "target": request.target,
            "risk_level": result.risk_level,
            "permitted": result.permitted,
            "reason": result.reason,
            "operator_decision_receipt": request.operator_decision_receipt,
            "second_approver_receipt": request.second_approver_receipt,
            "rollback_declaration": request.rollback_declaration,
        }
        self.gate_log.parent.mkdir(parents=True, exist_ok=True)
        with open(self.gate_log, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        result.logged = True

    def list_decisions(
        self, agent_id: str | None = None, permitted: bool | None = None
    ) -> list[dict[str, Any]]:
        """List gate decisions, optionally filtered.

        Args:
            agent_id: Filter by agent.
            permitted: Filter by permitted/blocked.

        Returns:
            List of decision records.
        """
        if not self.gate_log.exists():
            return []
        decisions = []
        for line in self.gate_log.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            if agent_id is not None and entry.get("agent_id") != agent_id:
                continue
            if permitted is not None and entry.get("permitted") != permitted:
                continue
            decisions.append(entry)
        return decisions


__all__ = [
    "MutationGate",
    "MutationRequest",
    "GateResult",
    "MutationLevel",
]
