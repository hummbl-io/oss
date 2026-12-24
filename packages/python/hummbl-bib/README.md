# hummbl-bib

**Local-first federated epistemic bibliography resolver — Python 3.11+, zero third-party runtime dependencies (stdlib-only).**

`hummbl-bib` indexes any local `.bib` corpus into a single mutable WAL-mode SQLite external-content FTS5 database (storing byte offsets instead of duplicating raw BibTeX), overlays offline `Reinstatement`-aware CC0 Retraction Watch checks, and cascades misses across 4 built-in open scholarly APIs (**Crossref**, **OpenAlex**, **DataCite**, **arXiv**) plus an extensible `ProviderAdapter` plugin protocol.

## Features

- **Zero runtime dependencies:** 100% Python standard library (`sqlite3`, `urllib`, `xml.etree.ElementTree`, `csv`, `hashlib`, `ipaddress`).
- **Incremental WAL SQLite FTS5 L1 index:** Tracks per-shard SHA-256 (`shard_state`) and `mappings/*.json` (`mapping_state`), preserves `COLLATE BINARY` BibTeX keys, and recovers lossless original BibTeX via `(shard_path, byte_offset, byte_len)`.
- **Separate offline Retraction Watch DB:** Syncs Crossref's CC0 Retraction Watch CSV at most once daily (`If-Modified-Since`/ETag with stale-cache fallback) and resolves `retracted`, `expression_of_concern`, `reinstated`, and `none` accurately.
- **Swarm-safe cross-process WAL runtime state:** Shared `provider_circuits`, daily `provider_quotas`, crash-safe single-flight TTL cache (30s leases, atomic stale takeover, jittered backoff), and bounded abstract-free `retrieval_misses` staging (`export-misses`).
- **Epistemic & security guardrails:** Tri-state `resolution_status` (`VERIFIED | NOT_FOUND | UNAVAILABLE`), `verify_metadata_match` (valid-DOI + wrong-title detection), `ProxyHandler({})` + hop-by-hop HTTPS host allowlist & private-IP SSRF checks, NFKC/ASCII ID normalization, FTS5 query sanitization, and all-field indirect prompt-injection scrubbing.

## Quick Start

```bash
# Build or incrementally update the L1 SQLite FTS5 index
hummbl-bib index --bib-dir ./bibliography --mappings-dir ./mappings

# Sync offline CC0 Retraction Watch dataset (optional, daily)
hummbl-bib sync-retractions

# Resolve a DOI, arXiv ID, or BibTeX key (L1 first -> always-on L2 fallback)
hummbl-bib resolve 10.1017/cbo9780511803161 --expected-title "Causality"

# Deterministic offline verification (L1 + local Retraction Watch only)
hummbl-bib resolve 10.1017/cbo9780511803161 --local-only

# Search L1 FTS5 + L2 discovery cascade
hummbl-bib search "causal diagrams" --limit 5

# Export recurring L1 misses for weekly/monthly reviewed corpus promotion
hummbl-bib export-misses --min-sessions 2
```

## License

MIT OR Apache-2.0, at your option. See [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
