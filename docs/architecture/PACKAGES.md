# HUMMBL OSS — Published Packages
**Scope:** Packages in this monorepo and their public release state.
Internal migration planning, unpublished-repo inventories, and org-wide
scan results stay private.
**Tree inventory updated:** 2026-12-16, `packages/python/` = 51 packages.
Release verification dates are recorded separately below. The two new
imports are source-only entries and do not authorize a PyPI release.
Versions below are `pyproject.toml` on `main`.
## Name-collision warning (PyPI + npm)
The package names `hermes-agent`, `arbiter`, `arcana`, `crab`, `randy`, and
`mcp-server` are **not HUMMBL's** — they are unrelated packages by other
authors that happen to share common-word names. Verified 2026-08-21 against
each registry's author/repository/maintainer fields.
| Name | PyPI owner | npm owner |
|------|-----------|-----------|
| `hermes-agent` | Nous Research | wrtensi |
| `arbiter` | R.A. Stern (`rastern/arbiter`) | skbolton (`skbolton/Arbiter`) |
| `arcana` | (arcana.readthedocs.io) | flipactual (`flipactual/arcana`) |
| `crab` | Graham Bell (`grahambell/crab`) | kossnocorp (`kossnocorp/crab`) |
| `randy` | Francis Horsman (Bitbucket `sys-git/randy`) | deestan (`deestan/randy`) |
| `mcp-server` | (not on PyPI) | Melvin Carvalho (`sandy-mount/mcp-server`) |
HUMMBL PyPI packages use the `hummbl-*` prefix except `base120`,
`governed-compression`, and `idp-spec`. On npm, future packages use
`@hummbl/*`. Canonical install names from this repo:
```text
pip install base120
pip install hummbl-governance
```
Do not document `pip install arbiter`, `agent-governance`, or `base120-mcp`.
---
## 1. PyPI (Python)
### Live — wheel on the registry, HUMMBL-owned
Ownership last verified in fleet audits 2026-08-30 / 2026-08-31.
Tree versions and the nine listed live PyPI versions checked 2026-10-02 UTC. Matching version strings do not certify identical source bytes.
| Package | Tree | PyPI | Notes |
|---------|------|------|-------|
| `hummbl-governance` | 1.6.0 | 1.5.1 | Published 1.5.1 corresponds to [release commit a8ad4c31](https://github.com/hummbl-io/oss/commit/a8ad4c3150a8357df28f488c51cdda6c5215b8f6). Tree bumped to 1.6.0 (fail-closed `GovernanceLifecycle.authorize` change + hummbl-tuples bridge); publication follows `docs/operations/RELEASE.md` and this row is updated with the 1.6.0 release commit once the tag publishes. |
| `base120` | 3.1.0 | 3.1.0 | 120 reasoning operators. `3.1.0` adds the glyph image codec (`base120.glyph`, `base120 glyph`). NOTICE-aligned wheel (issue #141). `3.0.0` is not yanked. `3.0.1` was tagged but not published. `3.0.3` renames VERUM→Krineia in docstrings/docs; no behavior change. |
| `hummbl-bif` | 1.0.1 | 1.0.1 | Batch Ingestion Framework. |
| `hummbl-tuples` | 0.2.2 | 0.2.2 | Typed tuples. Empty `project_urls` on live metadata as of 2026-08-31. `0.2.2` renames VERUM→Krineia in README/spec; includes the 0.2.1 wheel-contents fix. |
| `hummbl-bus` | 0.2.1 | 0.2.1 | TSV coordination bus. Published 0.2.1 has the canonical `python/hummbl-bus/v0.2.1` tag. The historical 0.2.0 missing-tag gap remains documented in `docs/operations/RELEASE.md`; future releases must follow its tag contract. |
| `hummbl-cognition` | 0.2.0 | 0.2.0 | CLP + Open Brain. PyPI archives may still say MIT; the tree is MIT OR Apache-2.0. |
| `governed-compression` | 0.1.0 | 0.1.0 | Compression experiments. Live summary may still say "Private research surface". |
| `hummbl` | 0.1.0 | 0.1.0 | Shipped 2026-08-25. |
| `hummbl-kernel` | 0.1.0 | 0.1.0 | Shipped 2026-08-25. |
### In-tree — not on PyPI (no trusted-publishing tag yet)
| Package | Tree | Notes |
|---------|------|-------|
| `hummbl-lattice` | 0.1.0 | Domain120 lattices |
| `hummbl-contracts` | 0.1.0 | Contract schemas + stdlib validator |
| `hummbl-axis` | 0.1.0 | Atlas contradiction ladder |
| `hummbl-intel` | 0.1.0 | INT taxonomy |
| `hummbl-lint-config` | 0.1.0 | Shared ruff config |
| `idp-spec` | 0.1.0 | Intelligent Delegation Profile |
| `hummbl-compass` | 0.1.0 | Navigation / routing |
| `hummbl-free-models` | 0.1.0 | Open-weights registry |
| `hummbl-rubric-templates` | 0.1.0 | Eval rubrics |
| `hummbl-taxonomy` | 0.1.0 | Intelligence-tier taxonomy |
| `hummbl-validation` | 0.1.0 | Invariant / schema primitives |
| `hummbl-invariance` | 0.1.0 | Invariance battery for stance consistency |
| `hummbl-design-tokens` | 0.1.0 | Visual identity tokens |
| `hummbl-heraldry` | 0.1.0 | Procedural heraldry |
| `hummbl-garage` | 0.1.0 | API / livery / failure aesthetics |
| `hummbl-identity` | 0.1.0 | Identity facade |
| `hummbl-validation-framework` | 0.1.0 | Design-system validation tests |
| `hummbl-agent-eval-harness` | 0.1.0 | Regex evaluation; imports as `agent_eval_harness`, command `agent-eval` |
| `hummbl-sast` | 0.1.0 | Experimental static analysis, secret patterns, and OSV lookups |
| `hummbl-evidence` | 0.1.0 | Evidence state and two-party approval primitives |
| `hummbl-mcp` | 0.1.0 | MCP server framework -- gateway, protocol, tools, and adapters |
| `hummbl-mcp-base120` | 0.1.0 | MCP server exposing Base120 mental models engine |
| `hummbl-mcp-basen` | 0.1.0 | MCP server exposing BaseN governance surface |
| `hummbl-mcp-bif` | 0.1.0 | MCP server exposing BIF methodology tools |
| `hummbl-mcp-cognitive-ledger` | 0.1.0 | MCP server shim for Cognitive Ledger Protocol |
| `hummbl-mcp-coordination-bus` | 0.1.0 | MCP server shim for HUMMBL coordination bus |
| `hummbl-mcp-discord` | 0.1.0 | Local stdio MCP server for Discord |
| `hummbl-mcp-governance` | 0.1.0 | MCP servers exposing HUMMBL governance primitives |
| `hummbl-mcp-onepassword` | 0.1.0 | MCP server exposing 1Password CLI as tools for agents |
| `hummbl-mcp-proton` | 0.1.0 | Local MCP server for Proton Mail, Drive, Calendar |
| `hummbl-mcp-signal` | 0.1.0 | Local stdio MCP server for Signal Messenger |
| `hummbl-mcp-stdio` | 0.1.0 | Shared JSON-RPC stdio dispatcher for HUMMBL MCP shim servers |
| `hummbl-mcp-utf` | 0.1.0 | MCP server exposing HUMMBL Unified Tier Framework |
| `hummbl-mcp-omnichannel` | 0.1.0 | Omnichannel governance gate MCP server (refactored from FastAPI to stdlib http.server) |
| `hummbl-mcp-voice` | 0.1.0 | MCP server for vendor-neutral voice interactions (Vapi adapter) |
| `arcana` | 0.10.19 | HUMMBL multi-lens governance and political-philosophy analysis workspace (local package; the PyPI name belongs to another project) |
| `hummbl-agent-governance` | 0.2.0 | Deterministic Runtime Safety Primitives for Multi-Agent AI Fleets |
| `hummbl-eval` | 0.1.0 | Evidence-governed evaluation contracts for compositional Human-AI systems |
| `hummbl-gitops` | 0.1.0 | Bidirectional multi-agent peer-review GitOps loop |
| `hummbl-bib` | 0.1.0 | Local-first federated epistemic bibliography resolver (WAL SQLite FTS5 + offline Retraction Watch + 4-provider L2 fallback) |
| `hummbl-mcp-bibliography` | 0.1.0 | Thin stdio MCP server shim for hummbl-bib |
| `wags` | 0.2.0 | Polyglot, air-gappable multi-agent peer review protocol |
### Excluded (not HUMMBL's)
| Package | Version | Owner | Notes |
|---------|---------|-------|-------|
| `OBLITERATUS` | 0.0.1 | Pliny (pliny-lab) | Reserved-name placeholder. Not HUMMBL's. |
| `arbiter` | — | R.A. Stern | Collision. Do not `pip install arbiter` from HUMMBL docs. |
| `agent-governance` | — | not HUMMBL org | Collision / foreign owner. |
---
## 2. npm (JavaScript/TypeScript)
### Live: none
### In-tree technical canary — not publishable
| Package | Tree | Status |
|---------|------|--------|
| `@hummbl/mcp-base120` | 0.1.0-canary.0 | Private, no-egress Base120 catalog canary. New public corpus redistribution is on hold; rights reconciliation, distributable-package architecture, release provenance, hosted parity, and privacy gates remain open. |
| `@hummbl/mcp-server` | 1.3.0 | Base120 mental-models MCP server (stdio) prepared for MCP Registry publishing. Scrubbed public copy of the private `hummbl-io/mcp-server` source; `@hummbl/mcp-server@1.2.1` is live on npm from the private repo — this tree prepares the next minor. npm publish + registry publish remain manual owner steps. |
Previously published HUMMBL npm packages were **deprecated by the
operator on 2026-08-21**:
- `@hummbl/mcp-server` v1.2.0 — deprecated ("Package no longer supported")
- `hummbl-bibliography` v1.0.0 — deprecated ("Package no longer supported")
The `@hummbl` scope still exists. Future npm packages publish under
`@hummbl/*` from this monorepo only after their manifests become non-private
and every product-admission blocker is cleared.
The reusable v1 schema and repository validator fail closed on incompatible
public-launch, package-license, content-rights, and admission states.
**Name collisions (NOT HUMMBL's):** `mcp-server`, `hermes-agent`,
`arbiter`, `arcana`, `crab`, `randy` on npm.
---
## 3. Other languages in this repo
| Tree | Status |
|------|--------|
| `packages/lean/hummbl-formalization` | Present. Not in Python CI. Not a PyPI package. Do not call runtime packages "formally verified". |
| `packages/node/` | Present with one private technical canary and one publish-pending package. `@hummbl/mcp-server@1.2.1` is live on npm (published from the private source repo); no package has been published from this tree yet. |
| `packages/rust/`, `packages/go/`, `packages/jvm/` | **Absent.** |
---
## Monorepo consolidation status
`hummbl-io/oss` is the target monorepo for public HUMMBL packages.
Recommended future layout (not current tree):
```
oss/
├── packages/
│   ├── python/          # exists
│   ├── lean/            # exists
│   ├── node/            # not present
│   ├── rust/            # not present
│   └── go/              # not present
├── docs/
└── .github/workflows/
```
### Per-language publishing (current)
- **Python**: GitHub Actions trusted publishing from
  `.github/workflows/publish-pypi.yml`. Tag shape:
  `python/<package>/v<version>`. See `docs/operations/RELEASE.md`.
- **npm / crates / Go / JVM / Nix**: no publish workflow in this repo yet.
Do not use local `twine upload` for packages that should come from this
repo.
