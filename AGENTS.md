# AGENTS.md — hummbl-io/oss monorepo

## Project

**hummbl-io/oss** — monorepo consolidating public-publishable HUMMBL packages.
Currently hosts **49** Python packages under `packages/python/<name>/`, two Node packages under `packages/node/` (`mcp-base120` canary, `mcp-server`), and one Lean
tree under `packages/lean/hummbl-formalization`. There is no Rust package tree
under `packages/` yet.

## Packages

Tree version = `pyproject.toml`. "Live" = a wheel exists on PyPI.

| Package | Path | Tree | PyPI | Description |
|---------|------|------|------|-------------|
| hummbl-governance | `packages/python/hummbl-governance/` | 1.6.0 | Live 1.5.1 | Governance primitives for AI agent orchestration |
| base120 | `packages/python/base120/` | 3.1.0 | Live 3.1.0 | 120 reasoning operators for structured thinking |
| hummbl-kernel | `packages/python/hummbl-kernel/` | 0.1.0 | Live 0.1.0 | Orchestration kernel with security and compliance enforcement |
| hummbl | `packages/python/hummbl/` | 0.1.0 | Live 0.1.0 | Structured reasoning framework for AI agents |
| hummbl-bif | `packages/python/hummbl-bif/` | 1.0.1 | Live 1.0.1 | Batch Ingestion Framework for technical knowledge acquisition |
| hummbl-tuples | `packages/python/hummbl-tuples/` | 0.2.2 | Live 0.2.2 | HUMMBL Typed Tuples governance model |
| hummbl-bus | `packages/python/hummbl-bus/` | 0.2.1 | Live 0.2.1 | Secure append-only TSV coordination bus for multi-agent systems |
| hummbl-cognition | `packages/python/hummbl-cognition/` | 0.1.0 | Live 0.1.0 | Cognitive Ledger Protocol (CLP) and Open Brain server |
| governed-compression | `packages/python/governed-compression/` | 0.1.0 | Live 0.1.0 | Governed compression experiments (numpy dependency exception) |
| hummbl-lattice | `packages/python/hummbl-lattice/` | 0.1.0 | In-tree | Domain-specific reasoning operator lattices for Domain120 |
| hummbl-contracts | `packages/python/hummbl-contracts/` | 0.1.0 | In-tree | HUMMBL contract schemas and stdlib-only JSON Schema validator |
| hummbl-axis | `packages/python/hummbl-axis/` | 0.1.0 | In-tree | Ladder that selects which Atlas contradiction to act on |
| hummbl-intel | `packages/python/hummbl-intel/` | 0.1.0 | In-tree | INT taxonomy framework for agent intelligence collection |
| hummbl-lint-config | `packages/python/hummbl-lint-config/` | 0.1.0 | In-tree | Shared ruff lint configuration for the HUMMBL fleet |
| idp-spec | `packages/python/idp-spec/` | 0.1.0 | In-tree | Intelligent Delegation Profile for multi-agent systems |
| hummbl-compass | `packages/python/hummbl-compass/` | 0.1.0 | In-tree | Directional navigation and multi-agent routing |
| hummbl-free-models | `packages/python/hummbl-free-models/` | 0.1.0 | In-tree | Open-weights and free-tier model registry generator |
| hummbl-rubric-templates | `packages/python/hummbl-rubric-templates/` | 0.1.0 | In-tree | Evaluation rubric templates and validators |
| hummbl-taxonomy | `packages/python/hummbl-taxonomy/` | 0.1.0 | In-tree | Governed intelligence-tier taxonomy and classifier |
| hummbl-validation | `packages/python/hummbl-validation/` | 0.1.0 | In-tree | Invariant and schema validation primitives |
| hummbl-invariance | `packages/python/hummbl-invariance/` | 0.1.0 | In-tree | Invariance battery measuring agent stance consistency |
| hummbl-design-tokens | `packages/python/hummbl-design-tokens/` | 0.1.0 | In-tree | Fleet visual identity source of truth |
| hummbl-heraldry | `packages/python/hummbl-heraldry/` | 0.1.0 | In-tree | SHA-256 procedural heraldic agent identity |
| hummbl-garage | `packages/python/hummbl-garage/` | 0.1.0 | In-tree | Agent Performance Index, livery, watch faces, failure aesthetics |
| hummbl-identity | `packages/python/hummbl-identity/` | 0.1.0 | In-tree | Unified agent identity facade |
| hummbl-validation-framework | `packages/python/hummbl-validation-framework/` | 0.1.0 | In-tree | External validation tests for the design system |
| hummbl-agent-eval-harness | `packages/python/hummbl-agent-eval-harness/` | 0.1.0 | In-tree | Required and forbidden regex constraints for agent output |
| hummbl-sast | `packages/python/hummbl-sast/` | 0.1.0 | In-tree | Static analysis, secret patterns, and OSV dependency lookups |
| hummbl-evidence | `packages/python/hummbl-evidence/` | 0.1.0 | In-tree | Evidence state and two-party approval primitives |
| hummbl-mcp | `packages/python/hummbl-mcp/` | 0.1.0 | In-tree | MCP server framework -- gateway, protocol, tools, and adapters |
| hummbl-mcp-base120 | `packages/python/hummbl-mcp-base120/` | 0.1.0 | In-tree | MCP server exposing Base120 mental models engine |
| hummbl-mcp-basen | `packages/python/hummbl-mcp-basen/` | 0.1.0 | In-tree | MCP server exposing Base120 + BaseN governance surface |
| hummbl-mcp-bibliography | `packages/python/hummbl-mcp-bibliography/` | 0.1.0 | In-tree | Thin stdio MCP server shim for hummbl-bib |
| hummbl-mcp-bif | `packages/python/hummbl-mcp-bif/` | 0.1.0 | In-tree | MCP server exposing BIF methodology tools |
| hummbl-mcp-cognitive-ledger | `packages/python/hummbl-mcp-cognitive-ledger/` | 0.1.0 | In-tree | MCP server shim for Cognitive Ledger Protocol |
| hummbl-mcp-coordination-bus | `packages/python/hummbl-mcp-coordination-bus/` | 0.1.0 | In-tree | MCP server shim for HUMMBL coordination bus |
| hummbl-mcp-discord | `packages/python/hummbl-mcp-discord/` | 0.1.0 | In-tree | Local stdio MCP server for Discord |
| hummbl-mcp-governance | `packages/python/hummbl-mcp-governance/` | 0.1.0 | In-tree | MCP servers exposing HUMMBL governance primitives |
| hummbl-mcp-onepassword | `packages/python/hummbl-mcp-onepassword/` | 0.1.0 | In-tree | MCP server exposing 1Password CLI as tools for agents |
| hummbl-mcp-proton | `packages/python/hummbl-mcp-proton/` | 0.1.0 | In-tree | Local MCP server for Proton Mail, Drive, Calendar |
| hummbl-mcp-signal | `packages/python/hummbl-mcp-signal/` | 0.1.0 | In-tree | Local stdio MCP server for Signal Messenger |
| hummbl-mcp-stdio | `packages/python/hummbl-mcp-stdio/` | 0.1.0 | In-tree | Shared JSON-RPC stdio dispatcher for MCP shim servers |
| hummbl-mcp-utf | `packages/python/hummbl-mcp-utf/` | 0.1.0 | In-tree | MCP server exposing HUMMBL Unified Tier Framework |
| hummbl-mcp-omnichannel | `packages/python/hummbl-mcp-omnichannel/` | 0.1.0 | In-tree | Omnichannel governance gate MCP server (stdlib http.server) |
| hummbl-mcp-voice | `packages/python/hummbl-mcp-voice/` | 0.1.0 | In-tree | MCP server for vendor-neutral voice interactions (Vapi adapter) |
| arcana | `packages/python/arcana/` | 0.10.19 | In-tree | HUMMBL multi-lens governance and political-philosophy analysis workspace (local package; the PyPI name belongs to another project) |
| hummbl-agent-governance | `packages/python/hummbl-agent-governance/` | 0.2.0 | In-tree | Deterministic Runtime Safety Primitives for Multi-Agent AI Fleets |
| hummbl-eval | `packages/python/hummbl-eval/` | 0.1.0 | In-tree | Evidence-governed evaluation contracts for compositional Human-AI systems |
| hummbl-gitops | `packages/python/hummbl-gitops/` | 0.1.0 | In-tree | Bidirectional multi-agent peer-review GitOps loop |
| wags | `packages/python/wags/` | 0.2.0 | In-tree | Polyglot, air-gappable multi-agent peer review protocol |

