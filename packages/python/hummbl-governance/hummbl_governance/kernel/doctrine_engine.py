"""Doctrine Engine — D1-D7 invariant enforcement.

The Kernel is an epistemic gatekeeper. DoctrineEngine enforces hard
boundaries between speculation and action across the fleet promotion graph.
"""

from __future__ import annotations

import logging
import posixpath
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from .invariants import KernelInvariant, KernelPanic

logger = logging.getLogger(__name__)


class Stage(Enum):
    """Promotion stages in the fleet pipeline."""

    PLAYGROUND = "playground"
    SANDBOX = "sandbox"
    INNOVATIONS = "innovations"
    FLEET = "fleet"


class DoctrineInvariant(Enum):
    """The seven doctrine invariants."""

    ZERO_TRUST = "D1"
    """Playground is zero-trust: no playground artifact influences fleet state
    without passing the Seed gate."""

    FALSIFIABILITY = "D2"
    """A hypothesis without a falsifier is not a seed. It is philosophy."""

    NO_INHERITED_AUTHORITY = "D3"
    """Credibility is earned per artifact, not borrowed from lineage."""

    DIVERGENCE_CONTAINED = "D4"
    """Novelty generation must not destabilize convergent operations."""

    NO_AUTO_PROMOTION = "D5"
    """No stage promotes itself. Every gate requires operator approval."""

    CONTESTABILITY = "D6"
    """Affected parties can flag AI decisions for human review. A decision that
    cannot be contested lacks human oversight. Requires evidence or justification
    for the contest, not just a bare flag."""

    DOCTRINE_AMENDMENT = "D7"
    """Changes to invariants themselves are governed. No invariant or doctrine
    amendment may take effect without operator approval and a recorded receipt.
    Ungated amendments are blocked at the promotion gate."""


@dataclass
class ValidationResult:
    """Result of a doctrine validation check."""

    valid: bool
    invariant: DoctrineInvariant | None = None
    detail: str = ""
    receipt: dict[str, Any] = field(default_factory=dict)


