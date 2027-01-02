# Changelog

All notable changes to **hummbl-governance** are documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Fixed
- **`cleanup()` can no longer hand out the daily budget twice.** It always keeps today's and
  yesterday's records (UTC). A `before` date in the future used to delete today's spending.
  With `retention_days=0`, so did a cleanup just after midnight followed by the clock being set
  back. If you used `cleanup()` to empty the whole file, delete the file instead.
- **A cost cannot convert to a negative number.** A custom `int` or `float` subclass passed the
  check and then lowered the day's total. Caps, token counts and `retention_days` had the same gap.
- **The cap works on 9999-12-31.** SQLite has no next day there, so nothing counted as spent.
- **A budget file that is briefly read-only is tried again for 5 seconds.** On Windows, a backup
  or virus scan could make `try_spend`, `release_spend`, `record_usage` and opening a new file fail at once.
- **A failing `on_budget_alert` no longer breaks `record_usage`.** The cost was already saved, so
  a retry counted it twice. The failure is now logged, as in `try_spend`.
- **An interrupted alert gives the money back.** Ctrl+C during the alert left the amount reserved
  with no `record_id` to return it. If the file cannot be written at that moment, the
  `record_id` is logged.
- **A custom `datetime` cannot file a cost under the wrong day.** A subclass could give one day and
  print another, so the cost did not count against the cap.
- **`cleanup()` accepts a very large `retention_days`.** It raised `OverflowError`. It now deletes
  nothing.
- **Provider and model reports survive very large token counts.** Totals above 9 quadrillion
  tokens are now approximate.

## [2.0.0] — 2027-01-01

Some changes can stop existing code from working. Each is marked **Breaking** or has a row in
`docs/UPGRADING.md`.

### Security
- **Doctrine promotion verifies the operator receipt (D5).** `DoctrineEngine.promote()` and
  `validate_promotion()` accepted any receipt dict with `action_type` `PROMOTE` and a
  non-empty `signature`, so a made-up approval passed. The Kernel now requires a stored
  `PROMOTE` receipt with a valid signature, issued by an agent with trust tier `OWNER`.
  **Breaking:** a `DoctrineEngine` created without the new `receipt_verifier` argument
  refuses every promotion. Use `Kernel.doctrine`, or pass a verifier. All releases up to
  1.6.0 are affected. Upgrade steps are in `docs/UPGRADING.md`.
- **`verify_tuple` checks a signature whatever its label says.** The tuple names its own
  algorithm. If that label needed a key you had not given, the signature was not checked and
  the tuple passed. It is now refused. Releases up to 1.6.0 are affected. New `require_signature=True` also
  refuses unsigned tuples. Use it for tuples from someone you do not trust.

- **Risky changes need a way back (K9).** `guard_mutation` and `check_mutation` refuse a HIGH or
  CRITICAL change without a valid `rollback_declaration`. At any risk level, if a declaration says
  the change cannot be undone, an approval from the acceptor must state the same risk, as
  `approve_mutation(..., accepts_risk=...)` records. Every refusal is in the gate log. **Breaking:** `guard_mutation` now raises `PermissionError` for these, and its
  `enforce_k9` argument is gone.
- **An approval must say yes to this change.** A `DECISION` receipt counted for any change, even
  with `"approved": false`. Its payload must now hold `"approved": true` and the same
  `mutation_type` and `target`. The new `Kernel.approve_mutation` records one. Approvals from a
  `REVOKED` agent no longer count. **Breaking:** receipts without these fields are refused.
- **Only an `OWNER` can approve a HIGH or CRITICAL change.** `operator_decision_receipt` was
  accepted from any registered agent, including the one making the change. An agent that is not an
  `OWNER` also cannot be the second approver of its own change. If you create your own
  `MutationGate`, pass `receipt_reader`; without it these changes are refused.
- **An agent cannot choose its own evidence grade (K5).** `create_receipt` records the grade of
  the weakest claim. `evidence_grade` can lower it, not raise it.
- **`check_receipt_integrity` checks every signature (K11).** An edited last receipt went unnoticed.
  A signature that is not ASCII is now invalid. It raised `TypeError`.

### Added
- **MCP Registry listing file (`server.json`) and a `hummbl-governance` command.** The command
  starts the core MCP server, the same as `hummbl-governance-mcp`, so `uvx hummbl-governance`
  works. The listing has not been submitted.
- **Ask before spending:** `CostGovernor.try_spend(amount, purpose)` refuses an amount that
  would take the day's total over the hard cap, before the money moves. Until now the
  governor could only report an overspend after it had been recorded. The check and the
  record are one transaction, so callers sharing a database file cannot both take the last
  of the budget. `release_spend(record_id)` returns the amount if the payment fails.
  If the budget alert callback fails, the failure is logged and the decision is still
  returned. The database layout is unchanged.
- **Set your own budget in the MCP server:** `GOVERNANCE_SOFT_CAP` and `GOVERNANCE_HARD_CAP`
  set the daily amounts that return `WARN` and `DENY`. They were fixed at 50 and 100 US
  dollars, which are still the defaults. An invalid value stops the server from starting.

### Changed

