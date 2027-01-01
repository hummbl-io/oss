# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- The README has an install step and a first example that runs. It no longer names files and
  folders that are not in this repository.
- `make validate` no longer calls two scripts that are not in this repository, so it can finish.

## [0.3.0] - 2026-12-24

### Breaking Changes
- **RFC 8785 (JCS) canonical serialization:** `TypedTuple.to_json()`, `TypedTuple.hash`,
  and `reference_impl/` (Python, TypeScript, Go, Rust) now implement RFC 8785 (JCS) —
  compact JSON, UTF-16 code-unit key sort, ES6 shortest round-trip numbers (replacing
  bespoke 4-decimal float stringification that caused cross-language divergence on `0.0`
  and precision collisions below `1e-4`), raw UTF-8 strings, and recursive `None` omission.
  Non-finite floats (`NaN`, `+/-Infinity`) raise `ValueError`.
- **Transitive Git-commit-style hash chaining:** `TypedTuple.hash` now excludes only
  `signature` and **includes `previous_hash`**, so every chained tuple's hash commits
  transitively to its full ancestry (fixing a 3-node prefix-splice vulnerability). Use
  `TypedTuple.content_hash` for chain-independent content deduplication (excludes
  `previous_hash`, `args_hash`, and `signature`).
- **Top-level `previous_hash` envelope parity:** TypeScript, Go, and Rust reference
  implementations now place `previous_hash` at the top-level envelope, matching Python
  `IDPTuple` and `schemas/extensions/hash_chaining.schema.json`.

### Added
- **Records written before 0.3.0 can still be checked.** 0.3.0 changed how a tuple is hashed, so
  an untouched 0.2.x chain fails `verify_sequence`. `canonical_hash_v1(record)` and
  `verify_sequence_v1(records)` apply the old rule to saved records. Pass `last_hash=` to also
  protect the last record, which nothing in the chain points at.
- **Deep immutability (`TypedTuple.__post_init__`):** Nested `dict`/`list`/`set` fields are
  recursively frozen (`MappingProxyType`/`tuple`/`frozenset`) so post-construction mutation
  cannot silently alter `.hash`. `to_dict()` returns plain JSON-native `dict`/`list` containers.
- **`tuple_type` lock:** Concrete subclasses reject spoofed `tuple_type` values at construction
  and `from_dict()` time; base `TypedTuple` rejects empty `tuple_type`.
- **Runtime schema validation (`hummbl_tuples.validation`):** Added `TypedTuple.validate()`,
  `TupleValidationError`, and `from_dict(..., strict=True)` enforcing required non-empty fields,
  closed enums, `path_steps` structure, numeric bounds, 64-hex hash patterns, finite floats, and
  unknown-key rejection across all 22 concrete tuple classes.
- **`IDPTuple.args_hash` envelope field:** Reconciled Layer 4 `args_hash` with
  `schemas/extensions/hash_chaining.schema.json` (omitted when `None`; included in transitive
  `.hash`, excluded from `.content_hash`, 64-hex validated).
- **Merkle-DAG polytomy-native `ReasoningStepTuple` (`schemas/reasoning_step.schema.json`):**
  Preserves full DAG topology (`ROOT`, `LINEAR`, `SOFT_POLYTOMY`, `HARD_POLYTOMY`, `RETICULATION`)
  with multi-parent transitive SHA-256 `previous_hashes`, `verify_dag()`, and lossless
  `from_reasoning_trace_v1()` / `to_reasoning_trace_v1()` converters.
- **Metadata & spec reconciliation:** Synced `governance.yml` (`version: 0.3.0`, removed stale
  `tests: 30`), regenerated `registry/manifest.json` (35 schemas), and added `claim`, `objective`,
  and `content` to `CANONICAL_SERIALIZATION_v1.md` §12.
- `hummbl_tuples.canonical` stdlib-only RFC 8785 (JCS) module (`canonical_json`,
  `canonical_hash`, `canonical_content_hash`, `format_jcs_number`).
- `TypedTuple.content_hash` property and `verify_sequence(tuples, require_genesis=True)`.
- 22 cross-language RFC 8785 + transitive hash-chain conformance vectors verified
  byte-identically across Python, TypeScript, Go, and Rust.
- Real transitive chain hashes in `examples/hash_chaining/chain_step{1,2,3}.json`.

### Changed
- **License is now MIT OR Apache-2.0** (was Apache-2.0 only), at your option.

### Fixed
- **Canonical JSON refuses raw bytes.** `bytes`, `bytearray` and `memoryview` were written as a
  list of numbers, so `b"ab"` and `[97, 98]` had the same hash. They now raise `TypeError`.
- **Clear errors for bad object keys.** A key that is not text raised `AttributeError`, and one
  with half of a UTF-16 pair raised `UnicodeEncodeError`. They now raise `TypeError` and
  `ValueError`, like bad values.
- **Spec and reference README now state one set of rules.** The code follows RFC 8785,
  but the examples and conformance list in `CANONICAL_SERIALIZATION_v1.md`, and
  the reference README, still required the old ones: numbers as 4-decimal strings, UTF-8 key
  order, and a hash without `previous_hash`. Anyone following those would have produced
  different hashes. No change to behaviour.

## [0.2.2] - 2026-09-21

### Changed
- Retired-name remediation: README, TUPLES_v2 spec, and `base.py` comments now
  say Krineia instead of VERUM (name retired 2026-05-04). ADR-004 is an
  immutable decision record and keeps its original text and filename. No
  behavior change.

## [0.2.1] - 2026-09-08

### Fixed
- Published wheel omitted the `hummbl_tuples.simulation` subpackage and `governance.yml` package data — `[tool.setuptools] packages` only listed `hummbl_tuples`, so `python -m hummbl_tuples.simulation` (documented in the README) failed against the installed 0.2.0 package. (oss#145)

### Added
- Multi-actor epistemic invariants MA-1 through MA-4: `independence_class` required on events; AGENT_INFERENCE must declare `epistemic_permission`; HANDOFF_EVENT must carry `preserved_dissent`; USER_RATIFICATION cannot authorize or execute actions. Four new invalid fixtures. Harvested from standalone hummbl-tuples `f1470c1`.
- Initial public release

## [0.2.0] - 2026-06-22

### Added
- Initial release on PyPI