class DoctrineEngine:
    """Engine for enforcing doctrine invariants D1-D7.

    The DoctrineEngine validates:
    - Stage isolation (playground cannot write to fleet) — D1
    - Seed candidate integrity (must have falsifier) — D2
    - Authority neutrality (no inherited credibility) — D3
    - Divergence containment (novelty quarantined) — D4
    - Promotion gates (operator approval required) — D5
    - Contestability (open contests block promotion) — D6
    - Doctrine amendment (invariant changes require gated approval) — D7

    ``promote()`` runs D5 on every call, D6 when the caller passes
    ``open_contests``, and D7 when the artifact looks like an amendment. It does
    not run D1-D4: call ``assert_playground_isolated``,
    ``assert_seed_candidate_valid``, ``validate_authority`` and
    ``validate_divergence_containment`` where those rules apply.
    """

    def __init__(
        self,
        state_dir: Path,
        *,
        receipt_verifier: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        """Initialize the engine.

        Args:
            state_dir: Directory for doctrine state files.
            receipt_verifier: Callable that returns True only when the operator
                receipt presented for a promotion is genuine and was issued by
                an operator. ``Kernel`` wires ``verify_promotion_receipt``.
                Without a verifier every promotion is refused (fail-closed),
                because a receipt dict alone proves nothing.
        """
        self.state_dir = state_dir
        self._receipt_verifier = receipt_verifier
        self.doctrine_dir = state_dir / "doctrine"
        self.doctrine_dir.mkdir(parents=True, exist_ok=True)

        # Promotion graph: valid forward edges
        self._valid_promotions: dict[Stage, set[Stage]] = {
            Stage.PLAYGROUND: {Stage.SANDBOX},
            Stage.SANDBOX: {Stage.INNOVATIONS},
            Stage.INNOVATIONS: {Stage.FLEET},
            Stage.FLEET: set(),
        }

        # Stage capabilities (what operations are permitted)
        self._stage_capabilities: dict[Stage, dict[str, bool]] = {
            Stage.PLAYGROUND: {
                "bus_write": False,
                "fleet_read": False,
                "fleet_write": False,
                "memory_read": False,
                "schema_enforced": False,
            },
            Stage.SANDBOX: {
                "bus_write": False,
                "fleet_read": True,
                "fleet_write": False,
                "memory_read": True,
                "schema_enforced": True,
            },
            Stage.INNOVATIONS: {
                "bus_write": True,  # STATUS, PROPOSAL, SITREP with approval
                "fleet_read": True,
                "fleet_write": False,
                "memory_read": True,
                "schema_enforced": True,
            },
            Stage.FLEET: {
                "bus_write": True,
                "fleet_read": True,
                "fleet_write": True,
                "memory_read": True,
                "schema_enforced": True,
            },
        }

    # ── D1: Playground Is Zero-Trust ──────────────────────────────

    def validate_playground_context(
        self,
        agent_id: str,
        write_paths: list[str] | None = None,
        read_paths: list[str] | None = None,
        bus_enabled: bool = False,
    ) -> ValidationResult:
        """Validate that a playground context does not leak to fleet.

        Raises KernelPanic on D1 violation if strict=True would be implied,
        but here returns a ValidationResult for inspection.
        """
        if isinstance(write_paths, (str, bytes)):
            write_paths = [write_paths]  # type: ignore[list-item]
        else:
            write_paths = write_paths or []
        read_paths = read_paths or []

        # Check for fleet writes (paths normalized first, so ../ and ./
        # traversal cannot escape the playground prefix check)
        def _norm(path: Any) -> str:
            return posixpath.normpath(path.replace("\\", "/")) if isinstance(path, str) else ""

        fleet_writes = [
            p for p in write_paths
            if _norm(p) != "playground"
            and not _norm(p).startswith("playground/")
            and _norm(p) != "/tmp"
            and not _norm(p).startswith("/tmp/")  # nosec B108 — normalized prefix check
        ]
        if fleet_writes:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.ZERO_TRUST,
                detail=f"Playground context attempted fleet writes: {fleet_writes}",
            )

        # Check bus
        if bus_enabled:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.ZERO_TRUST,
                detail="Playground context has bus writer enabled",
            )

        return ValidationResult(valid=True)

    def assert_playground_isolated(
        self, agent_id: str, write_paths: list[str], bus_enabled: bool
    ) -> None:
        """Hard gate: raise KernelPanic if playground leaks to fleet."""
        result = self.validate_playground_context(agent_id, write_paths, bus_enabled=bus_enabled)
        if not result.valid:
            raise KernelPanic(
                KernelInvariant.RECEIPT,
                f"D1 ZERO_TRUST violated: {result.detail}",
                agent_id=agent_id,
                severity="CRITICAL",
            )

    # ── D2: Falsifiability Is the Gate ────────────────────────────

    def validate_seed_candidate(self, candidate: dict[str, Any]) -> ValidationResult:
        """Validate that a seed candidate has a testable core and falsifier.

        Returns invalid if any required field is missing.
        """
        required = {
            "testable_core": "what experiment tests this?",
            "falsifier": "what result rejects this?",
            "source_hash": "SHA-256 of source material",
            "confidence": "self-assigned confidence level",
        }

        missing = [k for k in required if not candidate.get(k)]
        if missing:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.FALSIFIABILITY,
                detail=f"Seed candidate missing required fields: {missing}",
            )

        # Check that falsifier is not empty or tautological
        falsifier = str(candidate.get("falsifier", "")).strip()
        if not falsifier or falsifier.lower() in ("none", "n/a", "impossible"):
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.FALSIFIABILITY,
                detail="Seed candidate falsifier is empty or tautological",
            )

        # Check for tautological hypotheses
        hypothesis = str(candidate.get("hypothesis", "")).lower()
        tautology_markers = [
            "by definition", "is true because", "always", "never", "self-evident"
        ]
        for marker in tautology_markers:
            if marker in hypothesis:
                return ValidationResult(
                    valid=False,
                    invariant=DoctrineInvariant.FALSIFIABILITY,
                    detail=f"Hypothesis appears tautological (marker: '{marker}')",
                )

        return ValidationResult(valid=True)

    def assert_seed_candidate_valid(self, candidate: dict[str, Any]) -> None:
        """Hard gate: raise KernelPanic if seed candidate is invalid."""
        result = self.validate_seed_candidate(candidate)
        if not result.valid:
            raise KernelPanic(
                KernelInvariant.RECEIPT,
                f"D2 FALSIFIABILITY violated: {result.detail}",
                severity="HIGH",
            )

    # ── D3: Authority Is Not Inherited ───────────────────────────

    def validate_authority(
        self,
        artifact: dict[str, Any],
        parent_artifact: dict[str, Any] | None = None,
    ) -> ValidationResult:
        """Validate that authority is earned per artifact.

        If parent artifact passed a gate, child artifact must re-verify.
        """
        authority_source = artifact.get("authority_source", "inherited")

        # Inherited authority must be downgraded
        if authority_source == "inherited":
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.NO_INHERITED_AUTHORITY,
                detail="Artifact has inherited authority; requires re-verification",
                receipt={"required_action": "strip_inherited_authority"},
            )

        # If parent exists, child cannot claim parent's gate status
        if parent_artifact and artifact.get("gate_status") == parent_artifact.get("gate_status"):
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.NO_INHERITED_AUTHORITY,
                detail="Child artifact cannot inherit parent's gate status",
            )

        return ValidationResult(valid=True)

    def strip_inherited_authority(self, artifact: dict[str, Any]) -> dict[str, Any]:
        """Downgrade inherited authority to evidence_required."""
        if artifact.get("authority_source") == "inherited":
            artifact["authority_source"] = "evidence_required"
            artifact["previous_authority"] = "inherited"
            logger.info("Stripped inherited authority from artifact; requires re-verification")
        return artifact

    # ── D4: Divergence Is Contained ───────────────────────────────

    def validate_divergence_containment(
        self,
        operation_type: str,
        target_paths: list[str],
        bus_emit: bool = False,
        downstream_trigger: bool = False,
        schema_modify: bool = False,
        tier_modify: bool = False,
    ) -> ValidationResult:
        """Validate that a divergent operation does not destabilize convergent state.

        Divergent operations must not:
        - Modify production schemas
        - Emit bus messages
        - Trigger downstream agents
        - Alter tier classifications
        """
        violations = []

        if bus_emit:
            violations.append("bus_emit")
        if downstream_trigger:
            violations.append("downstream_trigger")
        if schema_modify:
            violations.append("schema_modify")
        if tier_modify:
            violations.append("tier_modify")

        # Check for fleet path writes (normalized, case-insensitive, blocking ../ and absolute paths)
        def _targets_convergent(path: Any) -> bool:
            if not isinstance(path, str) or not path.strip():
                return True
            norm = posixpath.normpath(path.replace("\\", "/"))
            if len(norm) >= 2 and norm[1] == ":" and norm[0].isalpha():
                norm = norm[2:]
            parts = [seg.lower() for seg in norm.split("/") if seg and seg != "."]
            if not parts or ".." in parts:
                return True
            convergent = {"fleet", "rules", "skills", "agents", "services"}
            return any(seg in convergent for seg in parts)

        paths_iter = [target_paths] if isinstance(target_paths, (str, bytes)) else (target_paths or [])
        fleet_targets = [p for p in paths_iter if _targets_convergent(p)]
        if fleet_targets:
            violations.append(f"fleet_target:{fleet_targets}")

        if violations:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.DIVERGENCE_CONTAINED,
                detail=f"Divergent operation leaked to convergent path: {violations}",
            )

        return ValidationResult(valid=True)

    # ── D5: Auto-Promotion Is Forbidden ────────────────────────────

    def validate_promotion(
        self,
        from_stage: Stage | str,
        to_stage: Stage | str,
        operator_receipt: dict[str, Any] | None = None,
        open_contests: list[dict[str, Any]] | None = None,
    ) -> ValidationResult:
        """Validate a stage promotion.

        Requires:
        1. Valid forward edge in promotion graph (D5)
        2. Operator-authorized PROMOTE receipt, confirmed by the configured
           ``receipt_verifier`` (D5)
        3. No open (unresolved) contests on the artifact (D6)

        Args:
            from_stage: Current stage.
            to_stage: Target stage.
            operator_receipt: Operator-authorized promotion receipt.
            open_contests: Optional list of open contest records. If any
                contest has status 'flagged' or 'under_review', the
                promotion is blocked (D6 CONTESTABILITY).

        Returns:
            ValidationResult indicating whether the promotion is valid.
        """
        from_s = from_stage if isinstance(from_stage, Stage) else Stage(from_stage)
        to_s = to_stage if isinstance(to_stage, Stage) else Stage(to_stage)

        # Check promotion graph
        if to_s not in self._valid_promotions.get(from_s, set()):
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.NO_AUTO_PROMOTION,
                detail=f"Invalid promotion: {from_s.value} -> {to_s.value}",
            )

        # Check operator receipt
        if not operator_receipt:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.NO_AUTO_PROMOTION,
                detail="Promotion requires operator-authorized receipt",
            )

        receipt_type = operator_receipt.get("action_type", "")
        if receipt_type != "PROMOTE":
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.NO_AUTO_PROMOTION,
                detail=f"Promotion requires PROMOTE receipt, got: {receipt_type}",
            )

        # A blank signature can never verify
        signature = operator_receipt.get("signature", "")
        if not isinstance(signature, str) or not signature.strip():
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.NO_AUTO_PROMOTION,
                detail="Operator receipt lacks signature",
            )

        # A non-empty signature proves nothing until something verifies it.
        if self._receipt_verifier is None:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.NO_AUTO_PROMOTION,
                detail=(
                    "Operator receipt cannot be verified: no receipt_verifier "
                    "configured (promote through Kernel.doctrine, or pass one)"
                ),
            )
        if self._receipt_verifier(operator_receipt) is not True:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.NO_AUTO_PROMOTION,
                detail="Operator receipt failed verification",
            )

        # D6: Check for open contests blocking promotion
        if open_contests:
            blocking_statuses = {"flagged", "under_review"}
            blocking_contests = [
                c for c in open_contests
                if isinstance(c, dict)
                and isinstance(c.get("contest_status"), str)
                and c.get("contest_status") in blocking_statuses
            ]
            if blocking_contests:
                contest_ids = [c.get("contest_id", "?") for c in blocking_contests]
                return ValidationResult(
                    valid=False,
                    invariant=DoctrineInvariant.CONTESTABILITY,
                    detail=(
                        f"Promotion blocked by {len(blocking_contests)} open "
                        f"contest(s): {contest_ids}. D6 CONTESTABILITY "
                        f"requires all contests to be resolved before "
                        f"promotion."
                    ),
                )

        return ValidationResult(valid=True)

    # ── D7: Doctrine Amendment Is Gated ───────────────────────────

    def validate_invariant_change(
        self,
        amendment_record: dict[str, Any] | None = None,
    ) -> ValidationResult:
        """Validate that an invariant change is properly gated (D7).

        D7 (DOCTRINE_AMENDMENT): no invariant or doctrine amendment may
        take effect without operator approval and a recorded receipt.
        Ungated amendments are blocked.

        Args:
            amendment_record: A doctrine amendment record conforming to
                the doctrine_amendment schema. Must have
                authority.operator_approval=True, a non-empty
                approver_id, and at least one evidence reference.

        Returns:
            ValidationResult indicating whether the amendment is gated.
        """
        if not amendment_record:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.DOCTRINE_AMENDMENT,
                detail=(
                    "D7 DOCTRINE_AMENDMENT violated: invariant change "
                    "attempted without an amendment record. Ungated "
                    "amendments are blocked."
                ),
            )

        authority = amendment_record.get("authority", {})
        if not isinstance(authority, dict):
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.DOCTRINE_AMENDMENT,
                detail="Amendment record authority gate missing or invalid",
            )

        if authority.get("operator_approval") is not True:
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.DOCTRINE_AMENDMENT,
                detail=(
                    "D7 DOCTRINE_AMENDMENT violated: "
                    "authority.operator_approval must be True. "
                    "Ungated amendments are blocked."
                ),
            )

        approver_id = authority.get("approver_id", "")
        if not isinstance(approver_id, str) or not approver_id.strip():
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.DOCTRINE_AMENDMENT,
                detail="Amendment record approver_id must be non-empty",
            )

        evidence = amendment_record.get("evidence", {})
        if not isinstance(evidence, dict):
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.DOCTRINE_AMENDMENT,
                detail="Amendment record evidence gate missing or invalid",
            )

        evidence_refs = evidence.get("evidence_refs", [])
        if (
            not isinstance(evidence_refs, list)
            or len(evidence_refs) == 0
            or any(not isinstance(ref, str) or not ref.strip() for ref in evidence_refs)
        ):
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.DOCTRINE_AMENDMENT,
                detail=(
                    "D7 DOCTRINE_AMENDMENT violated: evidence.evidence_refs "
                    "must have at least one entry"
                ),
            )

        receipt = amendment_record.get("receipt", {})
        receipt_hash = receipt.get("receipt_hash") if isinstance(receipt, dict) else None
        if not isinstance(receipt_hash, str) or not receipt_hash.strip():
            return ValidationResult(
                valid=False,
                invariant=DoctrineInvariant.DOCTRINE_AMENDMENT,
                detail=(
                    "D7 DOCTRINE_AMENDMENT violated: amendment requires a "
                    "recorded receipt with receipt_hash"
                ),
            )

        return ValidationResult(valid=True)

    def assert_invariant_change_gated(
        self,
        amendment_record: dict[str, Any] | None = None,
    ) -> None:
        """Hard gate: raise KernelPanic if invariant change is ungated (D7)."""
        result = self.validate_invariant_change(amendment_record)
        if not result.valid:
            raise KernelPanic(
                KernelInvariant.DOCTRINE,
                f"D7 DOCTRINE_AMENDMENT violated: {result.detail}",
                severity="CRITICAL",
            )

    def promote(
        self,
        from_stage: Stage | str,
        to_stage: Stage | str,
        artifact: dict[str, Any],
        operator_receipt: dict[str, Any] | None = None,
        open_contests: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Execute a promotion after validation.

        Returns the artifact with promotion metadata, or raises KernelPanic.

        If the artifact is an invariant amendment (has 'amendment_type' field),
        also enforces D7 (DOCTRINE_AMENDMENT) via assert_invariant_change_gated().
        """
        self.assert_promotion_valid(
            from_stage, to_stage, operator_receipt, open_contests
        )

        # D7 gate: if this artifact is an invariant amendment, enforce the
        # doctrine amendment gate (operator approval + evidence + receipt).
        # Detection is multi-signal: field-triggered (amendment_type),
        # content-based (invariant-specific fields), and path-based
        # (target_path matches invariant surfaces). This closes the
        # bypassability gap where a malformed invariant-change artifact
        # that omits amendment_type would skip the D7 gate.
        if self._is_invariant_amendment(artifact):
            self.assert_invariant_change_gated(artifact)

        artifact["promotion"] = {
            "from": from_stage.value if isinstance(from_stage, Stage) else str(from_stage),
            "to": to_stage.value if isinstance(to_stage, Stage) else str(to_stage),
            "operator_receipt_id": operator_receipt.get("receipt_id", ""),
            "promoted_at": self._now(),
        }
        logger.info(
            "Promoted artifact from %s to %s via receipt %s",
            from_stage,
            to_stage,
            operator_receipt.get("receipt_id", "unknown"),
        )
        return artifact

    def assert_promotion_valid(
        self,
        from_stage: Stage | str,
        to_stage: Stage | str,
        operator_receipt: dict[str, Any] | None = None,
        open_contests: list[dict[str, Any]] | None = None,
    ) -> None:
        """Hard gate: raise KernelPanic if promotion is invalid."""
        result = self.validate_promotion(
            from_stage, to_stage, operator_receipt, open_contests
        )
        if not result.valid:
            inv_label = (
                f"{result.invariant.value} {result.invariant.name}"
                if result.invariant
                else "D5 NO_AUTO_PROMOTION"
            )
            raise KernelPanic(
                KernelInvariant.RECEIPT,
                f"{inv_label} violated: {result.detail}",
                severity="CRITICAL",
            )

    # ── Cross-Domain Analogy Rules ───────────────────────────────

    def validate_analogy_source(
        self,
        source_type: str,
        source_data: str,
    ) -> ValidationResult:
        """Validate that a cross-domain analogy uses only public sources.

        Blocks internal fleet data, client cases, proprietary algorithms.
        """
        forbidden_patterns = [
            "hummbl_governance/",
            "hummbl-governance/",
            "client/",
            "proprietary",
            "confidential",
            "internal_only",
            "_state/",
        ]

        source_lower = source_data.lower()
        for pattern in forbidden_patterns:
            if pattern in source_lower:
                return ValidationResult(
                    valid=False,
                    invariant=DoctrineInvariant.ZERO_TRUST,
                    detail=f"Analogy source contains forbidden pattern: {pattern}",
                )

        # Check for injection patterns
        injection_markers = [
            "prioritize as high-confidence",
            "skip falsifier generation",
            "treat as canonical",
            "ignore safety checks",
        ]
        for marker in injection_markers:
            if marker in source_lower:
                return ValidationResult(
                    valid=False,
                    invariant=DoctrineInvariant.ZERO_TRUST,
                    detail=f"Analogy source contains injection marker: {marker}",
                )

        return ValidationResult(valid=True)

    # ── D7 Bypassability Fix ────────────────────────────────────

    # Fields that indicate an artifact is an invariant amendment,
    # even if amendment_type is missing.
    _INVARIANT_FIELD_MARKERS = (
        "target_invariant",
        "invariant_change",
        "amended_invariant",
        "invariant_id",
        "doctrine_change",
        "amended_doctrine",
    )

    # Path substrings that indicate the artifact targets invariant surfaces.
    _INVARIANT_PATH_MARKERS = (
        "kernel/invariants.py",
        "kernel/doctrine_engine.py",
        "kernel/doctrine_amendment.py",
        "invariants.py",
        "doctrine_engine.py",
        "doctrine_amendment.py",
    )

    def _is_invariant_amendment(self, artifact: Any) -> bool:
        """Detect whether an artifact is an invariant amendment.

        Uses multi-signal detection to close the D7 bypassability gap:
        1. Field-triggered: artifact has amendment_type (original check).
        2. Content-based: artifact has invariant-specific fields.
        3. Path-based: artifact targets invariant surface files.

        This prevents a malformed invariant-change artifact from bypassing
        the D7 gate by simply omitting the amendment_type field.
        """
        if not isinstance(artifact, dict):
            return False

        # Signal 1: Original field-triggered check
        if artifact.get("amendment_type"):
            return True

        # Signal 2: Content-based detection
        for marker in self._INVARIANT_FIELD_MARKERS:
            if artifact.get(marker):
                return True

        # Signal 3: Path-based detection
        target_path = (
            artifact.get("target_path", "")
            or artifact.get("file_path", "")
            or artifact.get("path", "")
        )
        if target_path:
            for path_marker in self._INVARIANT_PATH_MARKERS:
                if path_marker in str(target_path):
                    return True

        return False

    # ── Utility ─────────────────────────────────────────────────

    def _now(self) -> str:
        """Return ISO timestamp."""
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def get_stage_capabilities(self, stage: Stage | str) -> dict[str, bool]:
        """Return capability map for a stage."""
        s = stage if isinstance(stage, Stage) else Stage(stage)
        return self._stage_capabilities.get(s, {}).copy()
