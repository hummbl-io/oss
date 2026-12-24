# hummbl-mcp-bibliography

**Thin stdio MCP server shim for `hummbl-bib` — zero third-party runtime dependencies (stdlib-only).**

Exposes local-first bibliographic resolution (L1 WAL SQLite FTS5 + offline CC0 Retraction Watch -> always-on 4-provider L2 fallback) to any MCP-compatible agent client over newline-delimited JSON-RPC 2.0 stdio.

## Exposed Tools

- `bib_resolve`: Resolve a DOI, arXiv ID, or BibTeX key (`L1 -> L2`) with optional `expected_title`/`expected_authors` cross-checking (`metadata_match`), `--local-only`, and `--commercial-safe-only`.
- `bib_search`: Search L1 FTS5 and supplement from L2 open scholarly APIs on miss.
- `bib_verify_batch`: Verify a batch of citations (defaults `include_abstract=false` against indirect prompt injection).
- `bib_status`: Inspect L1 index stats, Retraction Watch availability, and shared WAL runtime state.
- `bib_taxonomy_grounding` *(optional — registered only when `HUMMBL_BIB_CROSSWALK_PATH` points to a JSON crosswalk file)*: Resolve canonical local citations mapped to a taxonomy or Base120 operator tag.

All responses containing external L2 metadata are wrapped in a structural untrusted-data envelope (`untrusted_external_data: true`).

## Requirements

`hummbl-bib` must be importable at runtime. From a monorepo checkout the server falls back to the sibling `hummbl-bib/src` tree automatically; for installed-package use, install `hummbl-bib` into the same environment (or put its `src/` on `PYTHONPATH`) once it is published — `hummbl-bib` is currently unpublished, so `pip install hummbl-mcp-bibliography` alone is not sufficient.

## Environment Variables

- `HUMMBL_BIB_INDEX_DB` (default: `dist/bibliography.sqlite`)
- `HUMMBL_BIB_CORPUS_ROOT` (optional corpus root for O(1) raw BibTeX recovery)
- `HUMMBL_BIB_RETRACTIONS_DB` (default: `.cache/retraction_watch.sqlite`)
- `HUMMBL_BIB_STATE_DB` (default: `.cache/hummbl-bib-state.sqlite`)
- `HUMMBL_BIB_CROSSWALK_PATH` (optional JSON crosswalk enabling `bib_taxonomy_grounding`)

## License

MIT OR Apache-2.0, at your option. See [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