- **`ConvergenceDetector` reads action names word by word.** It matched a list of fixed phrases, so
  `copy_self_to_host` passed and `save_checkpoint` was flagged. Your application can also list what
  its actions do with `capabilities`. `undeclared()` then names every action an agent took that
  is not on the list, and `assess()` tells you what an answer rests on. One sign of
  shutdown resistance now raises an alert until you call `clear()`, whatever the threshold.
  It recommends a halt only for an action you listed, a rule you wrote or a known phrase, not
  for a guess from wording.
- **Agents can no longer approve through `mcp_approval.py`.** The `approval_approve` tool is gone.
  A person runs `python3 mcp_approval.py approve REQUEST_ID` in their own terminal, with the same
  `GOVERNANCE_STATE_DIR`. This server ships in the source checkout, not in the PyPI package.
- **`HumanReviewGate.record_reviewer_decision` raises when an approval is refused.** See Fixed.
- **The core MCP server is now `hummbl_governance.mcp_server`.** It used to install as a top-level `mcp_server`, a name `hummbl-bif` also installed. With both present, `hummbl-governance-mcp` could start the BIF server, or the `bif` command could fail to start. The `hummbl-governance-mcp` command and source-checkout paths are unchanged. `import mcp_server` from an installed copy no longer works; use `from hummbl_governance import mcp_server`. If you have both installed, upgrade both, then run `pip install --force-reinstall --no-deps hummbl-bif` if its server or command is missing: older versions share one file, and upgrading one can remove it.
- **License:** the package is now offered under MIT OR Apache-2.0, at your option. It was Apache-2.0 only.

### Fixed
- **An agent can no longer approve its own request.** `ApprovalManager.approve` raises
  `ApprovalNotAuthorizedError` if the reviewer is the requesting agent or has a blank name.
  HIGH and CRITICAL requests also need a reviewer from the new `reviewers` argument, and that
  reviewer's credential. Without `reviewers` they can be denied but not approved.
- **The application decides how risky an action is.** Pass `action_risk` and an agent cannot rate
  its action lower to avoid approval. Unlisted actions are at least HIGH.
- **A decision that cannot be saved is not made.** `approve`, `deny`, `cancel` and
  `request_approval` raise `ApprovalError` and leave the request as it was. They used to log the
  failure and report success.
- **Saved decisions that cannot be read are never written over.** `ApprovalManager` raises
  `ApprovalError` if its state file is damaged or cannot be read. It used to log this and carry on
  without them, and the next save replaced the file.
- **The human review gate no longer opens when the approval was refused.** `HumanReviewGate` logged
  the refusal and recorded `APPROVED` anyway, including after the request had expired.
- **A decision made in another process is now seen.** Managers sharing a `state_dir` each kept their
  own copy, so a waiting agent never saw the decision and could write over it. If the folder cannot
  be opened or locked, `ApprovalManager` now raises `ApprovalError`.
- **`store_receipt(strict_law=True)` raises `KernelPanic` on a law violation.** It raised
  `TypeError`, so callers handling kernel errors missed it. The receipt was not stored
  in either case.
- **Invariant documentation matches the code.** `PRIMITIVES.md` and the kernel docstrings
  said K1-K8 were enforced on every receipt and D1-D5 on every promotion. They now state
  what each invariant does and when.
- **Usage recorded with another timezone counts toward the right day:** `record_usage` filed
  a timestamp under its local date, while the budget is checked by UTC day, so spending near
  midnight could be missed and the cap passed. Timestamps are now stored in UTC, and a
  timestamp without a timezone is taken to be UTC. Rows written earlier are not changed.
  Daily totals, queries and `cleanup` compare times rather than text, so those earlier
  rows, and times with a fraction of a second, are counted and kept correctly.
- **The budget check no longer misses a limit reached exactly:** decimal rounding could leave a
  total just under the limit, so five costs of 0.09 under a 0.45 hard cap did not return `DENY`.
  The soft cap and its 80% warning had the same gap. `try_spend` already allowed for this.
- **An in-memory `CostGovernor` keeps working after a failed write.** The failed write left
  its transaction open on the shared connection, which could block later spends.
- **Circuit breaker ignores results from an earlier period:** a slow call that began
  before the breaker tripped could finish during recovery and close the breaker before
  the probe had answered, or push recovery later. Such results no longer count.
- **Circuit breaker state-change callback may use the breaker:** calling `reset()` from the
  callback for the move to HALF_OPEN could block every later recovery probe. A probe that
  failed inside that callback did not stop the call that was waiting.
- **An unused circuit breaker is no longer reported as healthy.** The API server, MCP
  servers, sandbox and lifecycle status create a breaker, but no call goes through it
  unless the host sends one, and they reported `CLOSED` either way. They now report
  `NOT_IN_USE` until a call is recorded, through the new
  `CircuitBreaker.reported_state`. The API's `/score` gives no points for an unused
  breaker, so its maximum is 75 until one is used. `/health` still answers `healthy`
  from the kill switch alone in that case. `CircuitBreaker.state` is unchanged.
- **README:** it opens with one working example, every Python example runs, and links work on
  PyPI. The old first example stopped with `ZeroDivisionError`.
- **Examples:** the README listed 20 example files that do not exist. It now lists only real ones.
  `circuit_breaker_wrap.py` and `delegate_task.py` run again. The OpenAI, LangChain, AutoGen and
  CrewAI examples make real, paid calls only when you pass `--live`. They used to do so whenever
  the framework, and any API key it needs, was present.
