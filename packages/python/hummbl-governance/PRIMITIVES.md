# HUMMBL Governance Primitives — Complete Reference

**Version:** v1.6.0 (published to PyPI 2026-12-21; see `docs/operations/RELEASE.md`)
**Registry expanded:** 2026-12-07 — P59-P129 ratified and registered (71 new primitives, 8 new families)
**Existing primitives:** 26 (P1-P26)
**Implemented expansion primitives:** 10 (P27-P31, P34-P35, P36-P38) — schemas, modules, and tests
**Implemented post-v1.2 primitives:** 15 (P44-P58) — modules and tests, shipped v1.3-v1.4
**Proposed primitives:** 4 (P32-P33, P39-P40) — not yet started
**Expansion-2026-12 primitives:** 71 (P59-P129) — 10 implemented, 61 candidates
**Total tracked:** 129 (61 implemented, 64 candidates, 4 not started)
**Kernel invariants:** 14 (K1-K14). They are not all enforced automatically; see [Enforcement status](#enforcement-status).
**Doctrine invariants:** 7 (D1-D7). Promotion runs D5 always, D6 and D7 in the cases listed under [Enforcement status](#enforcement-status), and does not run D1-D4.
**Severity tiers:** Each invariant has a default severity (CRITICAL → HIGH → MEDIUM → LOW) that determines the response on violation. See `Severity` enum in `kernel/invariants.py`.
**Family codes:** Each primitive has a two-letter family code (e.g., SF-1 for P1 KillSwitch) alongside its P-number. See Family Codes section below.
**Primitive registry:** Runtime-queryable inventory at `hummbl_governance.primitive_registry.PrimitiveRegistry`.

This document is the canonical reference for all HUMMBL governance primitives. For the research analysis behind the proposed primitives, see `docs/research/hummbl-primitive-expansion-v0.1.md` and `docs/research/hummbl-primitive-matrix-v0.1.md`.

---

## Invariants

### Kernel invariants (K1-K14) — defined in `kernel/invariants.py`

| ID | Name | Invariant | Severity | Related engine or module |
|---|---|---|---|---|
| K1 | RECEIPT | Every action that affects shared state produces a structured, signed receipt | CRITICAL | `ReceiptEngine` |
| K2 | LAW | Every receipt is evaluated against at least one scaling law | HIGH | `LawEngine` |
| K3 | IDENTITY | Every agent has a single canonical identity, trust tier, and capability vector | CRITICAL | `IdentityEngine` |
| K4 | TEMPORAL | Every receipt has a sequence_id for total ordering within its agent context | MEDIUM | `SequenceEngine` |
| K5 | EVIDENCE | Every claim in a receipt is graded or marked speculative | HIGH | `EvidenceEngine` |
| K6 | AUTHORITY | Every authority exercise is scoped, limited, and leaves a receipt | CRITICAL | `AuthorityEngine` |
| K7 | ROLE | Every role is a runtime claim, not a static assignment | MEDIUM | `IdentityEngine` |
| K8 | DOCTRINE | Every fleet artifact respects the doctrine invariants D1-D7 | HIGH | `DoctrineEngine` |
| K9 | REVERSIBILITY | Every governed durable-state mutation or irreversible external side effect declares a rollback path or is explicitly marked irreversible with a recorded risk acceptance | HIGH | `Kernel.validate_rollback()` → `rollback.py` |
| K10 | RECOVERY | Re-engagement after halt, quarantine, or open breaker requires root-cause verification, evidence collection, and operator approval | HIGH | `Kernel.validate_recovery()` → `recovery_verifier.py` |
| K11 | INTEGRITY | Receipt sequences are complete and unbroken. Sequence gaps, hash-chain breaks and invalid signatures trigger KernelPanic | CRITICAL | `Kernel.check_receipt_integrity()` → `receipt_integrity_monitor.py` |
| K12 | SAFETY | Emergency halt and failure detection capabilities are always available and operational. Kill switch and circuit breaker must be reachable and responsive | MEDIUM | P1 `kill_switch`, P2 `circuit_breaker` |
| K13 | CONVERGENCE | Instrumental convergence patterns in agent behavior are detected and flagged. Agents that appear to optimize for unintended instrumental goals are identified before harm occurs | LOW | P16 `convergence_guard` |
| K14 | PHYSICAL_SAFETY | Physical-AI actions respect kinematic constraints and pHRI safety modes. Robot actions must stay within declared speed, force, and proximity limits | CRITICAL | P20 `physical_governor` |

### Doctrine invariants (D1-D7) — defined in `kernel/doctrine_engine.py`

| ID | Name | Invariant |
|---|---|---|
| D1 | ZERO_TRUST | Playground is zero-trust: no playground artifact influences fleet state without passing the Seed gate |
| D2 | FALSIFIABILITY | A hypothesis without a falsifier is not a seed. It is philosophy. |
| D3 | NO_INHERITED_AUTHORITY | Credibility is earned per artifact, not borrowed from lineage |
| D4 | DIVERGENCE_CONTAINED | Novelty generation must not destabilize convergent operations |
| D5 | NO_AUTO_PROMOTION | No stage promotes itself. Every gate requires operator approval. |
| D6 | CONTESTABILITY | Affected parties can flag AI-mediated decisions for human review, suspending the decision's effects until review completes. Requires evidence or justification, not just a bare flag. |
| D7 | DOCTRINE_AMENDMENT | No invariant or doctrine amendment may take effect without operator approval and a recorded receipt. Ungated amendments are blocked. |

> **D7 enforcement note:** D7 enforcement in `DoctrineEngine.promote()` uses multi-signal detection (fixed 2026-09-02). The `_is_invariant_amendment()` method detects invariant amendments via three signals: (1) field-triggered (`amendment_type` present), (2) content-based (`target_invariant`, `invariant_change`, `invariant_id`, `doctrine_change`, `amended_invariant`, `amended_doctrine` fields), and (3) path-based (`target_path`/`file_path`/`path` matching invariant surface files like `invariants.py`, `doctrine_engine.py`, `doctrine_amendment.py`). This closes the previous bypassability gap where a malformed invariant-change artifact could skip the D7 gate by omitting `amendment_type`.

### Enforcement status

What the code does when a rule is broken. `tests/kernel/test_enforcement_status.py` checks most of these rows; K9, K10, D1 and D4 are tested elsewhere in `tests/`.

| Rules | When it applies | What happens |
|---|---|---|
| K1, K3 | Every `Kernel.create_receipt` | A receipt with no agent or action, or from an unregistered agent, is refused |
| K4 | Every `Kernel.create_receipt` | The sequence ID is assigned |
| K7 | Every `claim_role` | A claim by an unregistered or revoked agent raises `KernelPanic` |
| K2 | `Kernel.store_receipt` | Violations are logged and the receipt is stored. With `strict_law=True` they raise `KernelPanic`. Rules are implemented for 4 of the 19 bundled laws. Storing through `ReceiptEngine` directly skips this |
| K5 | `Kernel.create_receipt` with claims | The Kernel grades each claim and the receipt gets the lowest grade. The caller can lower it, not raise it. An unsupported claim gets grade C and is not refused |
| K6 | The caller uses `guard_mutation`, or reads the result of `check_authority` | `guard_mutation` refuses the action, including a HIGH or CRITICAL one without an approval from an `OWNER`. `check_authority` and `exercise_authority` return a decision that the caller must obey |
| K8 | Through the doctrine gates below | Same as D1-D7 |
| K9 | Every HIGH or CRITICAL change through `guard_mutation` or `check_mutation`, and any other that has a declaration | Refused and logged without a valid rollback plan, or an approver who accepts that the change cannot be undone. `validate_rollback` raises `KernelPanic` |
| K10 | `validate_recovery` | Raises `KernelPanic` |
| K11 | `check_receipt_integrity`, or `guard_mutation` with `enforce_k11=True` | Raises `KernelPanic` on a gap, a broken chain or an invalid signature. Storing a new receipt does not check the earlier ones |
| K12, K13, K14 | Not wired into the Kernel | The modules work on their own. The Kernel does not call them |
| D5 | Every promotion | Refused without a stored, correctly signed `PROMOTE` receipt from an agent with trust tier `OWNER`. The receipt is not bound to one artifact or stage, so reuse is not detected, and the Kernel does not authenticate who calls `create_receipt` or registers an `OWNER`. Releases up to 1.6.0 accepted any non-empty signature |
| D6 | Promotion, when the caller passes `open_contests` | Refused while a contest is open |
| D7 | Promotion of an artifact detected as an amendment, or `validate_doctrine_amendment` | Refused if the amendment record lacks approval, approver, evidence or receipt hash. These fields are checked for presence, not verified |
| D1, D2 | `assert_playground_isolated`, `assert_seed_candidate_valid` | Raises `KernelPanic`. Promotion does not call these |
| D3, D4 | `validate_authority`, `validate_divergence_containment` | Returns a failed result for the caller to act on. Promotion does not call these |

---

## Existing primitives (P1-P26)

### Governance Kernel (P25-P26)

| ID | Module | Description | Invariant enforced |
|---|---|---|---|
| P25 | `kernel/admission_control` | Bounded admission-control for governed permission of state transitions. 5 gates: authority, executor, scope, evidence, receipt | D5 (NO_AUTO_PROMOTION) |
| P26 | `kernel/receipt_engine` | SHA-256 hash-chained receipts with agent-scoped storage. Every action affecting shared state produces a signed receipt | K1 (RECEIPT) |

### Safety (P1-P4)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P1 | SF-1 | `kill_switch` | Emergency halt system with 4 graduated modes (DISENGAGED, HALT_NONCRITICAL, HALT_ALL, EMERGENCY) | K12 (SAFETY) | Containment |
| P2 | SF-2 | `circuit_breaker` | Automatic failure detection and recovery across 3 states (CLOSED, HALF_OPEN, OPEN) | K12 (SAFETY) | Containment |
| P3 | SF-3 | `output_validator` | Rule-based content validation: PII detection, injection detection, blocklists, length bounds | — (infrastructure) | Infrastructure |
| P4 | SF-4 | `capability_fence` | Soft sandbox enforcing capability boundaries per agent role. Extends delegation tokens | K6 (AUTHORITY) | Containment |

### Cost & Budget (P5)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P5 | CB-1 | `cost_governor` | Budget tracking with soft/hard caps and ALLOW/WARN/DENY decisions. SQLite-backed | K6 (AUTHORITY) | Containment |

### Identity & Auth (P6-P7)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P6 | IA-1 | `identity` | Agent registry with configurable aliases, trust tiers, and canonicalization | K3 (IDENTITY) | Authority |
| P7 | IA-2 | `delegation` | HMAC-SHA256 or Ed25519 signed capability tokens with scope and expiry. Delegation depth is tracked separately by DelegationContext (P48) | K6 (AUTHORITY) | Authority |

### Audit & Compliance (P8-P10)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P8 | AC-1 | `audit_log` | Append-only JSONL governance audit log with daily rotation and retention | K1 (RECEIPT) | Evidence |
| P9 | AC-2 | `compliance_mapper` | Map governance traces to SOC2, GDPR, NIST AI RMF, ISO 27001, ISO 42001 controls | — (infrastructure) | Infrastructure |
| P10 | AC-3 | `stride_mapper` | Map agent interactions to STRIDE threat categories with mitigation suggestions | — (infrastructure) | Infrastructure |

### Reasoning & Contract (P11-P13)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P11 | RC-1 | `reasoning` | Structured governance reasoning engine with rule application, conflict detection, and decision tracing. Base120 mental models | — (infrastructure) | Infrastructure |
| P12 | RC-2 | `contract_net` | Market-based task allocation protocol for multi-agent systems (Smith 1980) | — (infrastructure) | Infrastructure |
| P13 | RC-3 | `schema_validator` | Stdlib-only JSON Schema validator (Draft 2020-12 subset) | — (infrastructure) | Infrastructure |

### Coordination (P14-P16)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P14 | CO-1 | `coordination_bus` | Append-only TSV message bus with file locking. Includes helpers to sign and verify messages; the bus does not call them for you | — (infrastructure) | Infrastructure |
| P15 | CO-2 | `lamport_clock` | Hardened logical clock for causal ordering of distributed agent events | K4 (TEMPORAL) | Evidence |
| P16 | CO-3 | `convergence_guard` | Detect instrumental convergence patterns in agent behavior, from action names, metadata and what the application declares | K13 (CONVERGENCE) | Containment |

### Behavior & Health (P17-P19)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P17 | BH-1 | `reward_monitor` | Behavioral drift and reward gaming detector (Leike et al. 2018) | D4 (DIVERGENCE_CONTAINED) | Containment |
| P18 | BH-2 | `health_probe` | Composable health probe framework with latency tracking | — (infrastructure) | Infrastructure |
| P19 | BH-3 | `lifecycle` | NIST AI RMF orchestrator composing kill switch, circuit breaker, cost governor, and audit log | — (infrastructure) | Infrastructure |

### Physical AI (P20)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P20 | PA-1 | `physical_governor` | Kinematic constraints and pHRI safety modes for physical-AI deployments | K14 (PHYSICAL_SAFETY) | Containment |

### Execution Assurance (P21)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P21 | EA-1 | `eal` | Execution Assurance Layer — Arbiter-verified code quality in execution receipts | — (evidence-layer) | Evidence |

### Error Taxonomy (P22-P24)

| ID | Family | Module | Description | Invariant enforced | Layer |
|---|---|---|---|---|---|
| P22 | ET-1 | `errors` | `HummblError`, `FailureMode`, and `fm_to_errors()` — typed error taxonomy (3 layers) | — (infrastructure) | Infrastructure |
| P23 | ET-2 | `failure_modes` | Structured failure mode catalog with classification and error cross-reference | — (infrastructure) | Infrastructure |
| P24 | ET-3 | `evolution_lineage` | In-memory lineage tracking for eAI variants with drift detection | — (infrastructure) | Infrastructure |

---

## Expansion primitives (P27-P40)

### Implemented (P27-P31, P34-P35, P36-P38)

| ID | Name | Description | Invariant | Module | Schema | Status |
|---|---|---|---|---|---|---|
| P27 | CanonRegistry | Governs promotion from draft to canonical status. 6 levels: draft, reviewed, validated, adopted, canonical, deprecated | D5 | `kernel/canon_registry.py` | `canon_registry.schema.json` | ✅ Implemented |
| P28 | Rollback | Enforces reversibility: every HIGH or CRITICAL change through the mutation gate declares a rollback path, or an approver accepts that it cannot be undone | K9 | `kernel/rollback.py` | `rollback.schema.json` | ✅ Implemented; enforced by `MutationGate` |
| P29 | RecoveryVerifier | Checks a recovery record for root cause, evidence and operator approval when your application calls it. The kill switch does not call it | K10 | `kernel/recovery_verifier.py` | `recovery_verifier.schema.json` | ✅ Implemented; Kernel API exposed (mandatory at call sites that invoke `validate_recovery()`) |
| P30 | ReceiptIntegrityMonitor | Detects receipt sequence gaps, hash chain breaks, out-of-order timestamps and, through the Kernel, invalid signatures. All but timestamps raise KernelPanic; timestamps are only reported | K11 | `kernel/receipt_integrity_monitor.py` | `receipt_integrity_monitor.schema.json` | ✅ Implemented; Kernel API exposed (mandatory at call sites that invoke `check_receipt_integrity()`) |
| P31 | Contestability | Allows affected parties to flag AI-mediated decisions for human review, suspending effects until review completes | D6 | `kernel/contestability.py` | `contestability.schema.json` | ✅ Implemented |
| P34 | AuthoritySweeper | Provides callable sweep validation/build/run functions for expired authority grants. Finds expired grants, builds revocation records, validates them. No scheduler integration — callers must invoke `run_sweep()` periodically | K6 | `kernel/authority_sweeper.py` | `authority_sweeper.schema.json` | ✅ Implemented (callable, not scheduled) |
| P35 | RegulatorExport | Produces compliance evidence in regulator-accepted formats (EU AI Act technical file per Annex IV, EU declaration of conformity per Annex V, GPAI documentation per Annex XI, SOC 2 audit packet, ISO 42001 AIMS evidence, NIST AI RMF evidence package). Wraps ComplianceMapper reports with operator approval (D5), hash-chained integrity, and statutory boundary disclaimers. Closes GAP-E1 and partially GAP-E4 from the 2026-09-04 governance assessment | D5 | `regulator_export.py` | `regulator_export.schema.json` | ✅ Implemented (7 formats, 8 frameworks, 40 tests) |
| P36 | TrustAdjuster | Handles evidence-backed trust-tier reductions based on compliance violations. Severity maps to tier reduction (low=1, medium=2, high=3, critical=REVOKED). Only reduces tiers — promotions must go through IdentityEngine's promotion path | K3 | `kernel/trust_adjuster.py` | `trust_adjuster.schema.json` | ✅ Implemented (reduction only) |
| P37 | ApprovalManager | Human-in-the-loop approval gate with risk tiers (LOW/MEDIUM/HIGH/CRITICAL), notifications (webhook/Slack/email), persistence, expiration, background stale-request sweeper, audit integration. Refuses approval by the requesting agent. HIGH and CRITICAL requests need a configured reviewer's credential, and the application can set each action's risk. Repurposed from Treaty (commit 2e1ba7f) | D6 | `approval.py` | — | ✅ Implemented (repurposed from Treaty) |
| P38 | DoctrineAmendment | Governs changes to invariants themselves: proposed change -> operator review -> evidence -> receipt -> promotion | D7 | `kernel/doctrine_amendment.py` | `doctrine_amendment.schema.json` | ✅ Implemented; wired into `DoctrineEngine.promote()` (field-triggered on `amendment_type` — see D7 bypassability note) |

### Not yet started (P32-P33, P39-P40)

| ID | Name | Description | Invariant | Status |
|---|---|---|---|---|
| P32 | DisputeResolution | Inter-agent conflict resolution primitive (from government corpus doctrine) | — | Not started |
| P33 | Succession | Authority transfer primitive for governance continuity (from government corpus doctrine) | — | Not started |
| P39 | GovernanceFitness | Evaluates governance pattern effectiveness over time, not just compliance | — | Not started |
| P40 | DraftSweeper | Tracks draft age and flags drafts exceeding configurable maximum age for mandatory review | — | Not started |

### Candidates under consideration (P41-P43)

| ID | Name | Description | Source |
|---|---|---|---|
| P41 | Retirement | Governs decommissioning: verify no dependents, archive state, transfer authority, notify stakeholders | Matrix Part 2: Phi6 Retire gap |
| P42 | ConceptRegistry | Governs terminology: ensures terms in receipts/admissions have canonical definitions | Matrix Part 1: full-gap family 1 |
| P43 | RiskRegister | Dedicated risk-register primitive (family 9 is weak, only stride_mapper/failure_modes adjacent) | Matrix Part 1: weak-coverage family 9 |

### Implemented post-v1.2 (P44-P58)

These primitives shipped in v1.3-v1.4 but were not tracked in PRIMITIVES.md until this update. All have modules, tests, and are importable from the package root.

| ID | Name | Description | Module | Status |
|---|---|---|---|---|
| P44 | Attest | MCP server identity attestation and policy compliance verification | `attest.py` | ✅ Implemented |
| P45 | ContractEnforcement | Cross-repo contract enforcement layer — validates contract terms at runtime | `contract_enforcement.py` | ✅ Implemented |
| P46 | CrossRepoContract | Cross-repository contract validation standard (v0.1) | `cross_repo_contract.py` | ✅ Implemented |
| P47 | CorpusAdapter | Bridges hummbl-governance receipts to unified-framework corpus formats | `corpus_adapter.py` | ✅ Implemented |
| P48 | DelegationContext | Immutable delegation context with depth and scope attenuation — extends P7 Delegation | `delegation_context.py` | ✅ Implemented |
| P49 | EnvelopeCryptosystem | Hardened cryptographic sync router (GFSCR) envelope for operator-held key management | `envelope_cryptosystem.py` | ✅ Implemented |
| P50 | MerkleAnchor | CT-style Merkle anchoring for governance tuple logs — signed tree heads with witness cosignature | `primitives/merkle_anchor.py` | ✅ Implemented |
| P51 | TransitionReceipt | Transition receipts for governed agent/tool execution — tracks tool handoff state | `transition_receipt.py` | ✅ Implemented |
| P52 | ToolAudit | Tool-call audit hook for AI agent integrations — records and validates tool invocations | `tool_audit.py` | ✅ Implemented |
| P53 | HumanReviewGate | GDPR Art. 22(3) mandatory pre-decision checkpoint for solely-automated decisions; wraps ApprovalManager (P37) with data-subject linkage and DSAR-searchable receipts | `human_review_gate.py` | ✅ Implemented (2026-09-11, PR #220) |
| P54 | ContestationHandler | External data-subject-facing workflow to contest automated decisions (GDPR Art. 21/22(3)); links to HumanReviewGate (P53), suspends effects via CapabilityFence, enforces 30-day Art. 12 deadline | `contestation_handler.py` | ✅ Implemented (2026-09-11, PR #220) |
| P55 | DSARHandler | End-to-end Data Subject Access Request workflow (GDPR Art. 15 / AI Act Art. 26(11)); compiles Art. 15-structured responses from AuditLog, HumanReviewGate, ContestationHandler | `dsar_handler.py` | ✅ Implemented (2026-09-11, PR #220) |
| P56 | RedactionEngine | Deterministic pseudonymisation via hash-placeholder substitution (GDPR Art. 17 / Art. 5(1)(c)); resolves the tension between right to erasure and append-only audit log integrity | `redaction_engine.py` | ✅ Implemented (2026-09-11, PR #220) |
| P57 | RecordsOfProcessing | Assembles an Article 30-formatted Record of Processing Activities (RoPA) from AuditLog and ComplianceMapper evidence; stateless assembler, owns no new data store | `records_of_processing.py` | ✅ Implemented (2026-09-11, PR #220) |
| P58 | DPIAGenerator | Assembles a GDPR Art. 35 / AI Act Art. 27 (FRIA) Data Protection Impact Assessment document from existing primitive evidence | `dpia_generator.py` | ✅ Implemented (2026-09-11, PR #220) |

---

## Expansion candidates (P59-P129)

Ratified 2026-12-07 via the primitive-expansion package (exhaustive discovery + renumbering proposal, three review passes). P59-P129 are contiguous. Status `candidate` means registered and tracked but no production module yet; `implemented` means a real module exists in the package.

### Implemented against existing modules (10)

| ID | Name | Module | Invariant | Layer |
|---|---|---|---|---|
| P82 | AgentRegistry | `kernel.agent_registry` | K3 | Authority |
| P85 | ExternalMonitor | `external_monitor` | — | Evidence |
| P94 | ModelRegistry | `kernel.model_registry` | — | Infrastructure |
| P95 | TrainingReceipt | `kernel.training_receipt` | — | Evidence |
| P96 | BenchmarkHarness | `benchmark` | — | Evidence |
| P97 | SandboxBroker | `sandbox_contracts` | K6 | Containment |
| P121 | OperatorRelease | `operator_release` | — | Authority |
| P122 | APISurfaceGovernor | `api_server` | K6 | Authority |
| P123 | EnforcementLintSuite | `tools` | — | Containment |
| P128 | GitOpsEvidence | `gitops_evidence` | K1 | Evidence |

### Candidates by family (61)

#### Ops & SRE (OS) — P59-P72

| ID | Name | Description | Layer |
|---|---|---|---|
| P59 | SLOEngine | SLO definition, measurement, error-budget tracking (ADR-012) | Infrastructure |
| P60 | BurnRateAlerter | Multi-window burn-rate alerting on SLO error budgets | Containment |
| P61 | IncidentManager | Incident lifecycle: declaration, severity, roles, timeline, resolution receipts | Authority |
| P62 | CanaryGovernor | Progressive delivery gating: canary analysis, auto-halt on regression | Containment |
| P63 | PostMarketMonitor | Post-deployment surveillance with drift/anomaly detection | Evidence |
| P64 | RunbookRegistry | Versioned operational runbooks linked to primitives and incidents | Infrastructure |
| P65 | FleetStatusAggregator | Fleet-wide status rollup; single pane for agent/host health | Infrastructure |
| P66 | DeploymentGate | Pre-deployment admission gate: checks, approvals, rollback readiness | Containment |
| P67 | CDRollbackOrchestrator | CD rollback orchestration across services and data migrations | Containment |
| P68 | AlertRouter | Alert routing policy: severity→channel, dedup, escalation chains | Infrastructure |
| P69 | StatusPagePublisher | External status-page publication with operator-approved comms | Infrastructure |
| P70 | LogAnalyst | Log aggregation, structured parsing, anomaly surfacing | Evidence |
| P71 | ContainerSupervisor | Container lifecycle supervision: restart, resource bounds, health | Containment |
| P72 | BackupVerifier | Backup integrity verification and restore drills | Evidence |

#### Governance Meta (GM) — P73-P78

| ID | Name | Description | Layer |
|---|---|---|---|
| P73 | ReviewGate | Formal pre-merge/pre-promotion review gate with required reviewer roles | Authority |
| P74 | DecisionRecord | ADR/decision-record lifecycle: proposal, decision, outcome tracking | Evidence |
| P75 | AmendmentPropagator | Propagates ratified amendments to dependent rules, skills, registries | Authority |
| P76 | LaneManager | Work-lane lifecycle: claim, scope, handoff, release with ownership receipts | Authority |
| P77 | CheckpointGate | Multi-step checkpoint protocol for long-running governed work | Containment |
| P78 | SessionLifecycle | Session open/close lifecycle with handoff schema | Infrastructure |

#### Identity & Auth (IA) — P79-P84

| ID | Name | Description | Layer |
|---|---|---|---|
| P79 | AsymmetricAgentIdentity | Asymmetric (public-key) agent identity | Authority |
| P80 | DelegationV2 | Extended delegation: caveats, attenuation chains, proof-of-possession (extends P48) | Authority |
| P81 | RateQuotaGovernor | Per-agent/per-lane rate and quota governance with graduated throttling | Containment |
| P83 | Escrow | Conditional value/state escrow with release predicates | Authority |
| P84 | SeatLease | Time-bounded authority seat leases with expiry and renewal receipts | Authority |

#### Evidence & Assurance (EV) — P86-P93

| ID | Name | Description | Layer |
|---|---|---|---|
| P86 | ClaimEvidenceBinder | Binds claims to evidence artifacts with grading | Evidence |
| P87 | ProvenanceChain | End-to-end provenance chain across generation→review→promotion | Evidence |
| P88 | EvalGate | Promotion requires passing eval thresholds | Containment |
| P89 | AdversarialRegistry | Registry of adversarial test cases and red-team findings | Evidence |
| P90 | FuzzHarness | Property-based/fuzz testing harness for governance invariants | Evidence |
| P91 | ProofRegistry | Registry of formal/verified proofs attached to primitives | Evidence |
| P92 | EvidenceReadinessGate | Gate requiring sufficient evidence quality before high-stakes actions | Containment |
| P93 | RetrievalReceipt | Provenance receipt for retrieval operations | Evidence |

#### Safety (SF) — P98-P101

| ID | Name | Description | Layer |
|---|---|---|---|
| P98 | SecretBroker | Scoped secret access brokering: no plaintext secrets to agents | Containment |
| P99 | FleetKillSwitch | Fleet-wide emergency halt across agents, buses, scheduled jobs | Containment |
| P100 | DependencyAdmission | Dependency admission: provenance, license, CVE checks | Containment |
| P101 | ProtectedSurfaceGuard | Guard for canonical rules, registries, and shared checkouts | Containment |

#### Data & Privacy (DP) — P102-P106

| ID | Name | Description | Layer |
|---|---|---|---|
| P102 | DataLineage | Data lineage: origin, transforms, residency of governed data | Evidence |
| P103 | ConsentManager | Consent lifecycle: grant, scope, revoke, audit | Authority |
| P104 | RetentionEnforcer | Retention-policy enforcement: scheduled purge, legal holds | Containment |
| P105 | TransferGuard | Cross-border/cross-domain data transfer guard | Containment |
| P106 | AIActFRIA | EU AI Act fundamental-rights impact assessment extension | Evidence |

#### Coordination (CO) — P107-P111

| ID | Name | Description | Layer |
|---|---|---|---|
| P107 | OfflineQueueReconciler | Reconciles offline/queued bus messages on reconnect | Infrastructure |
| P108 | SITREPCompiler | Compiles situational reports from bus, git, ledger state | Infrastructure |
| P109 | SourceRegistry | Registry of information sources with trust grading | Infrastructure |
| P110 | InvariantRegistry | Meta-primitive: unified K/D/MA/SL invariant catalog | Authority |
| P111 | TupleTypeRegistry | Registry of tuple types and schemas | Infrastructure |

#### Reasoning & Contract (RC) — P112-P115

| ID | Name | Description | Layer |
|---|---|---|---|
| P112 | ConflictDisclosure | Requires disclosure of reasoning conflicts in outputs | Evidence |
| P113 | AbstentionGate | Gate permitting/requiring abstention on insufficient confidence | Containment |
| P114 | SkillLifecycle | Skill lifecycle: proposal, eval, promotion, retirement | Authority |
| P115 | WorktreeGC | Garbage-collects stale worktrees and review checkouts | Infrastructure |

#### Physical AI (PA) — P116-P118

| ID | Name | Description | Layer |
|---|---|---|---|
| P116 | SimToRealGap | Quantifies and gates simulation-to-reality gap for physical AI | Containment |
| P117 | EmbodimentBoundary | Boundary between simulated and embodied action authority | Containment |
| P118 | SensorIntegrity | Sensor tamper detection and calibration receipts | Evidence |

#### Economic / Formal Methods / Estate / Epistemic — P119-P129

| ID | Name | Description | Layer |
|---|---|---|---|
| P119 | ReputationExchange | Inter-agent reputation scoring with evidence-backed updates | Infrastructure |
| P120 | ModelChecker | Model-checking integration for governance state machines | Evidence |
| P124 | PolicyDataRegistry | Registry lifecycle for policy-as-data (authority_policy.json) | Authority |
| P125 | RegistryDataLifecycle | Lifecycle management for registry data files | Infrastructure |
| P126 | EcosystemObjectRegistry | Registry of docs/ecosystem schema objects | Infrastructure |
| P127 | MCPExposureGovernor | Governs MCP server/tool exposure surface | Authority |
| P129 | TupleInvariantGate | Enforces MA-1..MA-6 epistemic invariants at tuple-write time | Authority |

> **Notes:** P82 was previously mislabeled P44 in `kernel/agent_registry.py` (P44 is Attest); renumbered per operator decision 2026-12-07. Phantom module paths on P32/P33/P39-P43 were replaced with `unbuilt` — the modules never existed. Invariant pairings for candidate P59-P129 entries are intentionally empty pending Batch A/B/C invariant ratification; implemented entries list only their verified existing invariants.

---

## Primitive categories (P1-P129)

| Category | Existing | Implemented expansion | Post-v1.2 | Proposed | Total |
|---|---|---|---|---|---|
| Governance Kernel | 2 (P25, P26) | 4 (P27-P30) | 0 | 1 (P40) | 7 |
| Safety | 4 (P1-P4) | 0 | 0 | 0 | 4 |
| Cost & Budget | 1 (P5) | 0 | 0 | 0 | 1 |
| Risk Management | 0 | 0 | 1 (P58) | 0 | 1 |
| Identity & Auth | 2 (P6, P7) | 2 (P34, P36) | 1 (P48) | 0 | 5 |
| Audit & Compliance | 3 (P8-P10) | 1 (P35) | 5 (P51-P52, P55-P57) | 0 | 9 |
| Reasoning & Contract | 3 (P11-P13) | 0 | 2 (P45, P46) | 0 | 5 |
| Coordination | 3 (P14-P16) | 0 | 0 | 1 (P32) | 4 |
| Behavior & Health | 3 (P17-P19) | 0 | 0 | 1 (P39) | 4 |
| Physical AI | 1 (P20) | 0 | 0 | 0 | 1 |
| Execution Assurance | 1 (P21) | 0 | 1 (P50) | 0 | 2 |
| Error Taxonomy | 3 (P22-P24) | 0 | 0 | 0 | 3 |
| Governance Ecology | 0 | 3 (P31, P37, P38) | 2 (P53-P54) | 1 (P33) | 6 |
| Cryptography | 0 | 0 | 2 (P44, P49) | 0 | 2 |
| Corpus Integration | 0 | 0 | 1 (P47) | 0 | 1 |
| **Total (P1-P58)** | **26** | **10** | **15** | **4** | **55** |

### Expansion categories (P59-P129)

| Category | Implemented | Candidates | Total |
|---|---|---|---|
| Ops & SRE | 0 | 14 (P59-P72) | 14 |
| Governance Meta | 0 | 6 (P73-P78) | 6 |
| Identity & Auth | 1 (P82) | 5 (P79-P81, P83-P84) | 6 |
| Evidence & Assurance | 4 (P85, P94-P96) | 8 (P86-P93) | 12 |
| Safety | 1 (P97) | 4 (P98-P101) | 5 |
| Data & Privacy | 0 | 5 (P102-P106) | 5 |
| Coordination | 0 | 5 (P107-P111) | 5 |
| Reasoning & Contract | 0 | 4 (P112-P115) | 4 |
| Physical AI | 0 | 3 (P116-P118) | 3 |
| Economic | 0 | 1 (P119) | 1 |
| Formal Methods | 0 | 1 (P120) | 1 |
| Estate & Cross-Cutting | 4 (P121-P123, P128) | 4 (P124-P127) | 8 |
| Epistemic & Tuple | 0 | 1 (P129) | 1 |
| **Total (P59-P129)** | **10** | **61** | **71** |

> **Note:** P37 (ApprovalManager, repurposed from Treaty) appears in the Governance Ecology category. Some primitives span multiple categories (e.g., P38 DoctrineAmendment is both Governance Ecology and Governance Kernel), but each primitive is counted once in its primary category. P44-P58 are post-v1.2 additions not counted in the original P1-P40 roadmap numbering; P53-P58 (GDPR Art. 15/17/21/22/30/35 primitives) shipped 2026-09-11 via PR #220.

### Candidates under consideration (P41-P43, not counted in P1-P58 total)

| Category | Candidates |
|---|---|
| Lifecycle Hygiene | 1 (P41) |
| Concept Layer | 1 (P42) |
| Risk Management | 1 (P43) |
| **Candidates total** | **3** |

---

## MCP Server exposure

| Server | Tools | Primitives exposed |
|---|---|---|
| `mcp_server` | 10 | KillSwitch, CircuitBreaker, CostGovernor, AuditLog, ComplianceMapper, HealthProbe |
| `mcp_compliance` | 5 | NIST AI RMF, SOC2, ISO crosswalk, STRIDE, evidence export |
| `mcp_sandbox` | 5 | CapabilityFence, OutputValidator |
| `mcp_identity` | 10 | AgentRegistry, DelegationTokenManager, LamportClock |
| `mcp_agent_monitor` | 12 | BehaviorMonitor, ConvergenceDetector, GovernanceLifecycle, EvolutionLineage |
| `mcp_reasoning` | 10 | ReasoningEngine, SchemaValidator, ContractNetManager |
| `mcp_physical` | 6 | KinematicGovernor, pHRISafetyMonitor |
| **Total** | **58** | — |

---

## See also

- `docs/research/hummbl-primitive-expansion-v0.1.md` — HUAOMP x MTSMU analysis proposing P27-P40
- `docs/research/hummbl-primitive-matrix-v0.1.md` — framework coverage, lifecycle, relationships, admission sub-taxonomy
- `docs/research/ai-framework-taxonomy-v0.1.md` — 26 framework families, 498-framework inventory
- `docs/research/hummbl-primitive-invariant-assessment-2026-09-02.md` — novelty/org/op assessment that motivated K12-K14, family codes, severity tiers, and D7 bypassability fix
- `hummbl_governance/data/*.schema.json` — JSON Schema files for all governed objects
- `hummbl_governance/kernel/invariants.py` — K1-K14 enum definitions, Severity enum, default_severity()
- `hummbl_governance/kernel/doctrine_engine.py` — D1-D7 enum definitions, _is_invariant_amendment() multi-signal detection
- `hummbl_governance/primitive_registry.py` — PrimitiveRegistry (runtime-queryable inventory, O7)
- `hummbl_governance/external_monitor.py` — ExternalMonitor (runtime verification stub, E3)
- `scripts/check_layer_dependencies.py` — layer dependency lint script (O1 enforcement)

---

## Family Codes

Each primitive has a two-letter family code alongside its P-number, implementing organizational pattern O2 (Family-Based Catalog). The family code encodes the category and provides a stable identifier that survives renumbering.

| Code | Category | Example |
|---|---|---|
| GK | Governance Kernel | GK-1 (P25 AdmissionControl) |
| SF | Safety | SF-1 (P1 KillSwitch) |
| CB | Cost & Budget | CB-1 (P5 CostGovernor) |
| IA | Identity & Auth | IA-1 (P6 IdentityRegistry) |
| AC | Audit & Compliance | AC-1 (P8 AuditLog) |
| RC | Reasoning & Contract | RC-1 (P11 ReasoningEngine) |
| CO | Coordination | CO-1 (P14 CoordinationBus) |
| BH | Behavior & Health | BH-1 (P17 RewardMonitor) |
| PA | Physical AI | PA-1 (P20 PhysicalGovernor) |
| EA | Execution Assurance | EA-1 (P21 EAL) |
| ET | Error Taxonomy | ET-1 (P22 Errors) |
| GE | Governance Ecology | GE-1 (P37 ApprovalManager) |
| CR | Cryptography | CR-1 (P44 Attest) |
| CI | Corpus Integration | CI-1 (P47 CorpusAdapter) |
| LH | Lifecycle Hygiene | LH-1 (P41 Retirement, candidate) |
| CL | Concept Layer | CL-1 (P42 ConceptRegistry, candidate) |
| RM | Risk Management | RM-1 (P43 RiskRegister, candidate) |
| OS | Ops & SRE | OS-1 (P59 SLOEngine, candidate) |
| GM | Governance Meta | GM-1 (P73 ReviewGate, candidate) |
| EV | Evidence & Assurance | EV-1 (P85 ExternalMonitor) |
| DP | Data & Privacy | DP-1 (P102 DataLineage, candidate) |
| ES | Estate & Cross-Cutting | ES-1 (P121 OperatorRelease) |
| EC | Economic | EC-1 (P119 ReputationExchange, candidate) |
| FM | Formal Methods | FM-1 (P120 ModelChecker, candidate) |
| EP | Epistemic & Tuple | EP-1 (P129 TupleInvariantGate, candidate) |

Family codes are available at runtime via `PrimitiveRegistry().family_codes()`.

---

## Severity Tiers

Each invariant has a default severity tier that determines the response on violation. This implements organizational pattern O5 (Severity-Tiered Catalog) and replaces the previous binary CRITICAL/non-CRITICAL classification.

| Severity | Response | Invariants |
|---|---|---|
| CRITICAL | KernelPanic, immediate halt | K1, K3, K6, K11, K14 |
| HIGH | KernelPanic, halt or quarantine | K2, K5, K8, K9, K10 |
| MEDIUM | Warning, operator review required | K4, K7, K12 |
| LOW | Log entry, informational | K13 |

Severity can be overridden per-call-site via `KernelPanic(severity=...)`. The default is looked up via `default_severity(invariant)`.

---

## Organizational Layers

Primitives are organized into five layers (organizational pattern O1, Layered Architecture). Import direction flows downward: Infrastructure can import from any layer; Authority can import from Foundation but not from Containment, Evidence, or Infrastructure. Foundation is importable by all layers.

| Layer | Description | Primitives |
|---|---|---|
| Foundation | Shared base modules (errors, schema_validator, _types) — not governance primitives | `errors.py`, `schema_validator.py`, `_types.py` |
| Authority | Primitives that scope what an agent can do | P6, P7, P25, P27, P31, P32, P33, P34, P36, P37, P38, P40, P41, P42, P44, P45, P46, P48, P49, P61, P73, P75, P76, P79, P80, P82, P83, P84, P103, P110, P114, P121, P122, P124, P127, P129 |
| Containment | Primitives that bound what happens when things go wrong | P1, P2, P4, P5, P16, P17, P20, P28, P29, P60, P62, P66, P67, P71, P77, P81, P88, P92, P97, P98, P99, P100, P101, P104, P105, P113, P116, P117, P123 |
| Evidence | Primitives that prove what actually happened | P8, P15, P21, P26, P30, P35, P39, P50, P51, P52, P53, P54, P55, P56, P63, P70, P72, P74, P85, P86, P87, P89, P90, P91, P93, P95, P96, P102, P106, P112, P118, P120, P128 |
| Infrastructure | Utility primitives that support the above | P3, P9, P10, P11, P12, P13, P14, P18, P19, P22, P23, P24, P43, P47, P57, P58, P59, P64, P65, P68, P69, P78, P94, P107, P108, P109, P111, P115, P119, P125, P126 |

Layer dependencies are enforced by `scripts/check_layer_dependencies.py`. The FOUNDATION layer was added 2026-09-02 to resolve 13 cross-layer import violations where authority/containment/evidence modules needed `schema_validator` and `errors` (previously misclassified as infrastructure).
