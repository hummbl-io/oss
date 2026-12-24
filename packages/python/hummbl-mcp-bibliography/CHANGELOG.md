# Changelog

All notable changes to `hummbl-mcp-bibliography` will be documented in this file.

## [Unreleased]

### Changed

- **License:** the package is now offered under MIT OR Apache-2.0, at your option. It was Apache-2.0 only.

## [0.1.0] - 2026-12-16

### Added
- Initial Phase 1B stdio JSON-RPC 2.0 MCP server shim for `hummbl-bib`.
- Core tools: `bib_resolve`, `bib_search`, `bib_verify_batch`, `bib_status`, plus conditional `bib_taxonomy_grounding` when `HUMMBL_BIB_CROSSWALK_PATH` is configured.
- Structural untrusted-data envelope for external L2 responses and UTF-8 stdio handling.