- **Descriptions of P7, P14, P29 and P30 match the code.** They said delegation tokens carry
  chain depth, the message bus signs messages, a halt cannot be released without a recovery
  check, and the receipt monitor finds invalid signatures. None of these is true in 1.6.0.
  The code is unchanged.

## [1.6.0] — 2026-12-20

First release cut from the current tree. The entries below were merged
after 1.5.1 and were carried as the proposed 1.6.0 under [Unreleased];
they include a breaking default (fail-closed `authorize`), so this
release is 1.6.0, not a 1.5.x patch.

### Security
- **Delegation caveats are enforced fail-closed (oss#682 review):** a caveat the
  evaluator cannot enforce used to pass silently. `TIME_BOUND` without a usable
  `not_after`/`expires_at` (for example `{}` or `{"max_hours": 2}`) placed no time
  limit, and `RATE_LIMIT` without an integer `max_calls` (for example `"3"` or
  `{"max_per_hour": 100}`) placed no rate limit. `create_token` now raises
  `ValueError` for these, for timezone-less cutoffs and for unknown caveat types,
  and evaluation denies them for tokens that did not pass through `create_token`.
  **Breaking:** callers that passed such caveats now get an error at creation.
- **Rate limits count one call per authorization:** caveats sharing a `caveat_id`
  each moved the shared counter, so duplicate caveats used up the limit twice as
  fast. Each distinct key now moves by one, checked against the strictest limit.
- **`MutationGate` denies when the `AuthProvider` raises:** an exception while
  resolving a credential (for example an unreadable GitHub App key file) escaped
  `check()` and `guard()` without a logged denial. It is now a logged denial that
  records only the exception type.
- **Kernel `operator_approval` bypasses fixed (affects 1.5.x; #632, #633, #634, #637, #638):**
  `recovery_verifier` (K10), `doctrine_amendment` (D7), `canon_registry` (D5),
  `authority_sweeper`, `agent_registry`, and `doctrine_engine` previously checked
  truthiness (`if not operator_approval`), allowing truthy non-boolean values such as
  `"false"` or `1` to bypass operator-approval gates. All approval gates now require
  literal `True` (`is True`) and non-blank approver identifiers.
- **Authority numeric-cap bypass fixed (affects 1.5.x; #642):**
  `AuthorityEngine._check_structured_limit()` previously skipped non-numeric context
  values and let `NaN` pass `"must not exceed <N> <metric>"` caps (`NaN > cap` is
  `False`). Non-finite (`NaN`/`Inf`), boolean, and non-numeric values now fail closed.
  `_check_charter()` also blocks path traversal in `role_id`.
- **Doctrine D1/D4 containment hardening (#638, #647):**
  `DoctrineEngine.validate_playground_context()` (D1) and
  `validate_divergence_containment()` (D4) now normalize paths and block `../`
  traversal, absolute paths, and case-insensitive convergent surface paths
  (`fleet`, `rules`, `skills`, `agents`, `services`).
- **Receipt, Merkle, and HMAC hardening (#636, #640, #643, #645, #647):**
  `ReceiptEngine` blocks `agent_id` path traversal and flushes/fsyncs JSONL appends;
  `coordination_bus` and `Receipt.verify_signature()` reject empty HMAC secrets;
  `merkle_anchor` rejects negative/out-of-range/malformed-hex proofs and enforces
  index exhaustion on unsized inclusion proofs; `AgentToken.token_value` and
  `AgentCredential.token` use `repr=False` to prevent secret leakage in logs.
- Cached governance MCP and REST kill-switch instances now re-verify existing
  signed state on every read, including external halts and operator releases.
  Missing or corrupt state fails closed; first startup requires explicit signed
  EMERGENCY provisioning. Failed lock setup during engagement now latches task
  decisions closed until an emergency is successfully persisted.
- **Breaking release authorization (#368):** kill-switch release is removed from
  both governance MCP tool lists and denied by their old handlers and the general
  REST API. Core release defaults to denied and requires a configured operator
  salted PBKDF2-HMAC-SHA256 credential verifier, literal confirmation, and the
  current halt's event ID.
  Authenticated identity is recorded separately from caller attribution.
  Engagement cannot downgrade an existing halt; persisted transitions share a
  process lock. A separately protected interactive operator command is provided;
  see [deployment boundary and migration](docs/OPERATOR_RELEASE.md).
- **Breaking default:** `GovernanceLifecycle.authorize()` now fails closed
  when an `AgentRegistry` is wired. Unregistered/unknown agents are denied
  with reason `agent:unknown`. 1.5.1 denied only suspended/retired agents
  and let unknown identities through, contradicting the "known and active"
  contract. Registered active agents remain allowed. Decision `checks`
  include `agent_status`, `agent_trust`, and `agent_registered`;
  `log_decision` writes those fields into the audit record.
- Keyword-only opt-in `allow_unregistered_agents=True` (constructor or
  `authorize()`) restores the 1.5.1 unknown-agent pass-through.
  Suspended and retired agents stay denied under the opt-in. The flag
  stays off unless a caller sets it explicitly.
- MCP `lifecycle_authorize` (`mcp_agent_monitor.py` and the
  `hummbl-mcp-governance` copy) uses the same fail-closed default.
  The in-process registry starts empty, so unknown agents are denied.
  Hosts register agents with `lifecycle_register_agent` or preload a
  JSON roster via `MONITOR_REGISTRY`. Embedders may pass their own
  `AgentRegistry`. This path does not set `allow_unregistered_agents`.

### Changed
- **Fixed BCa bootstrap `_norm_ppf` calculation (affects 1.5.x; #606):**
  Corrected the Beasley-Springer-Moro normal quantile approximation in
  `hummbl_governance.stats` (previously returned incorrect confidence-interval
  bounds for BCa bootstrap estimates).
- **Stricter numeric & JSON validation (#614, #617, #618):**
  EAL canonical hashing now enforces `allow_nan=False` (records with `NaN` raise
  `ValueError`); `BaseBenchmark` rejects float `iterations`/`bootstrap_samples`
  and non-finite/bool custom metrics; `GovernanceLifecycle` fails closed on
  invalid or non-finite cost estimates.
- **ADR-025 O2 one-release shim:** `hummbl_governance.cognition` writes are
  deprecated. `append_entry` emits `DeprecationWarning` and, when
  `hummbl_cognition` is importable, delegates to
  `hummbl_cognition.ledger_writer.post_entry` with an explicit `ledger_path`.
  Fallback is the local JSONL writer on `ImportError` or when the vendor is
  outside `VALID_VENDORS`. No hard `hummbl-cognition` dependency (package
  stays stdlib-only). The shim is removed in a subsequent
  `hummbl-governance` release; callers should use `python -m hummbl_cognition
  post`.
- Renamed the P49 primitive module `sovereign_cryptosystem` to
  `envelope_cryptosystem` and the class `SovereignCryptosystem` to
  `EnvelopeCryptosystem`, per the retired-vocabulary rule and the rename
  recommended in `docs/PRIMITIVE_CRITICAL_ANALYSIS_2026-08-27.md`. The module
  shipped under its old module and class names in the published
  [1.5.1 artifacts](https://pypi.org/pypi/hummbl-governance/1.5.1/json).
  Version 1.5.1 therefore retains the old import path; the new names are in
  current source for a subsequent release. Consumers of the old path will
  need an explicit migration or compatibility path when adopting that release.
  Registry, PRIMITIVES.md, README, cryptographic policy, and the package
  description follow the new naming.

### Added
- **BaseNTuple bridge to hummbl-tuples (Hive Mind Phase +1, Edge 3; #729):**
  `hummbl-governance` declares `hummbl-tuples>=0.2.2` as its first runtime
  dependency. `BaseNTuple.to_hummbl_tuple()` and
  `BaseNTuple.from_hummbl_tuple()` convert between the KRINEIA tuple type
  and `hummbl_tuples.BaseNTuple` — two distinct classes that share a name;
  the bridge is the supported conversion path between them.

### Fixed
- **SBOM generator enumerates runtime dependencies (#729):**
  `scripts/gap5-generate-sbom.py` hardcoded `hummbl:runtime_deps = 0` and
  listed only test dependencies, so the committed SBOM omitted declared
  runtime dependencies. The generator now parses
  `project.dependencies`, emits each runtime dependency as a
  `scope: required` component with `hummbl:dependency_type: runtime`,
  counts them in `hummbl:runtime_deps`, and includes them in the
  dependency graph. `sbom.cdx.json` regenerated accordingly.

## [1.5.1] — 2026-09-24

### Security & Hardening
- Prevent directory traversal in LSP archive extraction (#132).
- Enforce strict URL scheme validation before urllib network requests (#134).
- Fail-closed security gates on public intake and repository boundary checks (#166).
- Redact authority identity fields as human rather than agent roles (#209).

### Added & Fixed
- Hash-locked build environment verification (`requirements-build.lock`) pinning all build dependencies with SHA-256 hashes (#210).
- Register missing GDPR primitives and correct stale primitive counts in `PrimitiveRegistry` (#222).
- Sandbox lifecycle contracts and validation (#139).
- Enforce SKILL_INVOKE provenance checks at the cognition ledger write path (#236).
- Support `COGNITION_LEDGER` environment variable override in cognition CLI (#159).
- Harden IdentityEngine K3 ghost-agent rejection (#179, #182).

## [1.5.0] — 2026-09-04

### Added

Consolidation of standalone `hummbl-governance` repo into the oss monorepo.
All primitives, tests, and data files from the standalone repo are now in
`packages/python/hummbl-governance/`. The standalone repo is archived.

**New modules ported from standalone:**

- `cognition/` — governance cognition subsystem (scanner, indexer, ledger writer, query, boot context)
- `evaluations/` — evaluation framework (api_tests, framework, lab_monitor, model_registry, rubrics, scorecard, scorecard_data)
- `external_monitor.py` — runtime trace observation (ExternalMonitor, TraceEvent, Verdict)
- `gitops_deployment_probe.py` — GitOps deployment evidence probe
- `gitops_evidence.py` — GitOps evidence collection and verification
- `kernel/agent_registry.py` — fleet agent registry (P44)
- `kernel/github_auth.py` — GitHub authentication helper
- `operating_picture.py` — multi-source governance snapshot
- `primitive_registry.py` — runtime-queryable primitive inventory
- `primitives/adversarial_tuples.py` — AdversarialTupleGenerator for testing verify_tuple
- `regulator_export.py` — structured export for regulatory review (RegulatorExport, ExportEnvelope)
- `regulatory_context.py` — jurisdictional compliance context (RegulatoryContext, RegulatoryProfile)
- `services/skill_scorer.py` — skill usage health scoring
- `soul_injector.py` — agent identity injection
- `soul_cli.py` — soul CLI
- `_file_lock.py` — cross-platform file locking

**New exports in `__init__.py`:**

- `PrimitiveRegistry`, `PrimitiveEntry`, `PrimitiveStatus`, `PrimitiveLayer`
- `ExternalMonitor`, `TraceEvent`, `Verdict`
- `RegulatorExport`, `ExportEnvelope`, `ExportFormat`, `ExportFramework`, `CoverageState`
- `RegulatoryContext`, `RegulatoryProfile`, `RegulatoryCheckResult`, `ControlSet`, `ProfileConfig`
- `build_operating_picture`, `load_source_registry`, `read_bus_snapshot`, `read_fleet_health_snapshot`, `read_github_snapshot`, `render_markdown`, `write_draft_outputs`
- `SoulInjector`

**Updated modules (newer versions from standalone):**

- All kernel modules (kernel.py, receipt_engine.py, authority_engine.py, doctrine_engine.py, invariants.py, etc.)
- kill_switch.py (HMAC-signed persistence state)
- audit_log.py (strict_hmac parameter)
- compliance_mapper.py, compliance_frameworks.py
- All primitives (basen_tuple.py, merkle_anchor.py, tuple_schema_registry.py)
- And 30+ other modules synced to standalone versions

**Other changes:**

- `PRIMITIVES.md` replaced with standalone version (45 primitives, K1-K14 invariants, D1-D7 doctrine invariants)
- `authority_policy.json` updated with mutation_classes and arcana-advisory role
- Test fixtures ported (41 fixture files)
- Internal hostnames sanitized (`anvil`/`hummbl_vps` → `host-a`/`host-b`)
- 3,284 tests passing (up from ~2,640)

### Removed

- `tests/test_mutation_gate.py` (oss) — referenced non-existent `MutationSeverity` class; replaced by `tests/kernel/test_mutation_gate.py` from standalone
- `tests/test_authority_policy.py` (oss) — expected old oss policy format; replaced by `tests/kernel/test_authority_policy.py`
- 6 infrastructure-dependent tests (scripts/, experimental/ dependencies) that don't apply to the package context
- 3 MCP server subprocess tests (test_mcp_evaluation, test_mcp_lab_monitor, test_mcp_audit_crypto_health, test_mcp_new_servers) — these run MCP server scripts that exist in the standalone repo root but not in the oss package
- `tests/test_mcp_server.py` (oss) — replaced by standalone version compatible with HMAC-signed kill_switch persistence

### Added

- **HUMMBL Repo Standard v0.1** (`docs/standards/HUMMBL_REPO_STANDARD.md`) — global baseline for all `hummbl-io` repositories: 15-item artifact stack, five repo classes with required/prescribed/optional weightings, conflict-precedence ladder, provider-neutrality constraint, and routing doctrine (deterministic spine, stochastic muscle).
- **`hummbl-repo-manifest.schema.json`** (`schemas/`) — JSON Schema Draft 2020-12 for the machine-readable `hummbl.repo.yaml` registry atom. Enforces provider neutrality (`model_provider_neutral: const true`) and KRINEIA operator surface (`append`/`project`/`cut` only).
- **ADR-003** (`docs/adr/ADR-003-hummbl-repo-standard.md`) — decision record for the standard, including the live 91-repo audit findings (0% `KRINEIA.md`, 0% `hummbl.repo.yaml`, 1% `CONSTITUTION.md` coverage) and the split-home choice (canonical in `hummbl-governance`, templates mirrored in `.github`).

### Security

- Kill switch persisted state is restored on construction when `state_dir` is
  set. MCP, REST, sandbox, and agent-monitor boot paths previously created a
  fresh `DISENGAGED` instance after every process restart, so an operator
  `HALT_ALL`/`EMERGENCY` did not survive deploy or crash. HMAC tamper checks
  are unchanged when a signing secret is configured.

- **BREAKING**: `CapabilityFence.from_delegation_token()` now cryptographically
  verifies delegation tokens instead of trusting `ops_allowed` at face value.
  Previously, a tampered/forged token was silently accepted, and a token with
  an empty `ops_allowed` granted allow-all instead of deny-all. Both were
  live in `1.2.2`. Callers must now pass `token_manager`, `expected_issuer`,
  `expected_subject`, `expected_task_id`, and `expected_contract_id`; the
  method raises `ValueError`/`TypeError` on invalid or unauthenticated
  tokens.
- Fixed a second, separate unauthenticated-token path in
  `DelegationTokenManager.check_least_privilege()` that had the same root
  cause (checked `ops_allowed` without calling signature verification first).

## [1.2.2] — 2026-07-08

### Fixed

- Prepared package metadata and release surfaces for a fresh patch publication with a new package identity (`1.2.2`) so the stale `1.2.0`/`1.2.1` PyPI text can be replaced.

### Changed

- `__version__` bumped to `1.2.2` in package metadata and runtime package headers.
- `hummbl_governance/governance.yml`, kernel spec/version, and public claim surfaces aligned to `1.2.2`.
- `.github/workflows/publish.yml` keeps `skip-existing: true` for production PyPI publish retries.

## [1.2.1] — 2026-07-06

### Fixed

- Rebuilt the PyPI long description from the current README so package metadata advertises 34 implemented governance primitives and 2027 collected tests instead of the stale 1.2.0 `26` / `1032` text.
- Published metadata now matches the supported Python surface: Python 3.11, 3.12, and 3.13 only.

### Changed

- `__version__` bumped to `1.2.1`.
- `hummbl_governance/governance.yml` package metadata bumped to `1.2.1`.

## [1.2.0] — 2026-06-23

### Added

- **API server auth + CORS** — opt-in authentication and CORS for the governance API server (STD-004/007)
- **Repo naming exception policy** — governance for authorized repo naming deviations
- **Scientific grounding coordination matrix** — ecosystem-wide evidence chain documentation
- **Contestability (P31)** — new governance standard for challenging automated decisions
- **DoctrineAmendment (P38)** — new governance standard for doctrine evolution
- **Python 3.14 classifiers** — added to pyproject.toml

### Changed

- `__version__` bumped to `1.2.0`.
- Total test suite: 1032 → 1244 tests (+212).
- SECURITY.md supported-version table updated for v1.2.x line.

---

## [1.1.0] — 2026-06-14

### Added
- **Governance Kernel** — the 26th primitive. Signed receipts, identity registry, role claims, sequence enforcement, evidence grading, authority scoping, schedule tracking, and scaling-law evaluation against the HUMMBL Scaling Law Atlas (17 empirically-tested laws).
  - 12 runtime modules, 10 test files, 136 tests
  - Full CLI: `python -m hummbl_governance.kernel boot|status|health|inspect|laws|roles`
  - Portable paths via `HUMMBL_KERNEL_STATE_DIR` and `HUMMBL_KERNEL_ATLAS_DIR`

### Changed
- `__version__` bumped to `1.1.0`.
- Total test suite: 927 → 1032 tests (+105).

---

## [1.0.0] — 2026-06-03

### Added
- **API Stability Guarantee** — Formal API stability policy with SemVer compliance. All 25 primitives have stable public interfaces guaranteed through v1.x.
- **Complete Documentation** — Sphinx-based documentation with Read the Docs configuration. Full API reference, quick start guide, and examples for all 25 primitives.
- **25 Usage Examples** — Complete example scripts for every primitive in the `examples/` directory.
- **Performance Benchmarks** — Benchmark suite for core primitives (KillSwitch, CircuitBreaker, DelegationToken, AuditLog) in `benchmarks/`.
- **Quick Start README** — "Getting Started in 5 Minutes" section with 60-second install+run, Mermaid architecture diagram, and runnable examples table.

### Changed
- `__version__` bumped to `1.0.0`.
- Development status upgraded from Alpha to Production/Stable.

---

## [0.8.0] — 2026-05-04

### Added
- **`mcp_identity.py`** — MCP server exposing `AgentRegistry`, `DelegationTokenManager`, and `LamportClock` as 10 JSON-RPC tools: `identity_register`, `identity_lookup`, `identity_list`, `identity_validate`, `delegation_create`, `delegation_validate`, `delegation_check_op`, `clock_tick`, `clock_receive`, `clock_compare`.
- **`mcp_agent_monitor.py`** — MCP server exposing `BehaviorMonitor`, `ConvergenceDetector`, `GovernanceLifecycle`, and `EvolutionLineage` as 11 tools: `behavior_record`, `behavior_snapshot_baseline`, `behavior_detect_drift`, `convergence_record`, `convergence_check`, `convergence_scores`, `lifecycle_authorize`, `lifecycle_status`, `lineage_record_variant`, `lineage_get`, `lineage_drift`.
- **`mcp_reasoning.py`** — MCP server exposing `ReasoningEngine`, `SchemaValidator`, and `ContractNetManager` as tools: reasoning model/rule/prompt tools, `schema_validate`/`schema_validate_dict`, and `contract_net_announce`/`bid`/`evaluate`/`status`.
- **`mcp_physical.py`** — MCP server exposing `KinematicGovernor` and `pHRISafetyMonitor` as 6 tools: `kinematic_check_motion`, `kinematic_get_limits`, `kinematic_scaled_velocity`, `phri_check_safety`, `phri_get_config`, `phri_batch_check`.
- **4 new `[project.scripts]` entries**: `hummbl-identity-mcp`, `hummbl-agent-monitor-mcp`, `hummbl-reasoning-mcp`, `hummbl-physical-mcp`.
- **143 new tests** across `test_mcp_identity.py` (34), `test_mcp_agent_monitor.py`, `test_mcp_reasoning.py`, `test_mcp_physical.py`.

### Changed
- `__version__` bumped to `0.8.0`.
- Total test suite: 784 → 927 tests (+143).
- Total MCP servers: 3 → 7.

---

## [0.7.0] — 2026-05-04

### Added
- **`mcp_server.py`** — MCP server exposing core governance primitives as 10 JSON-RPC tools: `governance_status`, `kill_switch_status`, `kill_switch_engage`, `kill_switch_disengage`, `circuit_breaker_status`, `cost_budget_check`, `cost_record_usage`, `audit_query`, `compliance_report`, `health_check`.
- **`mcp_compliance.py`** — MCP server for compliance analysis: `nist_map_controls`, `soc2_assess`, `iso_crosswalk`, `stride_analysis`, `compliance_evidence_export`.
- **`mcp_sandbox.py`** — MCP server for capability sandboxing: `sandbox_create`, `sandbox_check`, `sandbox_validate_output`, `sandbox_status`, `sandbox_destroy`.
- **`hummbl-governance-mcp`**, **`hummbl-compliance-mcp`**, **`hummbl-sandbox-mcp`** CLI entry points.
- **84 new tests** covering all MCP tool handlers and protocol-level JSON-RPC round-trips.

### Changed
- `__version__` bumped to `0.7.0`.
- Total test suite: 700 → 784 tests (+84).

---

## [0.6.0] — 2026-05-04

### Added
- **`generate_nist_rmf_report()`** on `ComplianceMapper` — Maps governance traces to the four NIST AI RMF core functions: GOVERN, MAP, MEASURE, MANAGE. Controls mapped: GOVERN-1.1 (risk policies, via INTENT tuples), GOVERN-1.7 (risk identification, via CB/KS events), MAP-1.1 (organisational context, via CONTRACT/DCTX/DCT), MAP-2.2 (risk assessment basis, via ATTEST/EVIDENCE), MEASURE-2.5 (trustworthiness, via signed entries), MEASURE-2.8 (impact metrics, via COST_GOVERNOR events), MANAGE-1.3 (response plans, via KILLSWITCH), MANAGE-2.4 (risk treatment, via CIRCUIT_BREAKER). Reference: NIST AI 100-1 (2023).
- **`generate_eu_ai_act_report()`** on `ComplianceMapper` — Maps governance traces to EU AI Act Articles 9, 10, 12, 13, 14, 17 (High-Risk AI, Annex III). Art.9: risk management system (CB/KS events); Art.10: data governance (ATTEST/EVIDENCE); Art.12: record-keeping (signed entries); Art.13: transparency (INTENT tuples); Art.14: human oversight (KILLSWITCH with `human_initiated` flag); Art.17: quality management (DCTX delegation chain). Reference: Regulation (EU) 2024/1689.
- CLI `--framework` flag extended with `nist-rmf` and `eu-ai-act` options.
- `CHANGELOG.md` — first changelog, covering v0.1.0 through v0.6.0.
- 36 new tests (NIST RMF: 16, EU AI Act: 16, CLI: 2, fixtures: 2). Total: 673 tests.

### Changed
- `__version__` bumped to `0.6.0`.
- `ComplianceMapper` docstring updated to list all five supported frameworks.
- `__init__.py` description line updated to include NIST AI RMF and EU AI Act.

---

## [0.5.0] — 2026-05-04

### Added
- **`EvolutionLineage`** (`evolution_lineage.py`) — In-memory lineage tracking for evolving AI agent variants. Supports variant registration, modification chains, drift detection, and provenance queries. Adds `VariantRecord`, `ModificationRecord`, `EvolutionDriftReport`. Closes the eAI governance foundation.
- **`LamportTimestamp`** export added to `__init__` alongside `LamportClock` — explicit timestamp type now part of the public API.
- CI matrix expanded to 3 OS × 3 Python versions (3.11, 3.12, 3.13) with install smoke test on each combination.
- OWASP Top 10 for Agentic Applications mapping documented in README — all 10 risks mapped to specific primitives.

### Changed
- `__version__` bumped to `0.5.0`.
- Test suite: 577 → 637 tests (+60 for EvolutionLineage). 93% overall coverage.
- Primitive count: 23 → 25 (EvolutionLineage + hardened LamportClock promoted).

---

## [0.4.0] — 2026-04-xx

### Added
- **`EAL` (Execution Assurance Layer)** (`eal.py`) — Deterministic receipt validation against declared contracts. Functions: `eal_validate`, `eal_revalidate`, `eal_compat`. Implements the AAA (Announce → Act → Attest) execution loop from the HUMMBL research paper.
- **`errors.py`** — Unified FM (Failure Mode) taxonomy with `FailureMode` enum, `HummblError` base exception, and `fm_to_errors` mapping. 21 named failure modes covering all nine CAES dimensions.
- **`failure_modes.py`** — Full failure-mode record store with `FailureModeRecord`, `ErrorRecord`, `all_failure_modes()`, `get_fm()`, `classify_subclass()`, `get_errors_for_fm()`, `all_error_records()`.
- **`physical_governor.py`** — Safety and kinematic constraints for physical AI and pHRI (physical Human-Robot Interaction). Classes: `KinematicGovernor`, `pHRISafetyMonitor`, `PhysicalSafetyMode`.
- **Governance timeline visualizer** (`data/timeline_viz.py`) — ASCII/ANSI timeline graph of governance events with `--watch` live-tail mode.
- Dependabot configuration fixed; GitHub Actions dependency pins corrected.

### Changed
- `__version__` bumped to `0.4.0`.
- Test suite: 503 → 577 tests (+74 for EAL, errors taxonomy, physical governor, timeline viz).
- `v0.4.0` PR (#16) included hardening pass: tightened thread-safety on `CircuitBreaker`, `AuditLog` rotation edge cases, `CostGovernor` ceiling enforcement under concurrent load.

---

## [0.3.0] — 2026-03-xx

### Added
- **`ReasoningEngine`** (`reasoning.py`) — Structured chain-of-thought capture and replay. `explain()` produces human-readable derivation traces; `ApplyResult` models the conclusion of a governance decision.
- **`ValidationError`** — explicitly exported from `schema_validator.py` and added to `__all__` (was previously internal-only).
- MCP (Model Context Protocol) server for governance primitives — exposes kill switch, circuit breaker, and audit log over the MCP JSON-RPC interface.
- REST API skeleton and CLI entry points (see `data/` directory).
- CI workflow (GitHub Actions), CONTRIBUTING.md, and coverage badge.
- GEO-optimized README — structured for AI assistant discoverability.
- `CODEOWNERS` file added.
- Ruff lint: all 34 findings resolved; CI now enforces lint-clean on every push.
- Code quality hardening pass (complexity reduction, dead-code removal) — quality grade D → A.

### Changed
- `__version__` bumped to `0.3.0`.
- Test suite: ~350 → 503 tests.
- Primitive count: 17 → 20 (added ReasoningEngine; OutputValidator and CapabilityFence counted individually).

---

## [0.2.0] — 2026-02-xx

### Added
- **`OutputValidator`** (`output_validator.py`) — Rule-based content validation for agent outputs. Implements OWASP ASI-06. Includes `PIIDetector`, `InjectionDetector`, `LengthBounds`, `BlocklistFilter`.
- **`CapabilityFence`** (`capability_fence.py`) — Soft sandbox enforcing capability scope boundaries per agent. Implements OWASP ASI-07. Raises `CapabilityDenied`.
- **`ContractNetManager`** (`contract_net.py`) — FIPA Contract Net protocol implementation for multi-agent task negotiation. Includes `Bid`, `TaskAnnouncement`, `ContractPhase`.
- **`ConvergenceDetector`** (`convergence_guard.py`) — Monitors multi-agent convergence toward declared goals; raises `ConvergenceAlert` on drift. Includes `ConvergentGoal`.
- **`BehaviorMonitor`** (`reward_monitor.py`) — Tracks reward signals and flags reward hacking or specification gaming. Produces `DriftReport`.

### Changed
- `__version__` bumped to `0.2.0`.
- Test suite: ~200 → 350 tests.
- Primitive count: 12 → 17.

---

## [0.1.0] — 2026-01-xx

### Added
- Initial release. Extracted from the `hummbl-governance` internal ops platform.
- Core primitives (12 modules):
  - **`KillSwitch`** — 4-mode emergency halt (DISENGAGED → HALT_NONCRITICAL → HALT_ALL → EMERGENCY).
  - **`CircuitBreaker`** — 3-state failure isolation (CLOSED → HALF_OPEN → OPEN).
  - **`CostGovernor`** — Budget tracking with soft/hard caps; ALLOW / WARN / DENY decisions.
  - **`DelegationToken`** — HMAC-SHA256 signed capability tokens with scope, expiry, and chain-depth enforcement.
  - **`AuditLog`** — Append-only JSONL governance audit log with file rotation and retention policies.
  - **`AgentRegistry`** — Configurable agent identity registry with aliases and trust tiers.
  - **`SchemaValidator`** — Stdlib-only JSON Schema validator (Draft 2020-12 subset). Zero dependencies.
  - **`BusWriter`** — Append-only TSV coordination bus with flock-based mutual exclusion and optional HMAC signing.
  - **`ComplianceMapper`** — Maps governance traces to SOC 2, GDPR, and OWASP controls; generates structured `ComplianceReport`.
  - **`HealthCollector`** — Composable health probe framework with latency tracking. Includes `HealthProbe`, `HealthReport`, `ProbeResult`.
  - **`LamportClock`** — Logical clock for causal ordering in distributed agent systems.
  - **`StrideMapper`** — STRIDE threat categorization for governance interactions. Includes `StrideReport`, `Interaction`, `ThreatFinding`.
  - **`GovernanceLifecycle`** — Request authorization lifecycle (PENDING → AUTHORIZED → DENIED → REVOKED). Includes `AuthorizationDecision`, `GovernanceStatus`.
- Interactive Google Colab demo notebook.
- Apache 2.0 license.
- Zero third-party runtime dependencies (stdlib only).

---

[0.5.0]: https://github.com/hummbl-io/hummbl-governance/releases/tag/v0.5.0 (internal repo — fleet members only)
[0.4.0]: https://github.com/hummbl-io/hummbl-governance/releases/tag/v0.4.0 (internal repo — fleet members only)
[0.3.0]: https://github.com/hummbl-io/hummbl-governance/compare/v0.2.0...v0.3.0 (internal repo — fleet members only)
[0.2.0]: https://github.com/hummbl-io/hummbl-governance/compare/v0.1.0...v0.2.0 (internal repo — fleet members only)
[0.1.0]: https://github.com/hummbl-io/hummbl-governance/releases/tag/v0.1.0 (internal repo — fleet members only)
