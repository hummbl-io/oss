# Changelog

## [Unreleased]

### Changed

- **The MCP server module is now `bif_server`.** It used to install as `mcp_server`, a name `hummbl-governance` also installed, so having both could stop the `bif` command from starting. Run it with `python -m bif_server`; source-checkout paths still work. If you have both installed, upgrade both, then run `pip install --force-reinstall --no-deps hummbl-bif` if its server or command is missing: older versions share one file, and upgrading one can remove it.
- **License:** the package is now offered under MIT OR Apache-2.0, at your option. It was Apache-2.0 only.

## 1.0.1 (2026-08-12)

- Migrated source into hummbl-io/oss monorepo
- Added proper PyPI metadata (authors, keywords, classifiers)

## 1.0.0

- Initial release: Batch Ingestion Framework
- CLI tool (`bif`) for systematic technical knowledge acquisition
- MCP server for AI assistant integration
- Template system for common platform types
