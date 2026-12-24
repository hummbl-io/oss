# Changelog

All notable changes to **hummbl-cognition** are documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **License:** the package is now offered under MIT OR Apache-2.0, at your option. It was Apache-2.0 only.

### Fixed
- **Consolidation and research stop when the kill switch cannot be read.** With no
  `HUMMBL_STATE_DIR` or `KILL_SWITCH_STATE_DIR`, or with a missing, damaged, unsigned or
  wrongly signed state file, both used to run as if nothing was stopped. They now exit
  with an error. **Breaking:** set the folder and the signing key
  (`HUMMBL_SIGNING_SECRET`), and write a signed state, before upgrading a scheduled job.
  Requires `hummbl-governance` 1.6.0 or later, the first release with the strict check.

## [0.2.0] - 2026-12-16

First release published through the estate's trusted-publishing workflow (OIDC, `publish-pypi.yml`), with PEP 740 attestations on wheel and sdist. Supersedes the unattested 0.1.0 batch upload of 2026-08-18.

### Fixed
- `validate_integrity` now advances the chain predecessor on every line, so one rejected
  entry no longer reports every later `previous_hash` link as broken.
- Open Brain briefings pool also reads the fleet briefings state directory (internal path), where briefing jobs write;
  `HUMMBL_BRIEFINGS_DIRS` overrides.
- `memory_search` MCP tool accepts `bibliography` as a source.

### Added
- Open Brain pools `closeouts` (secondary CLP ledgers, `HUMMBL_SECONDARY_LEDGERS`),
  `handoffs` (`HUMMBL_HANDOFF_DIRS`) and `aar` (`HUMMBL_AAR_DIRS`), searched by default.
- Scavenged cognition subsystem from hummbl-cognition (archived):
  - 48 Python modules (ledger_writer, query, boot_context, server, consolidator, indexer, retriever, models, state_manager, verified_writer, migration, schema_validator, feedback_tracker, lattice_advisor, belonging_check, hrsi_checkin, hrsi_bridge_client/server, working_memory, mcp_server, mcp_cognitive_state, mcp_working_memory, agenthub_bridge, autoresearch_bridge, research_processor, scoring_lenses, session_artifacts, surface_audit, duplicate_detector, issue_quality, issueops_harvest/receipt, startup_context, client, and 17 receipt modules)
  - sigil_forge/ subpackage (15 modules: compiler, engine, parser, IR, policy, preprocessors, receipts, retrievers, rituals, roles, critique, evals, graph, race)
  - 16 JSON Schema files for receipt validation
  - seed_registries/ and data/ directories
  - CLI entry point (__main__.py) with post, query, validate, state, boot, search, reindex commands
- pyproject.toml with hummbl-bus dependency and optional hummbl-governance extra
- Updated README, AGENTS.md, hummbl.repo.yaml to reflect actual codebase

## [v0.1.0] - 2026-06-25

### Added
- Initial governance artifact stack per HUMMBL Repo Standard v0.1.
- CODEOWNERS, CHANGELOG.md established.
