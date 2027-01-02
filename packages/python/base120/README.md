# Base120

![base120 hero](docs/hero.svg)


**120 named mental models for structured reasoning — a stdlib-only Python library.**

**Version 3.1.0** · [Changelog](CHANGELOG.md) · [PyPI](https://pypi.org/project/base120/) · [Documentation](docs/) · [Examples](examples/) · [Contributing](CONTRIBUTING.md)

Use them to analyze problems, design systems, and make decisions — whether you are a human, an AI agent, or a fleet of both.

[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT_OR_Apache--2.0-blue)](LICENSE)
[![Models](https://img.shields.io/badge/models-120-brightgreen)]()
[![Domains](https://img.shields.io/badge/domains-6-blue)]()
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)
[![Dependencies](https://img.shields.io/badge/dependencies-0-success)]()
[![CI](https://github.com/hummbl-io/oss/actions/workflows/ci.yml/badge.svg)](https://github.com/hummbl-io/oss/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/base120)](https://pypi.org/project/base120/)
[![Code of Conduct](https://img.shields.io/badge/CoC-Contributor%20Covenant-ff69b4)](CODE_OF_CONDUCT.md)
[![Security](https://img.shields.io/badge/security-policy-blue)](SECURITY.md)

---

## Quick Start

```bash
pip install base120
```

```python
from base120 import Engine

engine = Engine()
operator = engine.get("P6")
print(operator.name)  # → Point-of-View Anchoring

prompt = engine.prompt("P6", "How should we price the certification tier?")
print(prompt)
```

That's it. Zero dependencies. No network calls. No telemetry. Just 120 reasoning primitives you can call from any Python 3.11+ environment.

---

## Table of Contents

- [What is Base120?](#what-is-base120)
- [The 6 Transformation Families](#the-6-transformation-families)
- [The 120 Models](#the-120-models)
- [Installation](#installation)
- [Python SDK](#python-sdk)
- [CLI](#cli)
- [MCP Server](#mcp-server)
- [Ledger](#ledger)
- [Examples](#examples)
- [Why Base120?](#why-base120)
- [Comparison](#comparison)
- [Consuming the Registry](#consuming-the-registry)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [License](#license)

---

## What is Base120?

Base120 is a **canonical registry of 120 mental models** organized into 6 transformation families, with a stdlib-only Python SDK for programmatic access.

Each model is a **named, versioned reasoning primitive** — not a vague platitude, but a specific operator you can apply to a problem, generate a prompt from, and persist a governance-readable record of.

### Design Principles

- **Stdlib-only**: Zero third-party runtime dependencies. The entire library runs on Python 3.11+ with no installs beyond `pip install base120`.
- **Reproducible lookup** — The same registry and operator code produce the same operator. The SDK builds prompts locally.
- **Tuple-native** — Save a four-field summary with `ledger.append(result.to_tuple())`.
- **Agent access** — A [separate MCP server](#mcp-server) exposes the registry and prompt tools.
- **Human-friendly**: The CLI and Python API are equally usable by a human in a terminal and an AI agent in a pipeline.
- **Frozen canon**: The 120-model registry is versioned and frozen. Implementations in other languages conform to this registry.

### What Base120 is NOT

- **Not an LLM**: Base120 doesn't call models. It provides the reasoning structure; you provide the intelligence (human or AI).
- **Not a prompt library**: Base120 generates operator-specific prompts, but the operators themselves are the value — structured reasoning primitives, not canned text.
- **Not a framework**: No base classes to inherit, no decorators to apply, no middleware to configure. Import, call, done.
- **Not a SaaS**: No API keys, no rate limits, no vendor lock-in. The registry is a YAML file you can read with any language.

---

## The 6 Transformation Families

Base120 organizes mental models into 6 families based on the type of cognitive transformation they perform:

| Family | Code | Focus | Question it answers | Example Models |
|--------|------|-------|---------------------|----------------|
| **Perspective** | P | Viewpoints, framing, empathy | "How else can I see this?" | P1 First Principles Framing, P5 Empathy Mapping, P10 Context Windowing |
| **Inversion** | IN | Counterfactuals, negation, contradiction | "What if the opposite is true?" | IN1 Subtractive Thinking, IN2 Premortem Analysis, IN6 Inverse/Proof by Contradiction |
| **Composition** | CO | Building, combining, layering | "How do I assemble this from parts?" | CO1 Synergy Principle, CO5 Emergence, CO10 Pipeline Orchestration |
| **Decomposition** | DE | Breaking down, isolating, factoring | "What are the pieces?" | DE1 Root Cause Analysis (5 Whys), DE5 Dimensional Reduction, DE8 Work Breakdown Structure |
| **Recursion** | RE | Self-reference, iteration, meta-reasoning | "How does this feed back on itself?" | RE1 Recursive Improvement (Kaizen), RE5 Fractal Reasoning, RE8 Bootstrapping |
| **Systems** | SY | Dynamics, emergence, control | "How does the whole behave?" | SY1 Leverage Points, SY13 Incentive Architecture, SY18 Measurement & Telemetry |

### Why 6 families?

Most mental-models resources present a flat list of 50-100 models with no structure. Base120's 6-family taxonomy gives you:

- **A navigation map**: Know which family to reach for based on the type of thinking you need.
- **A completeness check**: Each family has 20 models, so you can tell when you've exhausted a mode of thinking.
- **A composition grammar**: Families chain naturally — Perspective → Inversion → Decomposition → Composition → Recursion → Systems is a common decision-making arc.

### Family deep dives

- [Perspective (P)](#domain-p--perspective-p1p20) — 20 operators for viewpoints, framing, and empathy
- [Inversion (IN)](#domain-in--inversion-in1in20) — 20 operators for counterfactuals, negation, and contradiction
- [Composition (CO)](#domain-co--composition-co1co20) — 20 operators for building, combining, and layering
- [Decomposition (DE)](#domain-de--decomposition-de1de20) — 20 operators for breaking down, isolating, and factoring
- [Recursion (RE)](#domain-re--recursion-re1re20) — 20 operators for self-reference, iteration, and meta-reasoning
- [Systems (SY)](#domain-sy--systems-sy1sy20) — 20 operators for dynamics, emergence, and control

---

## The 120 Models

<details>
<summary><strong>Click to expand the full model list</strong></summary>

### Domain P - Perspective (P1-P20)

- P1 First Principles Framing
- P2 Stakeholder Mapping
- P3 Identity Stack
- P4 Lens Shifting
- P5 Empathy Mapping
- P6 Point-of-View Anchoring
- P7 Perspective Switching
- P8 Narrative Framing
- P9 Cultural Lens Shifting
- P10 Context Windowing
- P11 Role Perspective-Taking
- P12 Temporal Framing
- P13 Spatial Framing
- P14 Reference Class Framing
- P15 Assumption Surfacing
- P16 Identity-Context Reciprocity
- P17 Frame Control & Reframing
- P18 Boundary Object Selection
- P19 Sensemaking Canvases
- P20 Worldview Articulation

### Domain IN - Inversion (IN1-IN20)

- IN1 Subtractive Thinking
- IN2 Premortem Analysis
- IN3 Problem Reversal
- IN4 Contra-Logic
- IN5 Negative Space Framing
- IN6 Inverse/Proof by Contradiction
- IN7 Boundary Testing
- IN8 Contrapositive Reasoning
- IN9 Backward Induction
- IN10 Red Teaming
- IN11 Devil's Advocate Protocol
- IN12 Failure First Design
- IN13 Opportunity Cost Focus
- IN14 Second-Order Effects (Inverted)
- IN15 Constraint Reversal
- IN16 Inverse Optimization
- IN17 Counterfactual Negation
- IN18 Kill-Criteria & Stop Rules
- IN19 Harm Minimization (Via Negativa)
- IN20 Antigoals & Anti-Patterns Catalog

### Domain CO - Composition (CO1-CO20)

- CO1 Synergy Principle
- CO2 Chunking
- CO3 Functional Composition
- CO4 Interdisciplinary Synthesis
- CO5 Emergence
- CO6 Gestalt Integration
- CO7 Network Effects
- CO8 Layered Abstraction
- CO9 Interface Contracts
- CO10 Pipeline Orchestration
- CO11 Pattern Composition (Tiling)
- CO12 Modular Interoperability
- CO13 Cross-Domain Analogy
- CO14 Platformization
- CO15 Combinatorial Design
- CO16 System Integration Testing
- CO17 Orchestration vs Choreography
- CO18 Knowledge Graphing
- CO19 Multi-Modal Integration
- CO20 Holistic Integration

### Domain DE - Decomposition (DE1-DE20)

- DE1 Root Cause Analysis (5 Whys)
- DE2 Factorization
- DE3 Modularization
- DE4 Layered Breakdown
- DE5 Dimensional Reduction
- DE6 Taxonomy/Classification
- DE7 Pareto Decomposition (80/20)
- DE8 Work Breakdown Structure
- DE9 Signal Separation
- DE10 Abstraction Laddering
- DE11 Scope Delimitation
- DE12 Constraint Isolation
- DE13 Failure Mode Analysis (FMEA)
- DE14 Variable Control & Isolation
- DE15 Decision Tree Expansion
- DE16 Hypothesis Disaggregation
- DE17 Orthogonalization
- DE18 Scenario Decomposition
- DE19 Critical Path Unwinding
- DE20 Partition-and-Conquer

### Domain RE - Recursion (RE1-RE20)

- RE1 Recursive Improvement (Kaizen)
- RE2 Feedback Loops
- RE3 Meta-Learning (Learn-to-Learn)
- RE4 Nested Narratives
- RE5 Fractal Reasoning
- RE6 Recursive Framing
- RE7 Self-Referential Logic
- RE8 Bootstrapping
- RE9 Iterative Prototyping
- RE10 Compounding Cycles
- RE11 Calibration Loops
- RE12 Bayesian Updating in Practice
- RE13 Gradient Descent Heuristic
- RE14 Spiral Learning
- RE15 Convergence-Divergence Cycling
- RE16 Retrospective -> Prospective Loop
- RE17 Versioning & Diff
- RE18 Anti-Catastrophic Forgetting
- RE19 Auto-Refactor
- RE20 Recursive Governance (Guardrails that Learn)

### Domain SY - Systems (SY1-SY20)

- SY1 Leverage Points
- SY2 System Boundaries
- SY3 Stocks & Flows
- SY4 Requisite Variety
- SY5 Systems Archetypes
- SY6 Feedback Structure Mapping
- SY7 Path Dependence
- SY8 Homeostasis/Dynamic Equilibrium
- SY9 Phase Transitions & Tipping Points
- SY10 Causal Loop Diagrams
- SY11 Governance Patterns
- SY12 Protocol/Interface Standards
- SY13 Incentive Architecture
- SY14 Risk & Resilience Engineering
- SY15 Multi-Scale Alignment
- SY16 Ecosystem Strategy
- SY17 Policy Feedbacks
- SY18 Measurement & Telemetry
- SY19 Meta-Model Selection
- SY20 Systems-of-Systems Coordination

**Total: 120 models.** Full registry in [`Base120_Canonical_Model_Registry.yaml`](Base120_Canonical_Model_Registry.yaml).

</details>

---

## Installation

### From PyPI

```bash
pip install base120
```

### From source

```bash
git clone https://github.com/hummbl-io/oss.git && cd oss/packages/python/base120
pip install -e ".[test]"
```

### Requirements

- Python 3.11+
- Zero runtime dependencies (stdlib only)

---

## Python SDK

### Core API

```python
from base120 import Engine, Ledger

engine = Engine()

# Look up an operator by ID
operator = engine.get("P6")
print(operator.name)  # → Point-of-View Anchoring
print(operator.family)  # → P
print(operator.definition)  # → Establish and maintain a consistent reference frame before analysis begins

# Generate a prompt for a person or model to answer
problem = "How should we price the certification tier?"
print(engine.prompt("P6", problem))

# Supply the recommendation and confidence after reviewing the problem
result = engine.record(
    "P6",
    problem,
    "Anchor the offer to the compliance officer's risk budget.",
    0.85,
)

# Append a summary of the application
ledger = Ledger("base120-ledger.jsonl")
ledger.append(result.to_tuple())
```

### Engine methods

The selection example below uses the [source checkout](#from-source).
The published 3.1.0 SDK accepts `select(problem, n)` and does not yet
support `matches_only` or prefer exact names in ties.

| Method | Returns | Description |
|--------|---------|-------------|
| `engine.get(code)` | `Operator` or `None` | Look up an exact, case-sensitive code such as `"DE5"` |
| `engine.list(family=None)` | `list[Operator]` | List all operators or filter by family |
| `engine.families()` | `list[str]` | List the six family codes |
| `engine.family_codes(family)` | `list[str]` | List the operator codes in a family |
| `engine.select(problem, n=5, *, matches_only=False)` | `list[tuple[Operator, float]]` | Rank operators by keyword overlap with a name or problem description |
| `engine.prompt(code, problem)` | `str` | Build a prompt asking for a recommendation, confidence and reasoning |
| `engine.record(code, problem, recommendation, confidence, **metadata)` | `ApplyResult` | Create an in-memory record with an application UUID (`evidence_id`) |

Use `engine.get("DE5")` when you know the code. For a name or a problem
description, `select` scores the fraction of distinct query keywords found
in each operator's name and definition. A score measures word overlap.
Supply your confidence in a recommendation separately.

By default, `select` returns five rows even when every score is zero. Use
`matches_only=True` to omit zero scores and get `[]` when nothing matches.
Ask for at least two results to check for a tie. An exact name wins a tie
regardless of case or extra whitespace. Otherwise, the operator with fewer
distinct keywords ranks first for equal positive scores.

```python
from base120.engine import Engine

engine = Engine()
rows = engine.select("Lens Shifting", n=2, matches_only=True)
assert [(op.code, score) for op, score in rows] == [("P4", 1.0), ("P9", 1.0)]

assert engine.select("Should our team push or retreat?", matches_only=True) == []
rows = engine.select("What stop rules should trigger retreat?", matches_only=True)
assert rows[0][0].code == "IN18"
```

IN18 (Kill-Criteria & Stop Rules) suggests agreeing on a condition for
retreat before committing to a push. A team might decide to fall back
if it loses sight of both flanks. Check the definition before using a
suggestion. The selector treats “match” in “lose the match” and “match
the complexity” as the same keyword.

### Operator attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `operator.code` | `str` | The operator code (e.g., `"P6"`) |
| `operator.name` | `str` | Human-readable name (e.g., `"Point-of-View Anchoring"`) |
| `operator.family` | `str` | The transformation family (e.g., `"P"`) |
| `operator.definition` | `str` | What the operator does |

---

## CLI

```bash
# List all 120 operators
base120 list

# Inspect one operator
base120 get P6

# Generate an operator-specific prompt for a problem
base120 prompt P6 "How should we price the certification tier?"

# List the 6 transformation families
base120 families

# Render the ledger as an image, then read it back
base120 glyph render --format png -o ledger.png
base120 glyph decode ledger.png
```

### CLI examples

```bash
$ base120 get IN2
IN2: Premortem Analysis
  Family:     IN — Inversion
  Definition: Assume failure has occurred and work backward to identify causes

$ base120 prompt IN2 "Should we migrate from REST to GraphQL?"
You are applying the Base120 reasoning operator IN2: Premortem Analysis (IN family).

Operator definition: Assume failure has occurred and work backward to identify causes

Problem: Should we migrate from REST to GraphQL?

Apply this operator rigorously to the problem. Return a JSON object with exactly these keys:
  "recommendation": string — your primary output
  "confidence": float 0.0–1.0 — your certainty
  "reasoning": string — key steps that led to the recommendation
```

---

## MCP Server

The [Python MCP server](../hummbl-mcp-base120/README.md) is a separate
package. To install it from an OSS checkout, run this from the repository root.

```bash
python -m pip install ./packages/python/hummbl-mcp-base120
```

Use `hummbl-mcp-base120` as the command for a local stdio connection.

### Configuration for Claude Code

Add to your [Claude Code](https://docs.anthropic.com/en/docs/claude-code) MCP config:

```json
{
  "mcpServers": {
    "base120": {
      "command": "hummbl-mcp-base120"
    }
  }
}
```

### Configuration for Cursor

Add to your [Cursor](https://docs.cursor.com/context/model-context-protocol) MCP config:

```json
{
  "mcpServers": {
    "base120": {
      "command": "hummbl-mcp-base120"
    }
  }
}
```

Use `base120_get` for exact codes and `base120_select` for keyword suggestions.
The server also exposes `base120_list`, `base120_families`, `base120_prompt`
and `base120_record`.

---

## Ledger

Use `Ledger` for a compact summary. To compare a recommendation with what
happened later, also save the full `ApplyResult` in your application.

```python
from dataclasses import asdict
from base120 import Engine, Ledger

engine = Engine()
ledger = Ledger("decisions.jsonl")
result = engine.record(
    "DE1",
    "Why did checkout break after the last release?",
    "Check the payment schema before deployment.",
    0.9,
    evidence="incident-42",
    reasoning="A renamed field passed tests that used an outdated fixture.",
)
application = asdict(result)
ledger.append(result.to_tuple())

# Example observation from the next release, linked in your application
observation = {
    "evidence_id": application["evidence_id"],
    "release": "v2.4",
    "outcome": "The schema check caught a missing field before deployment.",
}
```

Save `application` and `observation` separately from the ledger. Each call to
`record()` assigns a new `evidence_id`, even for repeated uses of the same
operator. The full record keeps the problem, operator code and name,
recommendation and confidence. Extra keywords such as `evidence` and
`reasoning` go into `metadata`.

### Ledger tuple format

`ledger.append(result.to_tuple())` writes one JSON object per line.

| Field | Value |
|-------|-------|
| `id` | Operator code, such as `DE1` |
| `time` | UTC timestamp when `to_tuple()` ran |
| `state` | Recommendation text |
| `drift` | `1.0 - confidence`, rounded to six decimal places |

`ledger.project()` returns these four fields in insertion order. The tuple
omits the application UUID, problem and metadata. `ledger.cut(0.5)` returns
entries whose drift strictly exceeds 0.5. Drift reflects the confidence you
supplied. A later success or failure leaves it unchanged.

---


## Glyph

A glyph is a round-trippable image encoding of a ledger. It has two layers:

| Layer | Content | Purpose |
|-------|---------|---------|
| Visual | 6 × 20 grid (one row per family, one cell per operator), an order strip, and a digest strip | Read at a glance; sequence is preserved because composition is non-commutative |
| Machine | Canonical JSON payload in SVG `<metadata>` or a PNG `iTXt` chunk, optionally HMAC-SHA256 signed | Byte-exact round-trip, tamper evident |

Cell intensity is the number of applications of that operator. An amber ring
marks any operator with an application above the `cut()` threshold. The
encoder only reads `project()` and `cut()` output; it never writes a ledger
and the Engine never calls it.

```python
import os
from base120 import Ledger, decode_glyph, encode_glyph

key = os.environ["BASE120_SIGNING_SECRET"].encode()   # >= 32 bytes
glyph = encode_glyph(Ledger().project(), max_drift=0.5, key=key)

open("ledger.png", "wb").write(glyph.to_png(scale=12))
open("ledger.svg", "w").write(glyph.to_svg())

back = decode_glyph(open("ledger.png", "rb").read(), key=key)
assert back.entries == glyph.entries   # machine layer is exact
assert back.verified is True           # signature checks out
assert back.to_svg() == glyph.to_svg() # visual layer regenerates
```

An unsigned glyph is still decodable. Its payload says `"signed": false`, so
absence of a signature reads as unknown rather than clean. The key is
optional, injected as bytes, and rejected below 32 bytes.

## Examples

### Example 1: Structured Decision-Making

**Problem**: "Should we migrate from REST to GraphQL?"

```python
from base120 import Engine

engine = Engine()

# Step 1 — P1 (First Principles Framing): What must every API client be able to do?
print(engine.prompt("P1", "Should we migrate from REST to GraphQL?"))

# Step 2 — IN5 (Negative Space Framing): Which clients are missing from our migration plan?
print(engine.prompt("IN5", "Should we migrate from REST to GraphQL?"))

# Step 3 — DE5 (Dimensional Reduction): Which two metrics best distinguish the options?
print(engine.prompt("DE5", "Should we migrate from REST to GraphQL?"))

# Step 4 — CO1 (Synergy Principle): What could REST and GraphQL do better together than either could alone?
print(engine.prompt("CO1", "Should we migrate from REST to GraphQL?"))

# Step 5 — SY13 (Incentive Architecture): What would reward teams for retiring unused endpoints?
print(engine.prompt("SY13", "Should we migrate from REST to GraphQL?"))
```

Each call prints a separate prompt for the same problem. The comments suggest
questions for your team to discuss. To build on an earlier answer, include it
in the next problem statement.

### Example 2: Pre-Mortem for a Launch

```python
from base120 import Engine, Ledger

engine = Engine()
ledger = Ledger("launch-premortem.jsonl")

# Record a failure mode identified during a pre-mortem
result = engine.record(
    "IN2",  # Premortem Analysis
    "Launch the new pricing tier next Monday.",  # problem
    "Top failure mode: existing customers downgrade to the new tier, cannibalizing revenue.",
    0.8,  # confidence
)

ledger.append(result.to_tuple())
print("Pre-mortem recorded. Review before launch.")
```

### Example 3: Multi-Agent Reasoning

```python
from base120 import Engine

engine = Engine()

# Prepare three sets of prompts for reviewers to answer independently
problem = "Design a rate limiter"
viewpoint_prompts = [engine.prompt(f"P{i}", problem) for i in [1, 5, 6, 10]]
inversion_prompts = [engine.prompt(f"IN{i}", problem) for i in [5, 6, 15]]
systems_prompts = [engine.prompt(f"SY{i}", problem) for i in [1, 12, 13]]
```

### Example 4: Reading the Registry Directly (Any Language)

The canonical registry is a YAML file — you can read it from any language without installing Base120:

```python
import yaml  # any YAML parser

with open("Base120_Canonical_Model_Registry.yaml") as f:
    registry = yaml.safe_load(f)

models = {m["id"]: m for m in registry["models"]}
print(models["P1"]["name"])  # → First Principles Framing
print(models["IN6"]["name"])  # → Inverse/Proof by Contradiction
print(models["SY13"]["name"])  # → Incentive Architecture
```

```javascript
// Node.js
import yaml from 'js-yaml';
import { readFileSync } from 'fs';

const registry = yaml.load(readFileSync('Base120_Canonical_Model_Registry.yaml', 'utf8'));
const models = Object.fromEntries(registry.models.map(m => [m.id, m]));
console.log(models.P1.name);   // → First Principles Framing
```

```rust
// Rust (using serde_yaml)
let registry: serde_yaml::Value = serde_yaml::from_str(&std::fs::read_to_string("Base120_Canonical_Model_Registry.yaml")?)?;
let models = registry["models"].as_sequence().unwrap();
```

---

## Why Base120?

### How the six families guide a decision

Each family suggests a different question to ask about the same problem.

| Domain | Code | Focus | Example Models |
|--------|------|-------|----------------|
| **Perspective** | P | Viewpoints, framing, empathy, context | P1 First Principles Framing, P11 Role Perspective-Taking, P20 Worldview Articulation |
| **Inversion** | IN | Counterfactuals, negation, proof by contradiction | IN1 Subtractive Thinking, IN11 Devil's Advocate Protocol, IN20 Antigoals & Anti-Patterns Catalog |
| **Composition** | CO | Building, combining, layering | CO1 Synergy Principle, CO11 Pattern Composition (Tiling), CO20 Holistic Integration |
| **Decomposition** | DE | Breaking down, isolating, factoring | DE1 Root Cause Analysis (5 Whys), DE11 Scope Delimitation, DE20 Partition-and-Conquer |
| **Recursion** | RE | Self-reference, iteration, meta-reasoning | RE1 Recursive Improvement (Kaizen), RE11 Calibration Loops, RE20 Recursive Governance (Guardrails that Learn) |
| **Systems** | SY | Dynamics, emergence, control | SY1 Leverage Points, SY11 Governance Patterns, SY20 Systems-of-Systems Coordination |

Base120 provides a Python library and CLI for the same operator registry.

### What you get

- **120 operators** — 20 per family
- **6-family taxonomy** — structured navigation, not a flat list
- **Zero dependencies** — installs in seconds, runs anywhere Python 3.11+ runs
- **Reproducible lookup** — the same registry and code yield the same operator
- **Agent access** — use the [separate MCP server](#mcp-server)
- **Human-native** — CLI and Python API equally usable
- **Ledger** — append a summary of each application you choose to record
- **Versioned registry** — other implementations can use the same codes and definitions

```
Step 1 — P1 (First Principles Framing):
  What must every API client be able to do?

Step 2 — IN5 (Negative Space Framing):
  Which clients are missing from our migration plan?

Step 3 — DE5 (Dimensional Reduction):
  Which two metrics best distinguish the options?

Step 4 — CO1 (Synergy Principle):
  What could REST and GraphQL do better together than either could alone?

Step 5 — SY13 (Incentive Architecture):
  What would reward teams for retiring unused endpoints?
```

### Implementing in another language

The registry is language-agnostic. To implement Base120 in Rust, Go, TypeScript, etc.:

1. Parse `Base120_Canonical_Model_Registry.yaml` with any YAML parser
2. Implement the 4 `Engine` methods: `get`, `list`, `families`, `prompt`
3. Implement the `Ledger` for append-only JSONL persistence
4. Validate against the test corpus in `tests/`

<details>
<summary>Compact operator index by family</summary>

### Domain P — Perspective (P1–P20)

P1 First Principles Framing | P2 Stakeholder Mapping | P3 Identity Stack | P4 Lens Shifting | P5 Empathy Mapping | P6 Point-of-View Anchoring | P7 Perspective Switching | P8 Narrative Framing | P9 Cultural Lens Shifting | P10 Context Windowing | P11 Role Perspective-Taking | P12 Temporal Framing | P13 Spatial Framing | P14 Reference Class Framing | P15 Assumption Surfacing | P16 Identity-Context Reciprocity | P17 Frame Control & Reframing | P18 Boundary Object Selection | P19 Sensemaking Canvases | P20 Worldview Articulation

### Domain IN — Inversion (IN1–IN20)

IN1 Subtractive Thinking | IN2 Premortem Analysis | IN3 Problem Reversal | IN4 Contra-Logic | IN5 Negative Space Framing | IN6 Inverse/Proof by Contradiction | IN7 Boundary Testing | IN8 Contrapositive Reasoning | IN9 Backward Induction | IN10 Red Teaming | IN11 Devil's Advocate Protocol | IN12 Failure First Design | IN13 Opportunity Cost Focus | IN14 Second-Order Effects (Inverted) | IN15 Constraint Reversal | IN16 Inverse Optimization | IN17 Counterfactual Negation | IN18 Kill-Criteria & Stop Rules | IN19 Harm Minimization (Via Negativa) | IN20 Antigoals & Anti-Patterns Catalog

### Domain CO — Composition (CO1–CO20)

CO1 Synergy Principle | CO2 Chunking | CO3 Functional Composition | CO4 Interdisciplinary Synthesis | CO5 Emergence | CO6 Gestalt Integration | CO7 Network Effects | CO8 Layered Abstraction | CO9 Interface Contracts | CO10 Pipeline Orchestration | CO11 Pattern Composition (Tiling) | CO12 Modular Interoperability | CO13 Cross-Domain Analogy | CO14 Platformization | CO15 Combinatorial Design | CO16 System Integration Testing | CO17 Orchestration vs Choreography | CO18 Knowledge Graphing | CO19 Multi-Modal Integration | CO20 Holistic Integration

### Domain DE — Decomposition (DE1–DE20)

DE1 Root Cause Analysis (5 Whys) | DE2 Factorization | DE3 Modularization | DE4 Layered Breakdown | DE5 Dimensional Reduction | DE6 Taxonomy/Classification | DE7 Pareto Decomposition (80/20) | DE8 Work Breakdown Structure | DE9 Signal Separation | DE10 Abstraction Laddering | DE11 Scope Delimitation | DE12 Constraint Isolation | DE13 Failure Mode Analysis (FMEA) | DE14 Variable Control & Isolation | DE15 Decision Tree Expansion | DE16 Hypothesis Disaggregation | DE17 Orthogonalization | DE18 Scenario Decomposition | DE19 Critical Path Unwinding | DE20 Partition-and-Conquer

### Domain RE — Recursion (RE1–RE20)

RE1 Recursive Improvement (Kaizen) | RE2 Feedback Loops | RE3 Meta-Learning (Learn-to-Learn) | RE4 Nested Narratives | RE5 Fractal Reasoning | RE6 Recursive Framing | RE7 Self-Referential Logic | RE8 Bootstrapping | RE9 Iterative Prototyping | RE10 Compounding Cycles | RE11 Calibration Loops | RE12 Bayesian Updating in Practice | RE13 Gradient Descent Heuristic | RE14 Spiral Learning | RE15 Convergence-Divergence Cycling | RE16 Retrospective -> Prospective Loop | RE17 Versioning & Diff | RE18 Anti-Catastrophic Forgetting | RE19 Auto-Refactor | RE20 Recursive Governance (Guardrails that Learn)

### Domain SY — Systems (SY1–SY20)

SY1 Leverage Points | SY2 System Boundaries | SY3 Stocks & Flows | SY4 Requisite Variety | SY5 Systems Archetypes | SY6 Feedback Structure Mapping | SY7 Path Dependence | SY8 Homeostasis/Dynamic Equilibrium | SY9 Phase Transitions & Tipping Points | SY10 Causal Loop Diagrams | SY11 Governance Patterns | SY12 Protocol/Interface Standards | SY13 Incentive Architecture | SY14 Risk & Resilience Engineering | SY15 Multi-Scale Alignment | SY16 Ecosystem Strategy | SY17 Policy Feedbacks | SY18 Measurement & Telemetry | SY19 Meta-Model Selection | SY20 Systems-of-Systems Coordination

</details>

```bash
git clone https://github.com/hummbl-io/oss.git && cd oss/packages/python/base120
pip install -e ".[test]"
python -m pytest tests/ -v
```

The canonical package name is `base120` (published on PyPI as `base120` v3.1.0).

## CLI

```bash
# List all operators
base120 list

# Inspect one operator
base120 get P6

# Generate an operator-specific prompt for a problem
base120 prompt P6 "How should we price the certification tier?"

# List canonical operator families
base120 families

# Verify README.md and llms.txt match the canonical registry
base120 verify-docs

# Encode the ledger as a glyph image (SVG default, PNG with --format png)
base120 glyph render --format png --sign -o ledger.png

# Decode a glyph and verify its signature (exit 2 if it does not verify)
base120 glyph decode ledger.png --verify
```

## Ledger

Append a [four-field summary](#ledger-tuple-format) to the default ledger.

```python
from base120 import Engine, Ledger

engine = Engine()
result = engine.record("DE1", "Why did checkout fail?", "Check the payment schema.", 0.9)

ledger = Ledger()
ledger.append(result.to_tuple())
high_drift = ledger.cut(0.5)
```

## Authority Statement

This repository is the **authoritative source** for the Base120 v1 registry,
reference artifacts, and Python SDK. Other language
implementations should conform to the frozen registry and corpus artifacts
defined here. The `3.1.0` Python SDK is published directly on PyPI (`pip install base120`).

### v1 Artifact Policy

- **Permitted:** Security fixes, CI hardening, documentation, corpus additions
- **Prohibited:** Schema changes, registry modifications, breaking changes

### Change Classes

| Changing... | Class | Review |
|-------------|-------|--------|
| Typos, formatting | Trivial | CODEOWNER only |
| Documentation | Editorial | CODEOWNER only |
| Test corpus | Corpus | CODEOWNER + tests |
| Schemas | Schema | 1+ reviewers |
| Formal models | FM | 2+ reviewers |

## HUMMBL Ecosystem

**HUMMBL** = **H**ighly **U**seful **M**ental **M**odel **B**ase **L**anguage.
Base120 — the 120 mental models you are reading about right now — is the
"Base Language" that gives HUMMBL its name. The broader ecosystem wraps
those models in governance, coordination, and operational infrastructure:

Base120 is part of the [HUMMBL](https://hummbl.io) architecture:

- [hummbl-governance](https://pypi.org/project/hummbl-governance/) — Governance runtime (kill switch, circuit breaker, cost governor, [61 implemented primitives](https://github.com/hummbl-io/oss/blob/main/packages/python/hummbl-governance/PRIMITIVES.md) as of 2026-12-07)
- [hummbl-bus](https://github.com/hummbl-io/oss/tree/main/packages/python/hummbl-bus) — Coordination bus for multi-agent turn execution
- [hummbl-cognition](https://github.com/hummbl-io/oss/tree/main/packages/python/hummbl-cognition) — Cognitive Ledger Protocol (CLP) and Open Brain server

---

## License

MIT OR Apache-2.0, at your option. See [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE) and [NOTICE](NOTICE).

The published Base120 corpus files in this package (`base120/data/operators.json`
and the in-tree YAML registry) are part of that open-licensed work. They are not a
trade secret. Trademarks listed in NOTICE are not licensed. See
[docs/product/base120-corpus-distribution-decision.md](https://github.com/hummbl-io/oss/blob/main/docs/product/base120-corpus-distribution-decision.md)
(issue #141).

---

## Star History

If Base120 helps you make better decisions, give it a star — it helps others discover it.

[![Star History Chart](https://api.star-history.com/svg?repos=hummbl-io/base120&type=Date)](https://star-history.com/#hummbl-io/base120&Date) (internal repo — fleet members only)

---

Built by [HUMMBL](https://hummbl.io). Base120 powers the cognitive layer behind multi-agent coordination at scale.


---

## Author

**Reuben Bowlby** — Founder, [HUMMBL](https://github.com/hummbl-io)

- GitHub: [@hummbl-io](https://github.com/hummbl-io)
- X/Twitter: [@rpbx429](https://x.com/rpbx429)
- LinkedIn: [reuben-bowlby](https://www.linkedin.com/in/reuben-bowlby/)
- Website: [hummbl.io](https://www.hummbl.io)
