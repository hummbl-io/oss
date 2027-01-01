# hummbl-governance

**Give your AI agent a spending limit.** Set a daily budget, check it before each call, and stop when it runs out.

[![PyPI](https://img.shields.io/pypi/v/hummbl-governance)](https://pypi.org/project/hummbl-governance/)
[![Python](https://img.shields.io/pypi/pyversions/hummbl-governance)](https://pypi.org/project/hummbl-governance/)
[![License](https://img.shields.io/badge/license-MIT_OR_Apache--2.0-blue)](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/LICENSE)

[![Demo: tasks one to four run, then task five is denied because the budget is used up](https://raw.githubusercontent.com/hummbl-io/oss/main/packages/python/hummbl-governance/docs/budget-stop.svg)](https://github.com/hummbl-io/oss/releases/download/demo-budget-stop-2026-10-07/budget-stop-1080p.mp4)

*Click the picture for a 56-second video.*

```bash
pip install hummbl-governance
```

Needs Python 3.11 or newer. No account or API key, and no third-party packages.

## Try it

Copy this into a file and run it. It makes no real API calls.

```python
from hummbl_governance import CostGovernor

budget = CostGovernor(":memory:", soft_cap=0.50, hard_cap=1.00)  # US dollars per day

for step in range(1, 100):
    if budget.check_budget_status().decision == "DENY":
        print(f"Stopped before step {step}: the budget is used up")
        break
    # Call your model here, then record what the call cost.
    budget.record_usage(
        provider="openai", model="gpt-4", tokens_in=1000, tokens_out=500, cost=0.25
    )
    print(f"Step {step} done")
```

```text
Step 1 done
Step 2 done
Step 3 done
Step 4 done
Stopped before step 5: the budget is used up
```

To use it for real:

- **Save the total.** Replace `":memory:"` with a file name such as `"costs.db"`, so a restart does not reset it.
- **Record the real cost.** You pass in what each call cost. The library does not read your provider's bill.
- **Check before every call.** The library gives the answer, and your code has to stop. One expensive call can still go over the cap, because its cost is recorded afterwards.

The next release adds `try_spend()`, which refuses a known amount *before* the money is spent. It is on `main` but not in 1.6.0.

Using CrewAI, LangChain, AutoGen or the OpenAI API? See the [integration examples](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/docs/integrations/README.md). To see the demo above run, follow the [budget-stop guide](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/examples/BUDGET_STOP_DEMO.md).

**Did it work for you?** [Open an issue](https://github.com/hummbl-io/oss/issues) and tell us what you were trying to do, even if it was confusing.

## What else it does

Use only the parts you need. Each one works without the others.

| If you need to | Use |
|---|---|
| Tell every agent to stop (each one has to check the switch) | `KillSwitch` |
| Stop calling an API that keeps failing | `CircuitBreaker` |
| Limit what one agent can hand to another | `DelegationTokenManager` |
| Keep a record of what agents did | `AuditLog` |
| Check agent output for personal data or prompt injection | `OutputValidator` |
| Collect evidence for SOC2 or GDPR | `ComplianceMapper` |

```python
from hummbl_governance import CircuitBreaker, KillSwitch, KillSwitchMode
from hummbl_governance.circuit_breaker import CircuitBreakerOpen


def failing_api():
    raise ConnectionError("service is down")


breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=10.0)
for attempt in range(1, 5):
    try:
        breaker.call(failing_api)
    except CircuitBreakerOpen:
        print(f"Attempt {attempt}: not sent, the circuit breaker is open")
    except ConnectionError:
        print(f"Attempt {attempt}: failed")

switch = KillSwitch()
switch.engage(KillSwitchMode.HALT_ALL, reason="API is down", triggered_by="monitor")
print("Agents may run:", switch.check_task_allowed("data_export")["allowed"])
```

The package has 61 implemented primitives in total. They are [listed below](#all-61-implemented-primitives).

## Before you rely on it

- The package is classified **Alpha**. Test it against your own risk and security needs.
- The compliance and OWASP mappings are engineering aids, not certification.
- Test counts and other public statements are tracked in [docs/public-claims.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/docs/public-claims.md).

**For researchers:** signed receipts, budget caps and halt gates can serve as experimental controls for AI pipelines. Start with the [scientific verification example](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/examples/scientific_verification_harness.py).

## Architecture

```mermaid
graph TD
    A[Agent Action] --> B{KillSwitch}
    B -->|ALLOWED| C{CircuitBreaker}
    C -->|CLOSED| D[External API]
    C -->|OPEN| E[Fast Fail]
    D --> F{CostGovernor}
    F -->|UNDER BUDGET| G[Execute]
    F -->|OVER BUDGET| H[Block + Audit]
    G --> I[AuditLog]
    H --> I
    I --> J[ComplianceMapper]
    J --> K[SOC2 / GDPR / NIST Report]
```

[![Tested on](https://img.shields.io/badge/Tested%20on-Ubuntu%2024.04-blue)]()
[![Architecture](https://img.shields.io/badge/Architecture-x86__64%20%7C%20ARM64-brightgreen)]()

## Features

- **61 implemented governance primitives** (129 tracked total: 61 implemented, 4 proposed, 64 candidate — see [PRIMITIVES.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/PRIMITIVES.md)) covering safety, cost, identity, compliance, reasoning, coordination, physical-AI, execution assurance, and governance Kernel
- **Dated CI receipts, not a current main count.** Run 34610754121 (11 Sep 2026) reported 3,479 passed and 16 skipped. The v1.5.1 tag receipt is 3,497 passed and 16 skipped on the Python 3.11 job (run 36335061489, 27 Sep 2026). See [docs/public-claims.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/docs/public-claims.md).
- **Zero third-party Core runtime dependencies** -- one first-party runtime dependency (`hummbl-tuples`); everything else is Python stdlib, so no third-party pip conflicts
- **Thread-safe** -- all modules use appropriate locking primitives
- **Independently importable** -- use only the modules you need
- **Experimental sandbox lifecycle contracts** -- closed schemas and fail-closed bundle validation for profiles, leases, checkpoints, receipts, and host-controlled kill switches; [validation is not runtime isolation](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/docs/standards/SANDBOX_LIFECYCLE_CONTRACT_V0.1.md)
- **Classifiers** declare Python 3.11–3.13 (PyPI metadata fetched 2026-11-21). Public oss CI also runs 3.14; GAP-003 closed on 2026-09-11 for run 34610754121 — see [docs/public-claims.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/docs/public-claims.md). That closure is not a current-main count.

## governance.yml

Every HUMMBL package ships a `governance.yml` file declaring its governance posture — safety controls, cost limits, compliance frameworks, and build provenance. This is the first-class metadata artifact for the HUMMBL ecosystem.

```yaml
# hummbl_governance/governance.yml (shipped in the wheel)
package:
  name: hummbl-governance
  version: 1.6.0
  license: MIT OR Apache-2.0

safety:
  kill_switch:
    supported: true
    default_mode: DISENGAGED
    modes_available: [DISENGAGED, HALT_NONCRITICAL, HALT_ALL, EMERGENCY]

cost:
  cost_governor:
    supported: true
    soft_cap_usd: 50.0
    hard_cap_usd: 100.0

provenance:
  build_system: github-actions
  trusted_publishing: true
  dependencies: one first-party (hummbl-tuples>=0.2.2); zero third-party
  tests: 2463  # shipped file still records this older receipt; see the note below
```

The sample's `tests` value matches `hummbl_governance/governance.yml` in this tree, which still records 2,463. That is an older receipt. The published v1.5.1 tag receipt is 3,497 passed and 16 skipped on run 36335061489.

Read it at runtime (the file is human-readable YAML; parse with PyYAML if available, or read as text):

```python
from importlib.resources import files

text = (files("hummbl_governance") / "governance.yml").read_text(encoding="utf-8")
# Parse with yaml.safe_load(text) if PyYAML is installed
# Or just inspect the raw YAML — it's designed to be human-readable
```

Every HUMMBL PyPI package includes `governance.yml` inside its wheel, giving consumers a machine- and human-readable statement of the package's declared governance posture.

## All 61 Implemented Primitives

### Core Primitives (26)

| Module | Description |
|--------|-------------|
| `kernel` | Governance operating system — receipts, identity, roles, laws, evidence, sequence, authority, schedule |
| `kill_switch` | Emergency halt system with 4 graduated modes (DISENGAGED, HALT_NONCRITICAL, HALT_ALL, EMERGENCY) |
| `circuit_breaker` | Automatic failure detection and recovery across 3 states (CLOSED, HALF_OPEN, OPEN) |
| `cost_governor` | Budget tracking with soft/hard caps and ALLOW/WARN/DENY decisions |
| `delegation` | HMAC-SHA256 signed capability tokens for agent delegation chains |
| `audit_log` | Append-only JSONL governance audit log with rotation and retention |
| `identity` | Agent registry with configurable aliases, trust tiers, and canonicalization |
| `schema_validator` | Stdlib-only JSON Schema validator (Draft 2020-12 subset) with top-level `ValidationError` export |
| `coordination_bus` | Append-only TSV message bus with file locking. Includes helpers to sign and verify messages; the bus does not call them for you |
| `compliance_mapper` | Map governance traces to SOC2, GDPR, and OWASP controls |
| `health_probe` | Composable health probe framework with latency tracking |
| `output_validator` | Rule-based content validation for agent outputs (PII detection, injection detection, blocklists) |
| `capability_fence` | Soft sandbox enforcing capability boundaries per agent role |
| `stride_mapper` | Map agent interactions to STRIDE threat categories with mitigation suggestions |
| `lifecycle` | NIST AI RMF orchestrator composing kill switch, circuit breaker, cost governor, and audit log |
| `contract_net` | Market-based task allocation protocol for multi-agent systems |
| `convergence_guard` | Detect instrumental convergence patterns in agent behavior |
| `reward_monitor` | Behavioral drift and reward gaming detector |
| `lamport_clock` | Hardened logical clock for causal ordering of distributed agent events (v0.5.0) |
| `reasoning` | Structured governance reasoning engine with rule application, conflict detection, and decision tracing |
| `eal` | Execution Assurance Layer -- Arbiter-verified code quality in execution receipts |
| `physical_governor` | Kinematic constraints and pHRI safety modes for physical-AI deployments |
| `errors` | `HummblError`, `FailureMode`, and `fm_to_errors()` -- typed error taxonomy |
| `failure_modes` | Structured failure mode catalog with classification and error cross-reference |
| `evolution_lineage` | In-memory lineage tracking for eAI variants with drift detection |
| `ValidationError` | Top-level exception for schema validation failures (exported from `schema_validator`) |

### Expansion & Post-v1.2 Primitives (25)

Shipped after the original 26 (v1.3–v1.5); see [PRIMITIVES.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/PRIMITIVES.md) for the full canonical reference, including the 4 proposed and 3 candidate primitives not counted here.

| ID | Module | Invariant | Description |
|----|--------|-----------|-------------|
| P27 | `kernel.canon_registry` | D5 | Governs promotion from draft to canonical status (6 levels) |
| P28 | `kernel.rollback` | K9 | Enforces reversibility: every HIGH or CRITICAL change through the mutation gate declares a rollback path, or an approver accepts that it cannot be undone |
| P29 | `kernel.recovery_verifier` | K10 | Checks a recovery record for root cause, evidence and operator approval when your application calls it. The kill switch does not call it |
| P30 | `kernel.receipt_integrity_monitor` | K11 | Detects receipt sequence gaps, hash chain breaks, out-of-order timestamps and, through the Kernel, invalid signatures |
| P31 | `kernel.contestability` | D6 | Allows affected parties to flag AI-mediated decisions for human review |
| P34 | `kernel.authority_sweeper` | K6 | Sweep validation for expired authority grants |
| P35 | `regulator_export` | D5 | Produces compliance evidence in regulator-accepted formats (7 formats, 8 frameworks) |
| P36 | `kernel.trust_adjuster` | K3 | Evidence-backed trust-tier reductions |
| P37 | `approval` | D6 | Human-in-the-loop approval gate with risk tiers |
| P38 | `kernel.doctrine_amendment` | D7 | Governs changes to invariants themselves |
| P44 | `attest` | K3 | MCP server identity attestation and policy compliance verification |
| P45 | `contract_enforcement` | K6 | Cross-repo contract enforcement layer |
| P46 | `cross_repo_contract` | K6 | Cross-repository contract validation standard |
| P47 | `corpus_adapter` | — | Bridges receipts to unified-framework corpus formats |
| P48 | `delegation_context` | K6 | Immutable delegation context with depth and scope attenuation |
| P49 | `envelope_cryptosystem` | K3 | Hardened cryptographic sync router for operator-held key management |
| P50 | `primitives/merkle_anchor` | K11 | CT-style Merkle anchoring with signed tree heads |
| P51 | `transition_receipt` | K1 | Transition receipts for governed agent/tool execution |
| P52 | `tool_audit` | K1 | Tool-call audit hook for AI agent integrations |
| P53 | `human_review_gate` | K1 | GDPR Art. 22(3) pre-decision human review checkpoint for automated decisions |
| P54 | `contestation_handler` | K1 | Data-subject-facing workflow to contest automated decisions (GDPR Art. 21/22) |
| P55 | `dsar_handler` | K1 | End-to-end Data Subject Access Request workflow (GDPR Art. 15) |
| P56 | `redaction_engine` | K1 | Deterministic pseudonymisation via hash-placeholder substitution (GDPR Art. 17) |
| P57 | `records_of_processing` | — | Assembles an Article 30-formatted Record of Processing Activities |
| P58 | `dpia_generator` | — | Assembles a GDPR Art. 35 Data Protection Impact Assessment document |

### Registered Expansion Primitives (10)

Existing modules registered under the P59–P129 expansion taxonomy (see [PRIMITIVES.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/PRIMITIVES.md) for full details and the 64 candidate slots):

| ID | Module | Invariant | Description |
|----|--------|-----------|-------------|
| P82 | `kernel.agent_registry` | K3 | Append-only JSONL tracking for fleet agents |
| P85 | `external_monitor` | — | TeSSLa-style temporal-invariant monitor for runtime verification |
| P94 | `kernel.model_registry` | — | Registry of models, versions, and evaluation status for governed model selection |
| P95 | `kernel.training_receipt` | — | Receipt attesting training-data provenance and process for governed models |
| P96 | `benchmark` | — | Benchmark and statistical evaluation harness |
| P97 | `sandbox_contracts` | K6 | Fail-closed worker sandbox contracts |
| P121 | `operator_release` | — | Interactive operator-only kill-switch disengage gate requiring TTY confirmation and credential verification |
| P122 | `api_server` | K6 | Governs the governance HTTP API surface: auth, scope, and request validation |
| P123 | `tools` | — | CI enforcement linters (`adr_lint`, `fleet_verify`, `provenance_lint`, `vendor_ip_risk_lint`) |
| P128 | `gitops_evidence` | K1 | GitOps deployment evidence and probe receipts for governed infrastructure changes |

## Runnable Examples

Start with the [budget-stop demo and captioned video](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/examples/BUDGET_STOP_DEMO.md):
four synthetic tasks run, then the cooperative runner obeys `DENY` before task
five. No API keys or real charges; the guide explains the accounting limits.

Every primitive has a standalone example in `examples/`. Each runs with just `python examples/<name>.py` -- no setup, no config.

| Example | Primitive | What it shows |
|---------|-----------|---------------|
| `kill_switch_modes.py` | KillSwitch | 4 graduated halt modes |
| `circuit_breaker_wrap.py` | CircuitBreaker | 3-state failure recovery |
| `cost_governor.py` | CostGovernor | Soft/hard budget caps |
| `delegate_task.py` | DelegationToken | HMAC-signed agent delegation |
| `audit_log.py` | AuditLog | Append-only governance log |
| `agent_registry.py` | AgentRegistry | Identity + trust tiers |
| `schema_validator.py` | SchemaValidator | Stdlib JSON Schema validation |
| `compliance_mapper.py` | ComplianceMapper | SOC2/GDPR evidence mapping |
| `health_probe.py` | HealthProbe | Composable health checks |
| `output_validator.py` | OutputValidator | Content safety filtering |
| `capability_fence.py` | CapabilityFence | Role-based capability boundaries |
| `stride_mapper.py` | StrideMapper | STRIDE threat analysis |
| `lifecycle.py` | GovernanceLifecycle | NIST AI RMF orchestration |
| `contract_net.py` | ContractNetManager | Multi-agent task allocation |
| `convergence_guard.py` | ConvergenceGuard | Instrumental convergence detection |
| `behavior_monitor.py` | BehaviorMonitor | Behavioral drift detection |
| `lamport_clock.py` | LamportClock | Distributed causal ordering |
| `reasoning.py` | ReasoningEngine | Structured governance reasoning |
| `eal.py` | EAL | Execution assurance |
| `physical_governor.py` | KinematicGovernor | Physical-AI safety limits |
| `errors.py` | HummblError | Typed error taxonomy |
| `failure_modes.py` | FailureMode | Failure classification |
| `evolution_lineage.py` | EvolutionLineage | eAI variant lineage tracking |
| `agent_runner.py` | -- | End-to-end agent with governance stack |
| `failure_injection.py` | -- | Chaos testing with kill switch + circuit breaker |

Run them all:

```bash
for f in examples/*.py; do echo "=== $f ==="; python "$f"; done
```

## OWASP Top 10 for Agentic Applications (2026) Engineering Mapping

The table below maps hummbl-governance primitives to the [OWASP Top 10 for Agentic Applications](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/). This is an engineering evidence map, not a third-party certification or attestation. Most rows below link to a primitive and its test suite; ASI04 is a supply-chain posture row for the package runtime surface.

| OWASP Risk | Primitive(s) | Tests | How |
|------------|-------------|-------|-----|
| **ASI01** Agent Goal Hijack | [`KillSwitch`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/kill_switch.py) | [kill switch tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_kill_switch.py) | 4-mode graduated shutdown (DISENGAGED → EMERGENCY). Survives process restart. Stops hijacked agents mid-execution. |
| **ASI02** Tool Misuse | [`CapabilityFence`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/capability_fence.py) | [capability fence tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_capability_fence.py) | Allowlist/blocklist enforcement per tool. Agents cannot invoke tools outside their granted capabilities. |
| **ASI03** Identity & Privilege Abuse | [`DelegationTokenManager`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/delegation.py), [`AgentRegistry`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/identity.py) | [delegation tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_delegation.py) + [identity tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_identity.py) | HMAC-signed scoped tokens. Identity registry with trust tiers and alias canonicalization. |
| **ASI04** Supply Chain | Zero third-party runtime dependencies | — | A runtime surface of stdlib plus one first-party dependency keeps transitive third-party exposure at zero. Package, build, publishing, CI, and optional/test tooling still require normal supply-chain review. |
| **ASI05** Unexpected Code Execution | [`OutputValidator`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/output_validator.py), [`InjectionDetector`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/output_validator.py) | [output validator tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_output_validator.py) | Prompt injection detection, blocked-term filtering, and content validation before agent output reaches downstream systems. |
| **ASI06** Memory & Context Poisoning | [`BusWriter`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/coordination_bus.py), [`AuditLog`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/audit_log.py) | [coordination bus tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_coordination_bus.py) + [audit log tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_audit_log.py) | Append-only message bus, with helpers to sign and verify messages. Audit log entries can be HMAC-signed, so a changed entry can be detected with `verify_entry`. |
| **ASI07** Insecure Inter-Agent Comms | [`LamportClock`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/lamport_clock.py), [`ContractNetManager`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/contract_net.py) | [lamport clock tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_lamport_clock.py) + [contract net tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_contract_net.py) | Hardened logical clocks for causal ordering. Contract Net protocol for structured multi-agent task allocation with bid verification. |
| **ASI08** Cascading Failures | [`CircuitBreaker`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/circuit_breaker.py), [`HealthProbe`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/health_probe.py) | [circuit breaker tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_circuit_breaker.py) + [health probe tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_health_probe.py) | CLOSED/HALF_OPEN/OPEN state machine isolates failing components. Health probes detect degradation before cascade. |
| **ASI09** Human-Agent Trust Exploitation | [`ReasoningEngine`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/reasoning.py), [`ComplianceMapper`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/compliance_mapper.py) | [explain tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_explain.py) + [compliance mapper tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_compliance_mapper.py) | Structured decision traces explain *why* a governance decision was made. Compliance mapping to NIST/ISO provides external validation anchor. |
| **ASI10** Rogue Agents | [`BehaviorMonitor`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/reward_monitor.py), [`GovernanceLifecycle`](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/hummbl_governance/lifecycle.py) | [reward monitor tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_reward_monitor.py) + [lifecycle tests](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/tests/test_lifecycle.py) | Jensen-Shannon divergence detects behavioral drift from baseline. When a registry is wired, `authorize()` fails closed for unknown agents (`agent:unknown`); suspended/retired stay denied. |

**Current posture:** 61 implemented primitives, 7 MCP server entry points, and zero third-party Core runtime dependencies. Public oss CI run [34610754121](https://github.com/hummbl-io/oss/actions/runs/34610754121) (11 Sep 2026, commit 77854dd) reported 3,479 passed and 16 skipped, with coverage collected (no percentage published). The v1.5.1 tag receipt is 3,497 passed and 16 skipped on the Python 3.11 job ([run 36335061489](https://github.com/hummbl-io/oss/actions/runs/36335061489)). Neither figure is the current main count or a production-use receipt. See [docs/public-claims.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/docs/public-claims.md).

For the formal governance primitive underlying all 10 mitigations, see [The Governance Tuple](https://doi.org/10.5281/zenodo.19646940) (Bowlby, 2026).

## Research

The evidence base behind hummbl-governance is documented in the AI Slop Crisis research corpus (migrating to the [HUMMBL OSS monorepo](https://github.com/hummbl-io/oss)):

- **Why Libraries, Not Platforms** -- the architectural thesis behind stdlib-only, independently importable governance primitives
- **Vendor Comparison Table** -- how hummbl-governance compares to platform-locked alternatives across dependency count, modularity, and compliance coverage

## Newsletter

Subscribe to the **HUMMBL Slop Tracker** for monthly AI governance intelligence: [hummbl.substack.com](https://hummbl.substack.com)

Read [Issue #1](https://hummbl.substack.com/p/issue-1) for the inaugural edition.

## FAQ

### How do I add a kill switch to my AI agent system?

Install hummbl-governance and use the `KillSwitch` class. It provides 4 graduated modes: `DISENGAGED` (normal operation), `HALT_NONCRITICAL` (stop non-essential tasks), `HALT_ALL` (stop everything except monitoring), and `EMERGENCY` (immediate full shutdown). Call `ks.check_task_allowed("task_name")` before each agent action.

```python
from hummbl_governance import KillSwitch, KillSwitchMode

ks = KillSwitch()
ks.engage(KillSwitchMode.HALT_NONCRITICAL, reason="High error rate", triggered_by="monitor")
```

### How do I track AI API costs and enforce budget limits?

Use `CostGovernor` with soft and hard caps. Record each API call with `record_usage()`, then call `check_budget_status()` to get an ALLOW, WARN, or DENY decision. The soft cap triggers warnings. Your code has to ask and then stop; the library cannot block a payment by itself.

```python
from hummbl_governance import CostGovernor

gov = CostGovernor(":memory:", soft_cap=50.0, hard_cap=100.0)
gov.record_usage(provider="openai", model="gpt-4", tokens_in=500, tokens_out=200, cost=0.02)
print(gov.check_budget_status().decision)  # ALLOW, WARN or DENY
```

From the next release (not in 1.6.0), ask first when you know the cost in advance. `try_spend()` refuses an amount that would take the day over the hard cap:

```py
decision = gov.try_spend(12.00, "lunch order")
if decision:
    ...  # make the payment; if it fails, call gov.release_spend(decision.record_id)
```

### How do I implement delegation tokens for multi-agent AI systems?

Use `DelegationTokenManager` to create HMAC-SHA256 signed tokens that grant specific operations to specific agents. Tokens are scoped by issuer, subject, allowed operations, and an optional binding to a task and contract. Validate tokens before executing delegated actions.

```python
from hummbl_governance import DelegationTokenManager
from hummbl_governance.delegation import TokenBinding

mgr = DelegationTokenManager(secret=b"shared-secret")
token = mgr.create_token(
    issuer="orchestrator", subject="worker", ops_allowed=["read", "write"], binding=TokenBinding("task-1", "contract-1")
)
valid, error = mgr.validate_token(token)
```

### Does hummbl-governance work without any third-party packages?

Yes. Every runtime module uses only Python stdlib (3.11+), except the tuple bridge, which imports the first-party `hummbl-tuples` package from this monorepo — the single entry in the `dependencies` list in `pyproject.toml` (`hummbl-tuples>=0.2.2`). There are no third-party runtime dependencies. Test dependencies are isolated under `project.optional-dependencies.test` in `pyproject.toml`. This means no third-party dependency conflicts, a minimal transitive dependency surface, and fast installs.

### How do I generate compliance evidence for SOC2 or GDPR from my AI system?

Use `ComplianceMapper` to map governance audit log entries to compliance framework controls. It reads the `governance-*.jsonl` audit files written to your governance directory and produces a `ComplianceReport` linking each governance event to the relevant SOC2, GDPR, or OWASP control. Use `StrideMapper` for threat-level analysis of agent interactions.

```python
from hummbl_governance import ComplianceMapper

mapper = ComplianceMapper(governance_dir="governance")
report = mapper.generate_soc2_report(days=7)   # ComplianceReport

# Also available: generate_gdpr_report, generate_owasp_report,
# generate_nist_rmf_report, generate_eu_ai_act_report,
# generate_iso27001_report, generate_iso42001_report, generate_nist_csf_report
```

## Multi-Agent Example

Delegation tokens and agent identity for multi-agent systems:

```python
from hummbl_governance import DelegationTokenManager, AgentRegistry
from hummbl_governance.delegation import TokenBinding

# Agent registry: identity + trust tiers
registry = AgentRegistry()
registry.register_agent("orchestrator", trust="high")
registry.register_agent("worker-1", trust="medium")
registry.add_alias("orch-1", "orchestrator")
registry.canonicalize("orch-1")  # -> "orchestrator"

# Delegation tokens: HMAC-signed, scoped, with an expiry
mgr = DelegationTokenManager(secret=b"shared-secret")
token = mgr.create_token(
    issuer="orchestrator",
    subject="worker-1",
    ops_allowed=["read", "write"],
    binding=TokenBinding("task-1", "contract-1"),
)
valid, error = mgr.validate_token(token)  # (True, None)

# Worker can now prove it's authorized for "read"/"write" on "task-1"
# Token is tamper-evident — any modification invalidates the signature
```

## MCP Servers

<!-- mcp-name: io.github.hummbl-io/hummbl-governance -->

hummbl-governance ships three [Model Context Protocol](https://modelcontextprotocol.io/) servers that expose governance primitives as tools to any MCP-compatible client (Claude Code, Claude Desktop, etc.).

### hummbl-governance (core)

```json
{
  "mcpServers": {
    "hummbl-governance": {
      "command": "hummbl-governance-mcp",
      "env": {
        "GOVERNANCE_STATE_DIR": "/path/to/state",
        "GOVERNANCE_SOFT_CAP": "4",
        "GOVERNANCE_HARD_CAP": "5"
      }
    }
  }
}
```

**Set your own limit** (from the next release, not in 1.6.0). Both amounts are US dollars per day:

- `GOVERNANCE_HARD_CAP` returns `DENY` once spending reaches it. The default is 100.
- `GOVERNANCE_SOFT_CAP` returns `WARN` from 80% of this amount. The default is 50, or the hard
  cap if that is lower.

Write plain dollars, such as `5` or `12.50`. A blank value counts as not set. The server will
not start on any other form, or if the soft cap is above the hard cap. An agent
cannot change the limit with a tool, but it still has to record each cost and stop at `DENY`.

**9 tools:** `governance_status`, `kill_switch_status`, `kill_switch_engage`, `circuit_breaker_status`, `cost_budget_check`, `cost_record_usage`, `audit_query`, `compliance_report`, `health_check`

Kill-switch release is unavailable over MCP or the general REST API. Core
release defaults to denied and requires a separately protected operator control
process with verified credentials and explicit confirmation. Engagement cannot
weaken an existing halt. See [operator release and migration](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/docs/OPERATOR_RELEASE.md).


### hummbl-compliance

```json
{
  "mcpServers": {
    "hummbl-compliance": {
      "command": "python",
      "args": ["/path/to/hummbl-governance/mcp_compliance.py"],
      "env": {
        "GOVERNANCE_AUDIT_DIR": "/path/to/audit"
      }
    }
  }
}
```

**5 tools:** `nist_map_controls`, `soc2_assess`, `iso_crosswalk`, `stride_analysis`, `compliance_evidence_export`

### hummbl-sandbox

```json
{
  "mcpServers": {
    "hummbl-sandbox": {
      "command": "python",
      "args": ["/path/to/hummbl-governance/mcp_sandbox.py"],
      "env": {
        "SANDBOX_STATE_DIR": "/path/to/sandbox"
      }
    }
  }
}
```

This server is part of `hummbl-governance` and is launched through the
`hummbl-sandbox-mcp` entry point. It is not related to the third-party npm
package named `agent-sandbox`.

**5 tools:** `sandbox_create`, `sandbox_check`, `sandbox_validate_output`, `sandbox_status`, `sandbox_destroy`

All three servers use stdio JSON-RPC and have zero third-party dependencies.

## Design Principles

- **Zero third-party runtime dependencies** -- Python stdlib (3.11+) plus one first-party dependency (`hummbl-tuples`)
- **Thread-safe** -- all modules use appropriate locking
- **Configurable** -- no hardcoded agent names or paths
- **Independently importable** -- each module works standalone

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[test]"
python -m pytest tests/ -v
```

## HUMMBL Ecosystem

**HUMMBL** = **H**ighly **U**seful **M**ental **M**odel **B**ase **L**anguage. Base120 (120 mental models across 6 transformation families) is the "Base Language" for reasoning.

This package is part of the [HUMMBL](https://hummbl.io) cognitive AI architecture. Public packages are consolidating into the [HUMMBL OSS monorepo](https://github.com/hummbl-io/oss). Related packages:

| Package | Purpose |
|---------|---------|
| `hummbl-governance` | Governance primitives for AI agent orchestration (this package) |
| `hummbl-bus` | Secure append-only TSV coordination bus for multi-agent systems |
| `hummbl-cognition` | Cognitive Ledger Protocol (CLP) and Open Brain server |
| `hummbl-tuples` | HUMMBL Typed Tuples governance model |
| `hummbl-bif` | Batch Ingestion Framework for technical knowledge acquisition |

**Sponsorship boundary.** The canonical draft sponsorship policy (in the HUMMBL OSS monorepo) does not sell support, priority, favorable findings, or roadmap control. Sponsorship is not active until its documented launch gates pass.

## Links

- [PyPI](https://pypi.org/project/hummbl-governance/)
- [GitHub (OSS monorepo)](https://github.com/hummbl-io/oss)
- [hummbl.io](https://hummbl.io)
- [Linktree](https://linktr.ee/hummbl)
- [HUMMBL Slop Tracker (Substack)](https://hummbl.substack.com)
- [Bridge Method Diagnostic — paid 1-on-1 advisory, $400](https://hummbl.io/services#bridge-diagnostic)

## License

MIT OR Apache-2.0, at your option. See [LICENSE](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/LICENSE), [LICENSE-MIT](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/LICENSE-MIT) and [LICENSE-APACHE](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/LICENSE-APACHE). Copyright 2026 Reuben Bowlby.


---

## Author

**Reuben Bowlby** — Founder, [HUMMBL](https://github.com/hummbl-io)

- GitHub: [@hummbl-io](https://github.com/hummbl-io)
- X/Twitter: [@rpbx429](https://x.com/rpbx429)
- LinkedIn: [reuben-bowlby](https://www.linkedin.com/in/reuben-bowlby/)
- Website: [hummbl.io](https://www.hummbl.io)
