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
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

from hummbl_governance.kernel.auth_provider import AuthProvider
from hummbl_governance.kernel.authority_engine import AuthorityCheck
from hummbl_governance.kernel.invariants import KernelPanic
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


class _Refused(Exception):
    """Why a mutation is not permitted."""


class MutationGate:
    """Pre-mutation gate that enforces authority checks before mutations.

    Usage:
        gate = MutationGate(kernel)
        result = gate.check(MutationRequest(
            mutation_type="archive_repo",
            agent_id="devin",
            role_id="primary_agent",
            target="hummbl-governance",
            operator_decision_receipt=approval_id,
            rollback_declaration=declaration,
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
        receipt_reader: Callable[[str], Mapping[str, Any] | None] | None = None,
    ) -> None:
        """Initialize the gate with a Kernel instance.

        Args:
            kernel: A booted Kernel instance with authority and receipt engines.
            receipt_verifier: Optional callable(receipt_id) -> bool for external
                receipt verification (e.g. against the receipt store or bus).
            distinct_approver_verifier: Optional callable(first_id, second_id) -> bool,
                an extra check that two CRITICAL approvals come from different
                people. Two receipts from one agent are always refused.
            auth_provider: Optional AuthProvider used to resolve per-agent
                credentials before permitting MEDIUM+ mutations.
            receipt_reader: Callable(receipt_id) -> the receipt, with who issued
                it in ``agent_id`` and what was approved in ``payload``:
                ``{"approved": True, "mutation_type": ..., "target": ...}``.
                Without it, HIGH and CRITICAL changes are refused. ``Kernel``
                supplies it.
        """
        self.kernel = kernel
        self.authority = kernel.authority
        self.gate_log = kernel.state_dir / "mutation_gate.jsonl"
        self._receipt_verifier = receipt_verifier
        self._distinct_approver_verifier = distinct_approver_verifier
        self._auth_provider = auth_provider
        self._receipt_reader = receipt_reader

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
        pass through this method before executing. Every refusal is logged. An
        unexpected error is a refusal.

        Args:
            request: The mutation request with agent, role, target, and context.

        Returns:
            GateResult with permitted flag and reason.

        Raises:
            KernelPanic: If an invariant is broken, such as an unregistered
                agent (K3). The refusal is logged first.
        """
        result = GateResult(permitted=False, risk_level=self.classify(request.mutation_type), reason="")
        try:
            result.reason = self._permit(request, result)
            result.permitted = True
        except _Refused as refusal:
            result.reason = str(refusal)
        except KernelPanic as panic:
            result.reason = str(panic)
            self._log(request, result)
            raise
        except Exception as exc:  # noqa: BLE001 - a check that fails must deny
            # Only the type: a message can carry paths or credential detail.
            result.reason = f"The check failed with {type(exc).__name__}"
        self._log(request, result)
        return result

    def _permit(self, request: MutationRequest, result: GateResult) -> str:
        """Return why the mutation is permitted, or raise ``_Refused``."""
        risk_level = result.risk_level
        if risk_level != MutationLevel.LOW:
            self._require_credential(request)
            authority = self.kernel.exercise_authority(
                agent_id=request.agent_id,
                role_id=request.role_id,
                authority=self._mutation_to_authority(request.mutation_type),
                context=request.context,
            )
            result.authority_check = authority
            if not authority.permitted:
                raise _Refused(f"Authority check failed: {authority.reason}")
        approvals = self._require_approvals(request, risk_level)
        self._require_way_back(request, risk_level, approvals)
        if risk_level == MutationLevel.LOW:
            return "LOW risk mutation — logged without authority check"
        result.receipt_id = getattr(result.authority_check, "_receipt_id", "")
        return f"{risk_level} risk mutation permitted — authority verified"

    def _require_credential(self, request: MutationRequest) -> None:
        if self._auth_provider is None:
            return
        try:
            credential = self._auth_provider.resolve(request.agent_id)
        except Exception as exc:  # noqa: BLE001 - any resolution failure must deny
            # Only the exception type is recorded: its message can carry paths
            # or other credential detail.
            raise _Refused(
                f"AuthProvider raised {type(exc).__name__} while resolving "
                f"credential for agent {request.agent_id!r}"
            ) from exc
        if credential is None:
            raise _Refused(f"AuthProvider failed to resolve credential for agent {request.agent_id!r}")

    def _require_approvals(self, request: MutationRequest, risk_level: str) -> list[tuple[str, object]]:
        """Return who approved this change and the risk each accepts, or raise ``_Refused``.

        HIGH needs an ``OWNER``. CRITICAL needs a second person too. Below that,
        approvals matter only to someone accepting an irreversible change.
        """
        operator, second = request.operator_decision_receipt, request.second_approver_receipt
        risky = risk_level in (MutationLevel.HIGH, MutationLevel.CRITICAL)
        critical = risk_level == MutationLevel.CRITICAL
        declaration = request.rollback_declaration
        if not risky and not (
            isinstance(declaration, dict)
            and declaration.get("reversibility") == Reversibility.IRREVERSIBLE.value
        ):
            return []
        if risky and not operator:
            raise _Refused(f"{risk_level} risk mutation requires operator DECISION receipt — none provided")
        if critical and not second:
            raise _Refused("CRITICAL risk mutation requires second approver (two-person rule) — none provided")
        if critical and operator == second:
            raise _Refused("CRITICAL risk mutation requires two distinct approver receipts (two-person rule)")

        approvals = [
            self._approval(receipt_id, label, request)
            for receipt_id, label in ((operator, "Operator DECISION"), (second, "Second approver"))
            if receipt_id
        ]
        approvers = [approver for approver, _ in approvals]
        if risky and not self._is_owner(approvers[0]):
            raise _Refused(f"{risk_level} risk mutation needs a DECISION receipt from an OWNER, not {approvers[0]!r}")
        if critical and (
            len(set(approvers)) < 2
            or self._distinct_approver_verifier is not None
            and not self._distinct_approver_verifier(operator or "", second or "")
        ):
            raise _Refused("CRITICAL risk mutation requires two distinct approver identities (two-person rule)")
        if request.agent_id in approvers and not self._is_owner(request.agent_id):
            raise _Refused(f"{request.agent_id!r} cannot approve its own {risk_level} risk mutation")
        return approvals

    def _approval(self, receipt_id: str, label: str, request: MutationRequest) -> tuple[str, object]:
        """Return who approved this change and the risk they accept, or raise ``_Refused``."""
        if not self._verify_decision_receipt(receipt_id):
            raise _Refused(f"{label} receipt not verified: {receipt_id}")
        if self._receipt_reader is None:
            raise _Refused(f"{label} receipt needs a receipt_reader to check who approved what")
        receipt = self._receipt_reader(receipt_id)
        if not isinstance(receipt, Mapping):
            raise _Refused(f"{label} receipt not verified: {receipt_id}")
        issuer = receipt.get("agent_id")
        identity = self.kernel.identity.resolve(issuer) if isinstance(issuer, str) and issuer else None
        if identity is None or identity.trust_tier == "REVOKED":
            raise _Refused(f"{label} receipt is from {issuer!r}, who cannot approve")
        payload = receipt.get("payload")
        if not isinstance(payload, Mapping) or payload.get("approved") is not True:
            raise _Refused(f'{label} receipt does not say "approved": true')
        for name in ("mutation_type", "target"):
            if payload.get(name) != getattr(request, name):
                raise _Refused(f"{label} receipt is for {name} {payload.get(name)!r}, not {getattr(request, name)!r}")
        return issuer, payload.get("accepts_risk")

    def _require_way_back(
        self, request: MutationRequest, risk_level: str, approvals: list[tuple[str, object]]
    ) -> None:
        """Raise ``_Refused`` unless the change can be undone, or an approver accepts it cannot (K9)."""
        declaration = request.rollback_declaration
        if declaration is None:
            if risk_level in (MutationLevel.HIGH, MutationLevel.CRITICAL):
                raise _Refused(f"{risk_level} risk mutation requires a rollback declaration (K9) — none provided")
            return
        try:
            validate_rollback_declaration(declaration)
        except (ValidationError, ValueError) as exc:
            raise _Refused(f"Rollback declaration is invalid (K9): {exc}") from exc
        if declaration["reversibility"] == Reversibility.IRREVERSIBLE.value:
            acceptance = declaration["irreversibility_acceptance"]
            acceptor = acceptance["acceptor_id"]
            if acceptor.strip().casefold() == str(request.agent_id).strip().casefold():
                raise _Refused("The requesting agent cannot accept its own irreversible change (K9)")
            if (acceptor, acceptance["risk_description"]) not in approvals:
                raise _Refused(f"No approval from {acceptor!r} accepts this irreversible risk (K9)")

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

    def _is_owner(self, agent_id: str | None) -> bool:
        identity = self.kernel.identity.resolve(agent_id) if agent_id else None
        return identity is not None and identity.trust_tier == "OWNER"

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
        try:
            line = json.dumps(entry, sort_keys=True)
        except (TypeError, ValueError, RecursionError):
            # A request with values that JSON cannot hold must still be recorded.
            line = json.dumps(
                {k: v if isinstance(v, (str, bool, type(None))) else repr(v) for k, v in entry.items()},
                sort_keys=True,
            )
        self.gate_log.parent.mkdir(parents=True, exist_ok=True)
        with open(self.gate_log, "a", encoding="utf-8") as f:
            f.write(line + "\n")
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
