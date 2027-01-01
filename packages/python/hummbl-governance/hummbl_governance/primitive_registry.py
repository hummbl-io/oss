"""Primitive Registry — runtime-queryable inventory of governance primitives.

Implements organizational pattern O7 (Registry-Based Organization) from the
2026-09-02 assessment. The registry is the authoritative runtime inventory
of all HUMMBL governance primitives, their categories, enforced invariants,
module paths, status, and family codes.

The registry mirrors PRIMITIVES.md in code, making the inventory:
  - Dynamic: queryable at runtime via Python API
  - Versioned: each primitive has a version
  - Discoverable: find primitives by category, invariant, or status
  - Auditable: gap detection (invariants with no enforcing primitive,
    primitives with no enforced invariant)

Usage:
    from hummbl_governance.primitive_registry import PrimitiveRegistry

    reg = PrimitiveRegistry()
    all_primitives = reg.all_primitives()
    k6_enforcers = reg.primitives_for_invariant("K6")
    safety_primitives = reg.primitives_in_category("Safety")
    infra = reg.infrastructure_primitives()

Stdlib-only. Zero third-party dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class PrimitiveStatus(str, Enum):
    """Lifecycle status of a primitive."""

    IMPLEMENTED = "implemented"
    PROPOSED = "proposed"
    CANDIDATE = "candidate"
    NOT_STARTED = "not_started"


class PrimitiveLayer(str, Enum):
    """Organizational layer (O1 Layered Architecture).

    FOUNDATION: Shared base modules (errors, schema_validator, _types) that
        all layers depend on. Not governance primitives themselves.
    AUTHORITY: Primitives that scope what an agent can do.
    CONTAINMENT: Primitives that bound what happens when things go wrong.
    EVIDENCE: Primitives that prove what actually happened.
    INFRASTRUCTURE: Utility primitives that support the above but do not
        directly enforce an invariant.

    Import direction: FOUNDATION ← AUTHORITY ← CONTAINMENT ← EVIDENCE ← INFRASTRUCTURE
    Higher layers may import from lower layers. FOUNDATION is importable by all.
    """

    FOUNDATION = "foundation"
    AUTHORITY = "authority"
    CONTAINMENT = "containment"
    EVIDENCE = "evidence"
    INFRASTRUCTURE = "infrastructure"


@dataclass(frozen=True)
class PrimitiveEntry:
    """A single primitive in the registry."""

    pid: str
    family_code: str
    name: str
    category: str
    module: str
    enforced_invariants: tuple[str, ...] = field(default_factory=tuple)
    status: PrimitiveStatus = PrimitiveStatus.IMPLEMENTED
    layer: PrimitiveLayer = PrimitiveLayer.INFRASTRUCTURE
    version: str = "1.0.0"
    description: str = ""

    @property
    def is_governance_primitive(self) -> bool:
        """True if this primitive enforces at least one invariant."""
        return len(self.enforced_invariants) > 0

    @property
    def is_infrastructure(self) -> bool:
        """True if this primitive is infrastructure (no invariant enforcement)."""
        return len(self.enforced_invariants) == 0


# Family code mapping (O2 Family-Based Catalog)
_FAMILY_CODES: dict[str, str] = {
    "Governance Kernel": "GK",
    "Safety": "SF",
    "Cost & Budget": "CB",
    "Identity & Auth": "IA",
    "Audit & Compliance": "AC",
    "Reasoning & Contract": "RC",
    "Coordination": "CO",
    "Behavior & Health": "BH",
    "Physical AI": "PA",
    "Execution Assurance": "EA",
    "Error Taxonomy": "ET",
    "Governance Ecology": "GE",
    "Cryptography": "CR",
    "Corpus Integration": "CI",
    "Lifecycle Hygiene": "LH",
    "Concept Layer": "CL",
    "Risk Management": "RM",
    # ── Expansion families (ratified 2026-12-07, primitive-expansion-2026-12) ──
    "Ops & SRE": "OS",
    "Governance Meta": "GM",
    "Evidence & Assurance": "EV",
    "Data & Privacy": "DP",
    "Estate & Cross-Cutting": "ES",
    "Economic": "EC",
    "Formal Methods": "FM",
    "Epistemic & Tuple": "EP",
}


def _family_code(category: str) -> str:
    """Get the two-letter family code for a category."""
    return _FAMILY_CODES.get(category, "XX")


def _fc(code: str, num: int) -> str:
    """Generate a family-code identifier (e.g., 'SF-1')."""
    return f"{code}-{num}"


# The canonical primitive inventory.
# This mirrors PRIMITIVES.md and is the authoritative runtime source.
# When PRIMITIVES.md is updated, this registry must be updated too.
_PRIMITIVES: list[PrimitiveEntry] = [
    # ── Safety (SF) ──────────────────────────────────────────────
    PrimitiveEntry("P1", _fc("SF", 1), "KillSwitch", "Safety", "kill_switch",
        enforced_invariants=("K12",), layer=PrimitiveLayer.CONTAINMENT,
        description="Emergency halt system with 4 graduated modes"),
    PrimitiveEntry("P2", _fc("SF", 2), "CircuitBreaker", "Safety", "circuit_breaker",
        enforced_invariants=("K12",), layer=PrimitiveLayer.CONTAINMENT,
        description="Automatic failure detection and recovery across 3 states"),
    PrimitiveEntry("P3", _fc("SF", 3), "OutputValidator", "Safety", "output_validator",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Rule-based content validation (PII, injection, blocklists)"),
    PrimitiveEntry("P4", _fc("SF", 4), "CapabilityFence", "Safety", "capability_fence",
        enforced_invariants=("K6",), layer=PrimitiveLayer.CONTAINMENT,
        description="Soft sandbox enforcing capability boundaries per agent role"),

    # ── Cost & Budget (CB) ───────────────────────────────────────
    PrimitiveEntry("P5", _fc("CB", 1), "CostGovernor", "Cost & Budget", "cost_governor",
        enforced_invariants=("K6",), layer=PrimitiveLayer.CONTAINMENT,
        description="Budget tracking with soft/hard caps and ALLOW/WARN/DENY"),

    # ── Identity & Auth (IA) ─────────────────────────────────────
    PrimitiveEntry("P6", _fc("IA", 1), "IdentityRegistry", "Identity & Auth", "identity",
        enforced_invariants=("K3",), layer=PrimitiveLayer.AUTHORITY,
        description="Agent registry with configurable aliases, trust tiers"),
    PrimitiveEntry("P7", _fc("IA", 2), "DelegationTokens", "Identity & Auth", "delegation",
        enforced_invariants=("K6",), layer=PrimitiveLayer.AUTHORITY,
        description="HMAC-SHA256 or Ed25519 signed capability tokens"),
    PrimitiveEntry("P34", _fc("IA", 3), "AuthoritySweeper", "Identity & Auth", "kernel.authority_sweeper",
        enforced_invariants=("K6",), layer=PrimitiveLayer.AUTHORITY,
        description="Sweep validation for expired authority grants"),
    PrimitiveEntry("P36", _fc("IA", 4), "TrustAdjuster", "Identity & Auth", "kernel.trust_adjuster",
        enforced_invariants=("K3",), layer=PrimitiveLayer.AUTHORITY,
        description="Evidence-backed trust-tier reductions"),
    PrimitiveEntry("P48", _fc("IA", 5), "DelegationContext", "Identity & Auth", "delegation_context",
        enforced_invariants=("K6",), layer=PrimitiveLayer.AUTHORITY,
        description="Immutable delegation context with depth and scope attenuation"),

    # ── Audit & Compliance (AC) ──────────────────────────────────
    PrimitiveEntry("P8", _fc("AC", 1), "AuditLog", "Audit & Compliance", "audit_log",
        enforced_invariants=("K1",), layer=PrimitiveLayer.EVIDENCE,
        description="Append-only JSONL governance audit log"),
    PrimitiveEntry("P9", _fc("AC", 2), "ComplianceMapper", "Audit & Compliance", "compliance_mapper",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Map governance traces to SOC2, GDPR, NIST AI RMF, ISO controls"),
    PrimitiveEntry("P10", _fc("AC", 3), "StrideMapper", "Audit & Compliance", "stride_mapper",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Map agent interactions to STRIDE threat categories"),
    PrimitiveEntry("P51", _fc("AC", 4), "TransitionReceipt", "Audit & Compliance", "transition_receipt",
        enforced_invariants=("K1",), layer=PrimitiveLayer.EVIDENCE,
        description="Transition receipts for governed agent/tool execution"),
    PrimitiveEntry("P52", _fc("AC", 5), "ToolAudit", "Audit & Compliance", "tool_audit",
        enforced_invariants=("K1",), layer=PrimitiveLayer.EVIDENCE,
        description="Tool-call audit hook for AI agent integrations"),

    # ── Reasoning & Contract (RC) ────────────────────────────────
    PrimitiveEntry("P11", _fc("RC", 1), "ReasoningEngine", "Reasoning & Contract", "reasoning",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Structured governance reasoning with Base120 mental models"),
    PrimitiveEntry("P12", _fc("RC", 2), "ContractNet", "Reasoning & Contract", "contract_net",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Market-based task allocation protocol (Smith 1980)"),
    PrimitiveEntry("P13", _fc("RC", 3), "SchemaValidator", "Reasoning & Contract", "schema_validator",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Stdlib-only JSON Schema validator (Draft 2020-12 subset)"),
    PrimitiveEntry("P45", _fc("RC", 4), "ContractEnforcement", "Reasoning & Contract", "contract_enforcement",
        enforced_invariants=("K6",), layer=PrimitiveLayer.AUTHORITY,
        description="Cross-repo contract enforcement layer"),
    PrimitiveEntry("P46", _fc("RC", 5), "CrossRepoContract", "Reasoning & Contract", "cross_repo_contract",
        enforced_invariants=("K6",), layer=PrimitiveLayer.AUTHORITY,
        description="Cross-repository contract validation standard (v0.1)"),

    # ── Coordination (CO) ────────────────────────────────────────
    PrimitiveEntry("P14", _fc("CO", 1), "CoordinationBus", "Coordination", "coordination_bus",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Append-only TSV message bus with file locking and HMAC helpers"),
    PrimitiveEntry("P15", _fc("CO", 2), "LamportClock", "Coordination", "lamport_clock",
        enforced_invariants=("K4",), layer=PrimitiveLayer.EVIDENCE,
        description="Hardened logical clock for causal ordering"),
    PrimitiveEntry("P16", _fc("CO", 3), "ConvergenceGuard", "Coordination", "convergence_guard",
        enforced_invariants=("K13",), layer=PrimitiveLayer.CONTAINMENT,
        description="Detect instrumental convergence patterns in agent behavior"),

    # ── Behavior & Health (BH) ───────────────────────────────────
    PrimitiveEntry("P17", _fc("BH", 1), "RewardMonitor", "Behavior & Health", "reward_monitor",
        enforced_invariants=("D4",), layer=PrimitiveLayer.CONTAINMENT,
        description="Behavioral drift and reward gaming detector"),
    PrimitiveEntry("P18", _fc("BH", 2), "HealthProbe", "Behavior & Health", "health_probe",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Composable health probe framework with latency tracking"),
    PrimitiveEntry("P19", _fc("BH", 3), "Lifecycle", "Behavior & Health", "lifecycle",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="NIST AI RMF orchestrator composing kill switch, circuit breaker, etc."),

    # ── Physical AI (PA) ─────────────────────────────────────────
    PrimitiveEntry("P20", _fc("PA", 1), "PhysicalGovernor", "Physical AI", "physical_governor",
        enforced_invariants=("K14",), layer=PrimitiveLayer.CONTAINMENT,
        description="Kinematic constraints and pHRI safety modes for physical-AI"),

    # ── Execution Assurance (EA) ─────────────────────────────────
    PrimitiveEntry("P21", _fc("EA", 1), "EAL", "Execution Assurance", "eal",
        layer=PrimitiveLayer.EVIDENCE,
        description="Execution Assurance Layer — Arbiter-verified code quality"),
    PrimitiveEntry("P50", _fc("EA", 2), "MerkleAnchor", "Execution Assurance", "primitives.merkle_anchor",
        enforced_invariants=("K11",), layer=PrimitiveLayer.EVIDENCE,
        description="CT-style Merkle anchoring with signed tree heads"),

    # ── Error Taxonomy (ET) ──────────────────────────────────────
    PrimitiveEntry("P22", _fc("ET", 1), "Errors", "Error Taxonomy", "errors",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="HummblError, FailureMode, and fm_to_errors() — typed error taxonomy"),
    PrimitiveEntry("P23", _fc("ET", 2), "FailureModes", "Error Taxonomy", "failure_modes",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Structured failure mode catalog with classification"),
    PrimitiveEntry("P24", _fc("ET", 3), "EvolutionLineage", "Error Taxonomy", "evolution_lineage",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="In-memory lineage tracking for eAI variants with drift detection"),

    # ── Governance Kernel (GK) ───────────────────────────────────
    PrimitiveEntry("P25", _fc("GK", 1), "AdmissionControl", "Governance Kernel", "kernel.admission_control",
        enforced_invariants=("D5",), layer=PrimitiveLayer.AUTHORITY,
        description="Bounded admission-control for governed permission of state transitions"),
    PrimitiveEntry("P26", _fc("GK", 2), "ReceiptEngine", "Governance Kernel", "kernel.receipt_engine",
        enforced_invariants=("K1",), layer=PrimitiveLayer.EVIDENCE,
        description="SHA-256 hash-chained receipts with agent-scoped storage"),
    PrimitiveEntry("P27", _fc("GK", 3), "CanonRegistry", "Governance Kernel", "kernel.canon_registry",
        enforced_invariants=("D5",), layer=PrimitiveLayer.AUTHORITY,
        description="Governs promotion from draft to canonical status (6 levels)"),
    PrimitiveEntry("P28", _fc("GK", 4), "Rollback", "Governance Kernel", "kernel.rollback",
        enforced_invariants=("K9",), layer=PrimitiveLayer.CONTAINMENT,
        description="Enforces reversibility: every governed action declares a rollback path"),
    PrimitiveEntry("P29", _fc("GK", 5), "RecoveryVerifier", "Governance Kernel", "kernel.recovery_verifier",
        enforced_invariants=("K10",), layer=PrimitiveLayer.CONTAINMENT,
        description="Checks a recovery record for root cause, evidence and operator approval"),
    PrimitiveEntry("P30", _fc("GK", 6), "ReceiptIntegrityMonitor", "Governance Kernel", "kernel.receipt_integrity_monitor",
        enforced_invariants=("K11",), layer=PrimitiveLayer.EVIDENCE,
        description="Detects receipt sequence gaps, hash chain breaks, out-of-order timestamps"),
    PrimitiveEntry("P31", _fc("GK", 7), "Contestability", "Governance Kernel", "kernel.contestability",
        enforced_invariants=("D6",), layer=PrimitiveLayer.AUTHORITY,
        description="Allows affected parties to flag AI-mediated decisions for human review"),
    PrimitiveEntry("P38", _fc("GK", 8), "DoctrineAmendment", "Governance Kernel", "kernel.doctrine_amendment",
        enforced_invariants=("D7",), layer=PrimitiveLayer.AUTHORITY,
        description="Governs changes to invariants themselves"),
    PrimitiveEntry("P40", _fc("GK", 9), "DraftSweeper", "Governance Kernel", "unbuilt",
        enforced_invariants=("D5",), status=PrimitiveStatus.NOT_STARTED, layer=PrimitiveLayer.AUTHORITY,
        description="Tracks draft age and flags drafts exceeding max age for review [phantom: kernel.draft_sweeper does not exist]"),

    # ── Governance Ecology (GE) ──────────────────────────────────
    PrimitiveEntry("P37", _fc("GE", 1), "ApprovalManager", "Governance Ecology", "approval",
        enforced_invariants=("D6",), layer=PrimitiveLayer.AUTHORITY,
        description="Human-in-the-loop approval gate with risk tiers"),
    PrimitiveEntry("P32", _fc("GE", 2), "DisputeResolution", "Governance Ecology", "unbuilt",
        status=PrimitiveStatus.NOT_STARTED, layer=PrimitiveLayer.AUTHORITY,
        description="Inter-agent conflict resolution primitive [phantom: kernel.dispute_resolution does not exist]"),
    PrimitiveEntry("P33", _fc("GE", 3), "Succession", "Governance Ecology", "unbuilt",
        status=PrimitiveStatus.NOT_STARTED, layer=PrimitiveLayer.AUTHORITY,
        description="Authority transfer primitive for governance continuity [phantom: kernel.succession does not exist]"),

    # ── Cryptography (CR) ────────────────────────────────────────
    PrimitiveEntry("P44", _fc("CR", 1), "Attest", "Cryptography", "attest",
        enforced_invariants=("K3",), layer=PrimitiveLayer.AUTHORITY,
        description="MCP server identity attestation and policy compliance verification"),
    PrimitiveEntry("P49", _fc("CR", 2), "EnvelopeCryptosystem", "Cryptography", "envelope_cryptosystem",
        enforced_invariants=("K3",), layer=PrimitiveLayer.AUTHORITY,
        description="Hardened cryptographic sync router for operator-held key management"),

    # ── Corpus Integration (CI) ──────────────────────────────────
    PrimitiveEntry("P47", _fc("CI", 1), "CorpusAdapter", "Corpus Integration", "corpus_adapter",
        layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Bridges hummbl-governance receipts to unified-framework corpus formats"),

    PrimitiveEntry("P35", _fc("AC", 6), "RegulatorExport", "Audit & Compliance", "regulator_export",
        enforced_invariants=("D5",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="Produces compliance evidence in regulator-accepted formats"),

    # ── GDPR primitives (P53-P58, PR #220) ───────────────────────
    PrimitiveEntry("P53", _fc("GE", 4), "HumanReviewGate", "Governance Ecology", "human_review_gate",
        enforced_invariants=("K1",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="GDPR Art. 22(3) mandatory pre-decision human review checkpoint for solely-automated decisions"),
    PrimitiveEntry("P54", _fc("GE", 5), "ContestationHandler", "Governance Ecology", "contestation_handler",
        enforced_invariants=("K1",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="Data-subject-facing workflow to contest automated decisions (GDPR Art. 21/22(3))"),
    PrimitiveEntry("P55", _fc("AC", 7), "DSARHandler", "Audit & Compliance", "dsar_handler",
        enforced_invariants=("K1",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="End-to-end Data Subject Access Request workflow (GDPR Art. 15)"),
    PrimitiveEntry("P56", _fc("AC", 8), "RedactionEngine", "Audit & Compliance", "redaction_engine",
        enforced_invariants=("K1",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="Deterministic pseudonymisation via hash-placeholder substitution (GDPR Art. 17)"),
    PrimitiveEntry("P57", _fc("AC", 9), "RecordsOfProcessing", "Audit & Compliance", "records_of_processing",
        status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Assembles an Article 30-formatted Record of Processing Activities (RoPA)"),
    PrimitiveEntry("P58", _fc("RM", 2), "DPIAGenerator", "Risk Management", "dpia_generator",
        status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Assembles a GDPR Art. 35 Data Protection Impact Assessment (DPIA) document"),

    # ── Candidates (not in P1-P58 total) ─────────────────────────
    PrimitiveEntry("P39", _fc("BH", 4), "GovernanceFitness", "Behavior & Health", "unbuilt",
        enforced_invariants=("K8",), status=PrimitiveStatus.NOT_STARTED, layer=PrimitiveLayer.EVIDENCE,
        description="Evaluates governance pattern effectiveness over time [phantom: kernel.governance_fitness does not exist]"),
    PrimitiveEntry("P41", _fc("LH", 1), "Retirement", "Lifecycle Hygiene", "unbuilt",
        enforced_invariants=("K8",), status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Governs decommissioning: verify no dependents, archive state [phantom: kernel.retirement does not exist]"),
    PrimitiveEntry("P42", _fc("CL", 1), "ConceptRegistry", "Concept Layer", "unbuilt",
        enforced_invariants=("K5",), status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Governs terminology: ensures terms have canonical definitions [phantom: kernel.concept_registry does not exist]"),
    PrimitiveEntry("P43", _fc("RM", 1), "RiskRegister", "Risk Management", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Dedicated risk-register primitive [phantom: kernel.risk_register does not exist]"),

    # ══════════════════════════════════════════════════════════════
    # Expansion candidates P59–P129 — ratified 2026-12-07
    # (primitive-expansion package, operator-ratified)
    # Status: CANDIDATE unless a real module exists (IMPLEMENTED).
    # Invariant pairings left empty pending Batch A/B/C ratification.
    # ══════════════════════════════════════════════════════════════

    # ── Ops & SRE (OS) — P59–P72 ─────────────────────────────────
    PrimitiveEntry("P59", _fc("OS", 1), "SLOEngine", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Service-level objective definition, measurement, and error-budget tracking (ADR-012)"),
    PrimitiveEntry("P60", _fc("OS", 2), "BurnRateAlerter", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Multi-window burn-rate alerting on SLO error budgets; separate contract from P68 per codex review"),
    PrimitiveEntry("P61", _fc("OS", 3), "IncidentManager", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Incident lifecycle: declaration, severity, roles, timeline, resolution receipts (ADR-012)"),
    PrimitiveEntry("P62", _fc("OS", 4), "CanaryGovernor", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Progressive delivery gating: canary analysis and auto-halt on regression (ADR-012)"),
    PrimitiveEntry("P63", _fc("OS", 5), "PostMarketMonitor", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Post-deployment surveillance window with drift/anomaly detection (ADR-012)"),
    PrimitiveEntry("P64", _fc("OS", 6), "RunbookRegistry", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Versioned operational runbooks linked to primitives, alerts, and incidents"),
    PrimitiveEntry("P65", _fc("OS", 7), "FleetStatusAggregator", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Fleet-wide status rollup (absorbs P70/P72/P171 candidates); single pane for agent/host health"),
    PrimitiveEntry("P66", _fc("OS", 8), "DeploymentGate", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Pre-deployment admission gate: checks, approvals, and rollback readiness"),
    PrimitiveEntry("P67", _fc("OS", 9), "CDRollbackOrchestrator", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Continuous-delivery rollback orchestration across services and data migrations"),
    PrimitiveEntry("P68", _fc("OS", 10), "AlertRouter", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Alert routing policy: severity→channel, dedup, escalation chains; separate contract from P60"),
    PrimitiveEntry("P69", _fc("OS", 11), "StatusPagePublisher", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="External status-page publication with operator-approved incident comms"),
    PrimitiveEntry("P70", _fc("OS", 12), "LogAnalyst", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Log aggregation, structured parsing, and anomaly surfacing for ops evidence"),
    PrimitiveEntry("P71", _fc("OS", 13), "ContainerSupervisor", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Container lifecycle supervision: restart policy, resource bounds, health enforcement"),
    PrimitiveEntry("P72", _fc("OS", 14), "BackupVerifier", "Ops & SRE", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Backup integrity verification and restore drills (pairs K29 RESTORE_VERIFIED candidate)"),

    # ── Governance Meta (GM) — P73–P78 ────────────────────────────
    PrimitiveEntry("P73", _fc("GM", 1), "ReviewGate", "Governance Meta", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Formal pre-merge/pre-promotion review gate with required reviewer roles"),
    PrimitiveEntry("P74", _fc("GM", 2), "DecisionRecord", "Governance Meta", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="ADR/decision-record lifecycle: proposal, decision, outcome tracking"),
    PrimitiveEntry("P75", _fc("GM", 3), "AmendmentPropagator", "Governance Meta", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Propagates ratified amendments to dependent rules, skills, and registries"),
    PrimitiveEntry("P76", _fc("GM", 4), "LaneManager", "Governance Meta", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Work-lane lifecycle: claim, scope, handoff, release with ownership receipts"),
    PrimitiveEntry("P77", _fc("GM", 5), "CheckpointGate", "Governance Meta", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Multi-step checkpoint protocol enforcement for long-running governed work"),
    PrimitiveEntry("P78", _fc("GM", 6), "SessionLifecycle", "Governance Meta", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Session open/close lifecycle with handoff schema (absorbs P83; separate handoff acceptance criteria per codex)"),

    # ── Identity & Auth (IA) — P79–P84 ───────────────────────────
    PrimitiveEntry("P79", _fc("IA", 6), "AsymmetricAgentIdentity", "Identity & Auth", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Asymmetric (public-key) agent identity; IETF gap-analysis hole closure"),
    PrimitiveEntry("P80", _fc("IA", 7), "DelegationV2", "Identity & Auth", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Extended delegation: caveat evaluation, attenuation chains, proof-of-possession (extends P48, does not replace)"),
    PrimitiveEntry("P81", _fc("IA", 8), "RateQuotaGovernor", "Identity & Auth", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Per-agent/per-lane rate and quota governance with graduated throttling"),
    PrimitiveEntry("P82", _fc("IA", 9), "AgentRegistry", "Identity & Auth", "kernel.agent_registry",
        enforced_invariants=("K3",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.AUTHORITY,
        description="Append-only JSONL tracking for fleet agents (was mislabeled P44; renumbered per operator decision 2026-12-07)"),
    PrimitiveEntry("P83", _fc("IA", 10), "Escrow", "Identity & Auth", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Conditional value/state escrow with release predicates (absorbs P142)"),
    PrimitiveEntry("P84", _fc("IA", 11), "SeatLease", "Identity & Auth", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Time-bounded authority seat leases with expiry and renewal receipts"),

    # ── Evidence & Assurance (EV) — P85–P96 ───────────────────────
    PrimitiveEntry("P85", _fc("EV", 1), "ExternalMonitor", "Evidence & Assurance", "external_monitor",
        status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="TeSSLa-style temporal-invariant monitor for runtime verification (absorbs P146 stub)"),
    PrimitiveEntry("P86", _fc("EV", 2), "ClaimEvidenceBinder", "Evidence & Assurance", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Binds claims to evidence artifacts with grading (absorbs P138; distinct from P93 retrieval provenance)"),
    PrimitiveEntry("P87", _fc("EV", 3), "ProvenanceChain", "Evidence & Assurance", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="End-to-end provenance chain for artifacts across generation→review→promotion"),
    PrimitiveEntry("P88", _fc("EV", 4), "EvalGate", "Evidence & Assurance", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Evaluation-results gate: promotion requires passing eval thresholds"),
    PrimitiveEntry("P89", _fc("EV", 5), "AdversarialRegistry", "Evidence & Assurance", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Registry of adversarial test cases and red-team findings per primitive"),
    PrimitiveEntry("P90", _fc("EV", 6), "FuzzHarness", "Evidence & Assurance", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Property-based/fuzz testing harness for governance invariants (extends test_primitive_invariants_fuzz)"),
    PrimitiveEntry("P91", _fc("EV", 7), "ProofRegistry", "Evidence & Assurance", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Registry of formal/verified proofs attached to primitives and invariants"),
    PrimitiveEntry("P92", _fc("EV", 8), "EvidenceReadinessGate", "Evidence & Assurance", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Gate requiring sufficient evidence quality before high-stakes actions"),
    PrimitiveEntry("P93", _fc("EV", 9), "RetrievalReceipt", "Evidence & Assurance", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Provenance receipt for retrieval operations (distinct profile per codex; shares P26 plumbing)"),
    PrimitiveEntry("P94", _fc("EV", 10), "ModelRegistry", "Evidence & Assurance", "kernel.model_registry",
        status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Registry of models, versions, and evaluation status for governed model selection"),
    PrimitiveEntry("P95", _fc("EV", 11), "TrainingReceipt", "Evidence & Assurance", "kernel.training_receipt",
        status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="Receipt attesting training-data provenance and process for governed models"),
    PrimitiveEntry("P96", _fc("EV", 12), "BenchmarkHarness", "Evidence & Assurance", "benchmark",
        status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="Benchmark and statistical evaluation harness (absorbs P100/P105, benchmark.py, statistical_framework.py)"),

    # ── Safety (SF) — P97–P101 ───────────────────────────────────
    PrimitiveEntry("P97", _fc("SF", 5), "SandboxBroker", "Safety", "sandbox_contracts",
        enforced_invariants=("K6",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.CONTAINMENT,
        description="Fail-closed worker sandbox contracts with 5 uncounted schemas (absorbs sandbox schema family)"),
    PrimitiveEntry("P98", _fc("SF", 6), "SecretBroker", "Safety", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Scoped secret access brokering: no plaintext secrets to agents (absorbs P159)"),
    PrimitiveEntry("P99", _fc("SF", 7), "FleetKillSwitch", "Safety", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Fleet-wide emergency halt across all agents, buses, and scheduled jobs"),
    PrimitiveEntry("P100", _fc("SF", 8), "DependencyAdmission", "Safety", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Admission control for new dependencies: provenance, license, CVE checks"),
    PrimitiveEntry("P101", _fc("SF", 9), "ProtectedSurfaceGuard", "Safety", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Guard for protected surfaces: canonical rules, registries, and shared checkouts (absorbs P116)"),

    # ── Data & Privacy (DP) — P102–P106 ──────────────────────────
    PrimitiveEntry("P102", _fc("DP", 1), "DataLineage", "Data & Privacy", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Data lineage tracking: origin, transforms, and residency of governed data"),
    PrimitiveEntry("P103", _fc("DP", 2), "ConsentManager", "Data & Privacy", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Consent lifecycle for data use: grant, scope, revoke, audit (absorbs P122-old)"),
    PrimitiveEntry("P104", _fc("DP", 3), "RetentionEnforcer", "Data & Privacy", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Retention-policy enforcement: scheduled purge with receipts and legal holds"),
    PrimitiveEntry("P105", _fc("DP", 4), "TransferGuard", "Data & Privacy", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Cross-border/cross-domain data transfer guard with jurisdiction checks"),
    PrimitiveEntry("P106", _fc("DP", 5), "AIActFRIA", "Data & Privacy", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="EU AI Act fundamental-rights impact assessment extension (pending P58 DPIA scope check)"),

    # ── Coordination (CO) — P107–P111 ─────────────────────────────
    PrimitiveEntry("P107", _fc("CO", 4), "OfflineQueueReconciler", "Coordination", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Reconciles offline/queued bus messages on reconnect with ordering guarantees"),
    PrimitiveEntry("P108", _fc("CO", 5), "SITREPCompiler", "Coordination", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Compiles situational reports from bus, git, and ledger state (absorbs P161)"),
    PrimitiveEntry("P109", _fc("CO", 6), "SourceRegistry", "Coordination", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Registry of information sources with trust grading and freshness tracking"),
    PrimitiveEntry("P110", _fc("CO", 7), "InvariantRegistry", "Coordination", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Meta-primitive: unified catalog of K/D/MA/SL invariants enabling discovery and coverage audit"),
    PrimitiveEntry("P111", _fc("CO", 8), "TupleTypeRegistry", "Coordination", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Registry of tuple types and schemas (absorbs P127-old)"),

    # ── Reasoning & Contract (RC) — P112–P115 ─────────────────────
    PrimitiveEntry("P112", _fc("RC", 6), "ConflictDisclosure", "Reasoning & Contract", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Requires disclosure of reasoning conflicts and unresolved contradictions in outputs"),
    PrimitiveEntry("P113", _fc("RC", 7), "AbstentionGate", "Reasoning & Contract", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Gate permitting/requiring abstention when confidence or evidence is insufficient"),
    PrimitiveEntry("P114", _fc("RC", 8), "SkillLifecycle", "Reasoning & Contract", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Skill lifecycle governance: proposal, eval, promotion, retirement (absorbs P135/P157/P164)"),
    PrimitiveEntry("P115", _fc("RC", 9), "WorktreeGC", "Reasoning & Contract", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Garbage-collects stale worktrees and review checkouts with safety checks"),

    # ── Physical AI (PA) — P116–P118 ──────────────────────────────
    PrimitiveEntry("P116", _fc("PA", 2), "SimToRealGap", "Physical AI", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Quantifies and gates the simulation-to-reality gap for physical-AI deployments"),
    PrimitiveEntry("P117", _fc("PA", 3), "EmbodimentBoundary", "Physical AI", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.CONTAINMENT,
        description="Defines and enforces the boundary between simulated and embodied action authority"),
    PrimitiveEntry("P118", _fc("PA", 4), "SensorIntegrity", "Physical AI", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Sensor integrity verification: tamper detection and calibration receipts"),

    # ── Economic (EC) — P119 ──────────────────────────────────────
    PrimitiveEntry("P119", _fc("EC", 1), "ReputationExchange", "Economic", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Inter-agent reputation scoring and exchange with evidence-backed updates"),

    # ── Formal Methods (FM) — P120 ────────────────────────────────
    PrimitiveEntry("P120", _fc("FM", 1), "ModelChecker", "Formal Methods", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.EVIDENCE,
        description="Model-checking integration for governance state machines (extends Lean formalization)"),

    # ── Estate & Cross-Cutting (ES) — P121–P128 ───────────────────
    PrimitiveEntry("P121", _fc("ES", 1), "OperatorRelease", "Estate & Cross-Cutting", "operator_release",
        status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.AUTHORITY,
        description="Interactive operator-only kill-switch disengage gate requiring TTY confirmation and credential verification"),
    PrimitiveEntry("P122", _fc("ES", 2), "APISurfaceGovernor", "Estate & Cross-Cutting", "api_server",
        enforced_invariants=("K6",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.AUTHORITY,
        description="Governs the governance HTTP API surface: auth, scope, and request validation"),
    PrimitiveEntry("P123", _fc("ES", 3), "EnforcementLintSuite", "Estate & Cross-Cutting", "tools",
        status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.CONTAINMENT,
        description="CI enforcement linters (adr_lint, fleet_verify, provenance_lint, vendor_ip_risk_lint) + script checks"),
    PrimitiveEntry("P124", _fc("ES", 4), "PolicyDataRegistry", "Estate & Cross-Cutting", "authority_policy.json",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Registry lifecycle for policy-as-data (authority_policy.json): versioning, validation, promotion"),
    PrimitiveEntry("P125", _fc("ES", 5), "RegistryDataLifecycle", "Estate & Cross-Cutting", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Lifecycle management for registry data files (fm.json, err.json, mappings.json)"),
    PrimitiveEntry("P126", _fc("ES", 6), "EcosystemObjectRegistry", "Estate & Cross-Cutting", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.INFRASTRUCTURE,
        description="Registry of the 12 unswept docs/ecosystem schema objects (DecisionLedger, GateSet, EvidenceSet, ...)"),
    PrimitiveEntry("P127", _fc("ES", 7), "MCPExposureGovernor", "Estate & Cross-Cutting", "hummbl-mcp-governance",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Governs MCP server/tool exposure surface across the 7-server governance MCP layer"),
    PrimitiveEntry("P128", _fc("ES", 8), "GitOpsEvidence", "Estate & Cross-Cutting", "gitops_evidence",
        enforced_invariants=("K1",), status=PrimitiveStatus.IMPLEMENTED, layer=PrimitiveLayer.EVIDENCE,
        description="GitOps deployment evidence and probe receipts for governed infrastructure changes"),

    # ── Epistemic & Tuple (EP) — P129 ─────────────────────────────
    PrimitiveEntry("P129", _fc("EP", 1), "TupleInvariantGate", "Epistemic & Tuple", "unbuilt",
        status=PrimitiveStatus.CANDIDATE, layer=PrimitiveLayer.AUTHORITY,
        description="Enforces MA-1..MA-6 multi-actor epistemic invariants at tuple-write time (home: hummbl-governance per operator)"),
]


class PrimitiveRegistry:
    """Runtime-queryable registry of all HUMMBL governance primitives.

    Implements organizational pattern O7 (Registry-Based Organization).
    The registry is the authoritative runtime inventory — not a static
    document. It enables:
      - Runtime enumeration of available primitives
      - Discovery of primitives by category, invariant, or status
      - Gap detection (invariants with no enforcing primitive)
      - Versioning of individual primitives
    """

    def __init__(self) -> None:
        self._primitives: dict[str, PrimitiveEntry] = {
            p.pid: p for p in _PRIMITIVES
        }
        self._by_family_code: dict[str, PrimitiveEntry] = {
            p.family_code: p for p in _PRIMITIVES
        }

    def all_primitives(self) -> list[PrimitiveEntry]:
        """Return all registered primitives."""
        return list(self._primitives.values())

    def get(self, pid: str) -> PrimitiveEntry | None:
        """Get a primitive by its P-number (e.g., 'P1')."""
        return self._primitives.get(pid)

    def get_by_family_code(self, family_code: str) -> PrimitiveEntry | None:
        """Get a primitive by its family code (e.g., 'SF-1')."""
        return self._by_family_code.get(family_code)

    def primitives_for_invariant(self, invariant_id: str) -> list[PrimitiveEntry]:
        """Return all primitives that enforce the given invariant.

        Args:
            invariant_id: Invariant ID (e.g., 'K1', 'D6').
        """
        return [
            p for p in self._primitives.values()
            if invariant_id in p.enforced_invariants
        ]

    def primitives_in_category(self, category: str) -> list[PrimitiveEntry]:
        """Return all primitives in the given category."""
        return [
            p for p in self._primitives.values()
            if p.category == category
        ]

    def primitives_in_layer(self, layer: PrimitiveLayer) -> list[PrimitiveEntry]:
        """Return all primitives in the given organizational layer."""
        return [
            p for p in self._primitives.values()
            if p.layer == layer
        ]

    def governance_primitives(self) -> list[PrimitiveEntry]:
        """Return all primitives that enforce at least one invariant."""
        return [p for p in self._primitives.values() if p.is_governance_primitive]

    def infrastructure_primitives(self) -> list[PrimitiveEntry]:
        """Return all infrastructure primitives (no invariant enforcement)."""
        return [p for p in self._primitives.values() if p.is_infrastructure]

    def implemented_primitives(self) -> list[PrimitiveEntry]:
        """Return all implemented primitives."""
        return [
            p for p in self._primitives.values()
            if p.status == PrimitiveStatus.IMPLEMENTED
        ]

    def proposed_primitives(self) -> list[PrimitiveEntry]:
        """Return all proposed but not-yet-started primitives."""
        return [
            p for p in self._primitives.values()
            if p.status == PrimitiveStatus.NOT_STARTED
        ]

    def candidate_primitives(self) -> list[PrimitiveEntry]:
        """Return all candidate primitives under consideration."""
        return [
            p for p in self._primitives.values()
            if p.status == PrimitiveStatus.CANDIDATE
        ]

    def all_invariants(self) -> set[str]:
        """Return the set of all invariant IDs that have at least one enforcer."""
        result: set[str] = set()
        for p in self._primitives.values():
            result.update(p.enforced_invariants)
        return result

    def unpaired_primitives(self) -> list[PrimitiveEntry]:
        """Return primitives with no invariant pairing (infrastructure)."""
        return self.infrastructure_primitives()

    def coverage_report(self) -> dict[str, Any]:
        """Generate a coverage report showing pairing gaps.

        Returns a dict with:
          - total_primitives: count of all primitives
          - governance_primitives: count of primitives with invariant pairing
          - infrastructure_primitives: count without pairing
          - pairing_coverage: percentage with pairing
          - invariants_enforced: set of invariant IDs with at least one enforcer
          - all_kernel_invariants: K1-K14
          - all_doctrine_invariants: D1-D7
          - uncovered_invariants: invariants with no enforcing primitive
        """
        all_k = {f"K{i}" for i in range(1, 15)}
        all_d = {f"D{i}" for i in range(1, 8)}
        enforced = self.all_invariants()
        uncovered = (all_k | all_d) - enforced
        total = len(self._primitives)
        gov = len(self.governance_primitives())
        return {
            "total_primitives": total,
            "governance_primitives": gov,
            "infrastructure_primitives": total - gov,
            "pairing_coverage": round(gov / total * 100, 1) if total else 0,
            "invariants_enforced": sorted(enforced),
            "all_kernel_invariants": sorted(all_k),
            "all_doctrine_invariants": sorted(all_d),
            "uncovered_invariants": sorted(uncovered),
        }

    def categories(self) -> dict[str, int]:
        """Return a mapping of category name to primitive count."""
        counts: dict[str, int] = {}
        for p in self._primitives.values():
            counts[p.category] = counts.get(p.category, 0) + 1
        return dict(sorted(counts.items()))

    def family_codes(self) -> dict[str, str]:
        """Return the family code mapping."""
        return dict(_FAMILY_CODES)

    def __len__(self) -> int:
        return len(self._primitives)

    def __contains__(self, pid: str) -> bool:
        return pid in self._primitives


__all__ = [
    "PrimitiveRegistry",
    "PrimitiveEntry",
    "PrimitiveStatus",
    "PrimitiveLayer",
]
