# governed-compression

[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)

Public research implementation surface for governed vector and KV-cache compression.

Learn more at [hummbl.io](https://hummbl.io).

## Purpose

This repo exists to provide a better implementation surface than the current fragmented TurboQuant-adjacent landscape.

Core goals:

- CPU reference implementation first
- reproducible benchmarks
- Windows via WSL2 first
- tuple-based experiment logging from day one
- method comparison across TurboQuant-style, QJL, and simple baselines

## Initial Scope

- vector encode / decode
- approximate dot product
- distortion metrics
- simple benchmark harness
- experiment logging

This repo is not yet a full inference-runtime integration project.

## Layout

```text
governed_compression/
  core/
  bench/
  logging/
tests/
examples/
docs/
```

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
python -m governed_compression.cli
```

## Repository Health

See [REPO_HEALTH.md](docs/REPO_HEALTH.md) for the authoritative repository
health contract and validation checks.

## Current Status

Stage 1 scaffold only.


## HUMMBL Ecosystem

This package is part of the [HUMMBL](https://github.com/hummbl-io/oss) open-source AI governance architecture.

| Repo | Purpose |
|------|---------|
| [hummbl-governance](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/README.md) | Governance runtime — kill switch, circuit breaker, cost governor (see [PRIMITIVES.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/PRIMITIVES.md) and [public-claims.md](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/docs/public-claims.md) for the versioned primitive inventory) |
| [mcp-server](https://github.com/hummbl-io/mcp-server) (internal repo — fleet members only) | MCP server for Base120 mental models — 120 reasoning operators for Claude/Cursor |
| [base120](https://github.com/hummbl-io/oss/blob/main/packages/python/base120/README.md) | 120 mental models for structured reasoning — stdlib-only Python library |
| [CRAB protocol](https://github.com/hummbl-io/oss/blob/main/docs/architecture/NOMENCLATURE.md#2-crab--scoped-conventions-do-not-silently-merge) | CRAB turn-execution protocol (Check, Reason, Act, Bus) for multi-agent turn execution |
| [docs](https://github.com/hummbl-io/docs) (internal repo — fleet members only) | Canonical public documentation — Mintlify-powered |
| [hummbl-toolkit](https://github.com/hummbl-io/hummbl-toolkit) (internal repo — fleet members only) | HUMMBL utility toolkit |

Learn more at [hummbl.io](https://hummbl.io).

---

## Author

**HUMMBL** — [hummbl.io](https://www.hummbl.io)

- GitHub: [@hummbl-io](https://github.com/hummbl-io)
- Website: [hummbl.io](https://www.hummbl.io)