Published-version metadata checked on 2026-10-02 UTC: [governance 1.5.1](https://pypi.org/pypi/hummbl-governance/1.5.1/json), [base120 3.1.0](https://pypi.org/pypi/base120/3.1.0/json), [tuples 0.2.2](https://pypi.org/pypi/hummbl-tuples/0.2.2/json), [bus 0.2.1](https://pypi.org/pypi/hummbl-bus/0.2.1/json). Equal tree and published version strings do not certify identical source bytes.

Node packages:

| Package | Path | Tree | npm | Description |
|---------|------|------|-----|-------------|
| @hummbl/mcp-base120 | `packages/node/mcp-base120/` | 0.1.0-canary.0 | Private canary | Read-only, no-egress Base120 MCP catalog |
| @hummbl/mcp-server | `packages/node/mcp-server/` | 1.3.0 | Publish pending | Base120 mental-models MCP server (stdio); registry-ready |

If you add a directory under `packages/python/`, update this table, the
README package table, `docs/architecture/PACKAGES.md`, `.github/workflows/ci.yml`,
and the tag filter in `.github/workflows/publish-pypi.yml` in the same PR.
For `packages/node/`, update the same inventory surfaces and Node CI. Do not
add an npm publish workflow or tag for a package whose manifest is private or
whose admission blockers remain open.

## Setup

Each package has its own `pyproject.toml` and test suite. Install a package for development:

```bash
cd packages/python/<package-name>
pip install -e ".[test]"
```

## Testing

```bash
# Per-package (all 47)
cd packages/python/hummbl-agent-eval-harness && python -m pytest tests/ -v
cd packages/python/arcana && python -m pytest tests/ -v
cd packages/python/hummbl-agent-governance && python -m pytest tests/ -v
cd packages/python/hummbl-eval && python -m pytest tests/ -v
cd packages/python/hummbl-gitops && python -m pytest tests/ -v
cd packages/python/hummbl-sast && python -m pytest tests/ -v
cd packages/python/hummbl-evidence && python -m pytest tests/ -v
cd packages/python/base120 && python -m pytest tests/ -v
cd packages/python/governed-compression && python -m pytest tests/ -v
cd packages/python/hummbl && python -m pytest tests/ -v
cd packages/python/hummbl-axis && python -m pytest tests/ -v
cd packages/python/hummbl-bif && python -m pytest tests/ -v
cd packages/python/hummbl-bus && python -m pytest tests/ -v
cd packages/python/hummbl-cognition && python -m pytest tests/ -v
cd packages/python/hummbl-compass && python -m pytest tests/ -v
cd packages/python/hummbl-contracts && python -m pytest tests/ -v
cd packages/python/hummbl-design-tokens && python -m pytest tests/ -v
cd packages/python/hummbl-free-models && python -m pytest tests/ -v
cd packages/python/hummbl-garage && python -m pytest tests/ -v
cd packages/python/hummbl-governance && python -m pytest tests/ -v
cd packages/python/hummbl-heraldry && python -m pytest tests/ -v
cd packages/python/hummbl-identity && python -m pytest tests/ -v
cd packages/python/hummbl-intel && python -m pytest tests/ -v
cd packages/python/hummbl-invariance && python -m pytest tests/ -v
cd packages/python/hummbl-kernel && python -m pytest tests/ -v
cd packages/python/hummbl-lattice && python -m pytest tests/ -v
cd packages/python/hummbl-lint-config && python -m pytest tests/ -v
cd packages/python/hummbl-rubric-templates && python -m pytest tests/ -v
cd packages/python/hummbl-taxonomy && python -m pytest tests/ -v
cd packages/python/hummbl-tuples && python -m pytest tests/ -v
cd packages/python/hummbl-validation && python -m pytest tests/ -v
cd packages/python/hummbl-validation-framework && python -m pytest tests/ -v
cd packages/python/idp-spec && python -m pytest tests/ -v
cd packages/python/hummbl-mcp && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-base120 && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-basen && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-bif && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-cognitive-ledger && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-coordination-bus && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-discord && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-governance && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-onepassword && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-proton && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-signal && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-utf && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-omnichannel && python -m pytest tests/ -v
cd packages/python/hummbl-mcp-voice && python -m pytest tests/ -v

# Node technical canaries
cd packages/node/mcp-base120 && npm ci && npm test
cd packages/node/mcp-server && npm ci && npm test
```

## CI

- **GitHub Actions** (primary): `.github/workflows/ci.yml` on `ubuntu-latest`.
  Main matrix tests every package on Python **3.11, 3.12, 3.13, 3.14**.
  Two packages declaring `>=3.10` (`hummbl`, `hummbl-kernel`) get an extra
  **3.10** entry. Coverage reporting is conditional on `hummbl-governance`.
- Future-preview job `test-preview` runs all packages on **3.15-dev** with
  `continue-on-error` -- failures are informational and do not block merges.
- Lean is **not** built in CI.
- Node technical canaries run on Node 22 and must pass product-admission,
  generated-artifact, test, and package-content checks. Product manifests use
  `schemas/public/product-admission-v1.schema.json` and the repository
  validator in `tools/scripts/validate_product_manifests.mjs`.
- **Workflow validator**: `.github/workflows/validate-workflows.yml` — enforces SHA-pinning.
- SHA-pinning is required (`sha_pinning_required: true`). Tag refs (`@v4`, `@main`) cause `startup_failure`.

## Conventions

- Python 3.11+ required (kernel `requires-python` is `>=3.10`; treat 3.11 as the fleet floor)
- Node.js 22+ required for Node packages.
- Zero third-party runtime dependencies (stdlib only in production code) -- enforced by `.github/scripts/check_claim_integrity.py`
  - **Documented exceptions** (the only packages with third-party runtime deps, each declared in its `pyproject.toml`): `governed-compression` (`numpy`), `hummbl-free-models` (`pyyaml`), `hummbl-rubric-templates` (`pyyaml`). Intra-repo first-party dependencies (`hummbl-*`, `base120`) do not count as third-party.
- Test dependencies in `[test]` extras only
- Repo license: MIT OR Apache-2.0. Python packages: `MIT OR Apache-2.0`. Node packages: see each `package.json`
- **pyproject.toml template**: `.github/PYPROJECT_TEMPLATE.toml` — copy this when creating a new package to get correct license/author/classifiers/URLs
- Commit format: Conventional Commits
- AI agents may assist with research, review, patch preparation, and operational coordination, but must not be credited in Git commit authorship metadata or commit-message trailers. Do not add `Co-authored-by`, `Generated-by`, `Authored-with`, or equivalent AI/vendor/agent attribution to commits.

## Lock files

Packages with runtime dependencies have a `requirements.lock` file generated by
`uv pip compile pyproject.toml --output-file requirements.lock`. Stdlib-only
packages (zero runtime deps) do not need a lock file. Each lock ends with an
`# inputs-sha256:` line recording the digest of the `requires-python` +
`dependencies` inputs it was compiled from; the `package-parity` CI job
(`python .github/scripts/package_parity.py check`, stdlib only) fails on a
missing, unstamped, or stale lock and on any `packages/python/` directory
absent from `docs/architecture/PACKAGES.md`. When updating a package's
runtime dependencies, regenerate its lock file with
`python .github/scripts/package_parity.py lock <package>` (needs `uv`).
Node packages commit `package-lock.json`; use `npm ci` in CI and package checks.

Every package also has a `requirements-build.lock`: a SHA-256 hash-locked pin
of its build backend, runtime dependencies, `[test]` extra, `build`, and
`cyclonedx-bom`, targeting CPython 3.13 on Linux (the publish runner).
`publish-pypi.yml` installs it with `pip install --require-hashes`, installs the
package with `--no-deps --no-build-isolation`, and builds with `--no-isolation`,
so the release build environment contains only what is hashed in the repo.
Regenerate with `python .github/scripts/lock_build_env.py lock <package>`
(needs `uv`) whenever `pyproject.toml` dependencies, extras, or
`[build-system].requires` change. `check-inputs` (stdlib only) runs in CI and
in the publish workflow and fails closed on a missing or stale lock.

## Pre-PR checklist

1. `git fetch origin` — ensure local refs are current
2. `git rebase origin/main` — PR branch starts from latest
3. Run tests for the affected package(s)
4. If Python files changed, commit locally first, then run `ruff check` on the affected package(s) and `arbiter diff . --base origin/<base-branch> --profile oss --fail-under 45 --noise-threshold 50` (or `--base HEAD~1` for a single new commit) before pushing — matching `.github/workflows/arbiter-quality-gate.yml`. Do not pass `--base HEAD` (whether committed or uncommitted — it compares `HEAD..HEAD` and prints a vacuous `0 files changed` / `100.0 (A)` score); verify the output reports `> 0` Python files changed. Before running either check, confirm `git status --short` shows no modified tracked Python files in the diff — `arbiter diff` selects files from the committed diff but analyzes working-tree contents, so uncommitted edits can pass locally while the pushed commit fails in CI. If `ruff check` or `arbiter diff` fails and you edit files to fix it, commit the fix (or amend only before pushing) and rerun both `ruff check` and `arbiter diff` on the updated commit.
5. If runtime dependencies changed, regenerate `requirements.lock` for the affected package(s) (`python .github/scripts/package_parity.py lock <package>`)
6. If any dependency, extra, or build-system requirement changed, regenerate `requirements-build.lock` (`python .github/scripts/lock_build_env.py lock <package>`)
7. Verify no internal docs (handoffs, AARs, receipts, trackers) are in the public repo
8. If the package set changed: README, this file, `docs/architecture/PACKAGES.md`, CI matrix, publish tag filter

## PR review protocol

Package changes additionally require an accepting non-author review per
GOVERNANCE.md §1.1. That requirement is met by the independent peer review
record (a bus `REVIEW` row or an equivalent PR comment) and is not a per-PR
human approval gate.

Before posting a "looks good" verdict on any PR that cites a regulation,
standard, statute, white-paper, vendor claim, or other external source,
verify the cited primary source in-session using `web_search`/`webfetch`
(or equivalent toolchain) against the authoritative original (publisher,
government register, standards body, canonical vendor docs).

- **Verifiable in-session** — attach a brief primary-source receipt to the
  review (URL + accessed date + relevant excerpt or section). The "looks good"
  verdict is then evidence-backed.
- **Unverifiable in-session** — soften the verdict to **"looks good pending
  citation spot-check"** and quote the specific claim that needs independent
  verification. Do not block the review, but do not give an unqualified
  "looks good" either.
- **No external sources cited** — this checkpoint does not apply; proceed
  with the normal review rubric.

## Public/private boundary

This is a **public** repository. Do not commit:
- Internal handoffs or session transcripts
- AARs (After Action Reviews)
- Internal receipts or audit files
- Operator names, machine hostnames, or internal infrastructure details
- Fleet inventory or audit matrices

Internal artifacts belong in the private `hummbl-io/hummbl-dev` (internal repo — fleet members only) repo.

## Encoding-safe file extraction (Windows)

When extracting files from git (e.g., `git show <ref>:<path>`) on Windows with PowerShell, **never pipe through PowerShell stdout** — it transcodes non-ASCII bytes through the system codepage (CP1252), corrupting UTF-8 content (em-dashes, arrows, math symbols become mojibake).

**Correct method** — use Python `subprocess` with binary capture:
```python
import subprocess, pathlib
result = subprocess.run(['git', 'show', f'{ref}:{path}'], cwd=repo, capture_output=True)
pathlib.Path(dest).write_bytes(result.stdout)  # raw bytes, no transcoding
```

**Verify after extraction** — compare bytes against the git blob:
```python
verify = subprocess.run(['git', 'cat-file', 'blob', f'{ref}:{path}'], cwd=repo, capture_output=True)
assert pathlib.Path(dest).read_bytes() == verify.stdout, "Byte mismatch"
```

**Never use** `Out-File -Encoding utf8` (adds BOM, transcodes through CP1252) or `git show ... > file` in PowerShell (same transcoding issue). If you must use the shell, use `cmd /c "git show ... > file"` which doesn't transcode.

Origin: 2026-08-27 session — mojibake introduced by `Out-File -Encoding utf8` was not caught by a flawed verification check (`chr(0xe7) in text` tested for the wrong codepoint). The correct check is byte-for-byte comparison against the git blob.

## Shell patterns to avoid (Tailscale CLI interception)

On hosts with Tailscale installed, the `tailscale` CLI binary intercepts certain shell patterns that match its subcommand syntax, causing unexpected output or failed commands:

- **`;;` in case statements**: Tailscale's CLI parser can interpret `;;` as a subcommand boundary. Use Python for multi-branch logic instead of shell `case` statements.
- **`tail -N` in piped commands**: The `tail` binary is shadowed or intercepted. Use the `read` tool (with `offset`/`limit`) instead of piping through `tail -3`, `tail -5`, etc.
- **`head -N` in piped commands**: Same issue — use `read` tool or Python `subprocess` with line slicing instead.

When a shell command returns Tailscale help text instead of expected output, this is the likely cause. Switch to the `read` tool or Python-based alternatives.

Origin: 2026-08-28 session — repeated Tailscale CLI output appeared in 3+ shell calls during the oss Phase 3 migration, including one failed command loop.
