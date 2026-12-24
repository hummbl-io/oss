# Changelog

All notable changes to `hummbl-bib` will be documented in this file.

## [Unreleased]

### Changed

- **License:** the package is now offered under MIT OR Apache-2.0, at your option. It was Apache-2.0 only.

## [0.1.0] - 2026-12-16

### Added
- Initial Phase 1A release: zero-dependency Python 3.11+ local-first epistemic bibliography resolver.
- Brace-depth BibTeX parser with UTF-8 `(byte_offset, byte_len)` slice recovery.
- Single mutable WAL SQLite external-content FTS5 L1 indexer (`shard_state`, `mapping_state`, `COLLATE BINARY` `bibkey`, non-unique normalized `doi`).
- Separate offline CC0 Retraction Watch SQLite store (`Reinstatement`-aware, daily `If-Modified-Since`/ETag sync with stale-cache fallback).
- Cross-process WAL SQLite runtime state (`provider_circuits`, `provider_quotas`, crash-safe single-flight TTL cache, bounded abstract-free `retrieval_misses`, `export-misses` CLI).
- `ProviderAdapter` Protocol and 4 built-in L2 providers (`CrossrefProvider`, `OpenAlexProvider`, `DataCiteProvider`, `ArxivProvider`).
- Security guardrails: NFKC/ASCII ID normalization, Crossref/SICI DOI regex + `..` traversal rejection, `ProxyHandler({})` + hop-by-hop HTTPS host allowlist & private-IP SSRF checks, FTS5 query sanitizer, all-field prompt-injection scrubbing, and `verify_metadata_match`.
- Canonical JSON Schemas (`resolved_citation.v0.1.schema.json`, `retrieval_miss_receipt.v0.1.schema.json`) and `hummbl-bib` CLI.
