# hummbl

**H**ighly **U**seful **M**ental **M**odel **B**ase **L**anguage.

**Structured reasoning framework for AI agents.**

hummbl turns plans, hypotheses, observations, evaluations, decisions, and reflections into durable, inspectable artifacts. It provides reasoning primitives, protocols (scientific method, structured tool use), capture from existing artifacts or live runtime hooks, planning, local analysis, scoring, and visualization.

Python 3.10+, zero runtime dependencies (stdlib-only).

## Install

```bash
pip install hummbl
```

For development:

```bash
git clone https://github.com/hummbl-io/oss.git
cd oss/packages/python/hummbl
pip install -e ".[test]"
```

No runtime dependencies are required. The `test` extra installs `pytest>=9,<10`.

## Quick start

Record why a decision was made, step by step, then check that no step is missing:

```python
from hummbl import ReasoningProtocol, StepType
from hummbl.protocols import StepSpec
from hummbl.reasoning import make_step

review = ReasoningProtocol(
    name="change_review",
    description="Check a change before shipping it",
    step_specs=[
        StepSpec(type=StepType.HYPOTHESIS, name="expectation"),
        StepSpec(type=StepType.OBSERVATION, name="result"),
        StepSpec(type=StepType.DECISION, name="decision"),
    ],
)

trace = review.create_trace()
guess = make_step(StepType.HYPOTHESIS, "Caching will halve the response time")
trace.add_step(guess)
result = make_step(StepType.OBSERVATION, "Response time fell from 80 ms to 35 ms", parent_id=guess.id)
trace.add_step(result)
print(review.validate_trace(trace))  # → ['Missing required steps: decision']

trace.add_step(make_step(StepType.DECISION, "Ship it", parent_id=result.id))
print(review.validate_trace(trace))  # → []
```

## Usage

hummbl provides core modules for reasoning capture and analysis:

- `reasoning.py` — reasoning primitives
- `protocols.py` — scientific method and structured tool use protocols
- `planner.py` — planning primitives
- `capture.py` — capture from existing artifacts or live runtime hooks
- `analyzer.py` — local analysis of reasoning traces
- `scoring.py` — scoring reasoning artifacts
- `visualize.py` — visualization of reasoning traces
- `cli.py` — command-line interface
- `hummbl_tuples/` — typed tuple primitives for contracts, delegation, evidence, and attestation

Reasoning traces are stored in `traces/`. Documentation (PRD, evals, roadmap, repo map) lives in `docs/`.

## Testing

```bash
pytest
```

The test suite covers protocols, reasoning, scoring, and tool-use capture (`tests/test_protocols.py`, `test_reasoning.py`, `test_scoring.py`, `test_tool_use_capture.py`).

## License

MIT OR Apache-2.0, at your option. See [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
