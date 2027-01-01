# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- The README has a first example that runs, and the development install uses the right folder.

### Changed

- **License:** the package is now offered under MIT OR Apache-2.0, at your option. It was Apache-2.0 only.

### Added
- (placeholder for upcoming changes)

## [0.1.0] - 2026-08-22

### Added
- Initial PyPI release of the hummbl package
- Reasoning primitives (`reasoning.py`) — plans, hypotheses, observations, evaluations, decisions, reflections
- Scientific method and quality assessment protocols (`protocols.py`)
- Planning primitives (`planner.py`)
- Capture from existing artifacts or live runtime hooks (`capture.py`)
- Local analysis of reasoning traces (`analyzer.py`)
- Scoring reasoning artifacts (`scoring.py`)
- Visualization of reasoning traces (`visualize.py`)
- Command-line interface (`cli.py`)
- Zero runtime dependencies (stdlib-only)
- Apache-2.0 license
