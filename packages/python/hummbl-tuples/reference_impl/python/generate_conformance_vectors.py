"""Generate RFC 8785 (JCS) canonical JSON and SHA-256 conformance vectors.

Writes >=20 vectors to ``reference_impl/conformance_vectors.jsonl``, each line:
  {"name": "...", "tuple": {...}, "canonical_json": "...", "hash": "...", "content_hash": "..."}

Python, TypeScript, Go, and Rust conformance suites all load this file and
assert byte-identical ``canonical_json``, transitive ``hash``, and
chain-independent ``content_hash``.

Run: python reference_impl/python/generate_conformance_vectors.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from canonical_serialization import (
    canonical_content_hash,
    canonical_hash,
    canonical_json,
)


def _build_vectors() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = [
        {
            "name": "01_layer1_minimal",
            "tuple": {
                "tuple_type": "CONTRACT",
                "id": "00000000-0000-0000-0000-000000000001",
                "time": "2026-01-01T00:00:00Z",
                "tuple_data": {
                    "contract_id": "ctr-001",
                    "scope": "test-scope",
                    "constraints": {"max_cost": 100, "max_duration": 3600},
                },
            },
        },
        {
            "name": "02_layer2_idp_zero_drift",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-zero-drift",
                "time": "2026-01-01T00:00:01Z",
                "state": "ok",
                "drift": 0.0,
                "tier": 1,
                "agent": "agent-alpha",
                "tool": "probe",
                "intent_id": "i-1",
                "task_id": "t-1",
                "tuple_data": {"event": "check_passed"},
            },
        },
        {
            "name": "03_integer_valued_floats",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-int-floats",
                "time": "2026-01-01T00:00:02Z",
                "tuple_data": {
                    "zero": 0.0,
                    "one": 1.0,
                    "neg_one": -1.0,
                    "forty_two": 42.0,
                },
            },
        },
        {
            "name": "04_fractional_floats",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-frac-floats",
                "time": "2026-01-01T00:00:03Z",
                "tuple_data": {
                    "drift": 0.75,
                    "confidence": 0.5,
                    "neg_half": -0.5,
                    "tenth": 0.1,
                },
            },
        },
        {
            "name": "05_small_floats_no_4dp_collision",
            "tuple": {
                "tuple_type": "TRACE_EVIDENCE",
                "id": "te-small-floats",
                "time": "2026-01-01T00:00:04Z",
                "tuple_data": {
                    "token_cost_a": 0.00001,
                    "token_cost_b": 0.00004,
                    "boundary_fixed": 1e-6,
                    "boundary_exp": 1e-7,
                },
            },
        },
        {
            "name": "06_large_floats_jcs_boundary",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-large-floats",
                "time": "2026-01-01T00:00:05Z",
                "tuple_data": {
                    "e20_fixed": 1e20,
                    "e21_exp": 1e21,
                    "e30_exp": 1e30,
                    "precise_third": 333333333.3333333,
                },
            },
        },
        {
            "name": "07_non_ascii_utf8_raw",
            "tuple": {
                "tuple_type": "SYSTEM",
                "id": "sys-utf8",
                "time": "2026-01-01T00:00:06Z",
                "tuple_data": {
                    "event": "startup",
                    "notes": "café — naïve résumé 日本語 العربية 🚀",
                    "agent": "test-agent",
                },
            },
        },
        {
            "name": "08_control_char_escaping",
            "tuple": {
                "tuple_type": "SYSTEM",
                "id": "sys-escapes",
                "time": "2026-01-01T00:00:07Z",
                "tuple_data": {
                    "event": "escape_check",
                    "notes": "line1\nline2\t\"quoted\"\\slash\b\f\r\u0001",
                },
            },
        },
        {
            "name": "09_utf16_key_order_rfc8785",
            "tuple": {
                "tuple_type": "SYSTEM",
                "id": "sys-key-order",
                "time": "2026-01-01T00:00:08Z",
                "tuple_data": {
                    "\uE000": "bmp-private-use",
                    "\U0001F600": "astral-emoji",
                    "a": 1,
                    "Z": 2,
                },
            },
        },
        {
            "name": "10_nested_objects_and_arrays",
            "tuple": {
                "tuple_type": "MODEL_SELECTED",
                "id": "ms-nested",
                "time": "2026-01-01T00:00:09Z",
                "tuple_data": {
                    "selection_rationale": "best fit",
                    "alternatives_considered": ["model-z", "model-a", "model-m"],
                    "metadata": {"tier": 1, "tags": ["fast", "cheap"]},
                },
            },
        },
        {
            "name": "11_empty_arrays_and_objects",
            "tuple": {
                "tuple_type": "CONTRACT",
                "id": "ctr-empty-containers",
                "time": "2026-01-01T00:00:10Z",
                "tuple_data": {
                    "allowed_tools": [],
                    "metadata": {},
                    "outputs": ["briefing"],
                },
            },
        },
        {
            "name": "12_null_omission_recursive",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-nulls",
                "time": "2026-01-01T00:00:11Z",
                "signature": None,
                "previous_hash": None,
                "tuple_data": {
                    "agent": "test-agent",
                    "notes": None,
                    "nested": {"keep": 1, "drop": None},
                    "required_field": "present",
                },
            },
        },
        {
            "name": "13_booleans_and_integers",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-bool-int",
                "time": "2026-01-01T00:00:12Z",
                "tuple_data": {
                    "agents_ready": True,
                    "budget_exceeded": False,
                    "warnings_count": 0,
                    "duration_s": 120,
                },
            },
        },
        {
            "name": "14_basen_reasoning_path",
            "tuple": {
                "tuple_type": "REASONING_PATH",
                "id": "rp-001",
                "time": "2026-01-01T00:00:13Z",
                "problem_id": "epistemology",
                "run_id": "run-001",
                "control_mode": "HITL_INFLUENCED",
                "tuple_data": {
                    "path_id": "path-1",
                    "constructed_by": "pi",
                    "path_steps": [
                        {"step_index": 1, "transformation_id": "P", "mental_model_id": "P1"},
                        {"step_index": 2, "transformation_id": "IN", "mental_model_id": "IN1"},
                    ],
                    "path_depth": 2,
                },
            },
        },
        {
            "name": "15_nodezero_experiment_tuple",
            "tuple": {
                "tuple_type": "EXPERIMENT_RUN_ASSIGNED",
                "id": "nz-001",
                "time": "2026-01-01T00:00:14Z",
                "problem_id": "prob-7",
                "run_id": "run-42",
                "tuple_data": {
                    "assigned_to": "anvil",
                    "priority": 1,
                },
            },
        },
        {
            "name": "16_signature_excluded_from_hash",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-signed",
                "time": "2026-01-01T00:00:15Z",
                "signature": "sig-ed25519-placeholder",
                "tuple_data": {"event": "signed_event"},
            },
        },
        {
            "name": "17_previous_hash_included_in_hash_excluded_from_content_hash",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-chained-single",
                "time": "2026-01-01T00:00:16Z",
                "previous_hash": "a" * 64,
                "signature": "sig-ignored",
                "tuple_data": {"event": "chained_event"},
            },
        },
        {
            "name": "18_args_hash_preserved_in_hash_excluded_from_content_hash",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-args-hash",
                "time": "2026-01-01T00:00:17Z",
                "args_hash": "b" * 64,
                "tuple_data": {"event": "tool_invoked"},
            },
        },
        {
            "name": "19_html_chars_not_escaped",
            "tuple": {
                "tuple_type": "SYSTEM",
                "id": "sys-html",
                "time": "2026-01-01T00:00:18Z",
                "tuple_data": {"expr": "a < b && c > d & e"},
            },
        },
    ]

    # Regression vectors for cross-language edge cases found in review:
    # binary64 integer formatting, shortest-float tie-breaking, and
    # previous_hashes exclusion from content_hash.
    cases.extend([
        {
            "name": "23_binary64_integer_and_float_tiebreak",
            "tuple": {
                "tuple_type": "EVIDENCE",
                "id": "ev-binary64-edge",
                "time": "2026-01-01T00:00:19Z",
                "tuple_data": {
                    "event": "binary64",
                    "big": 1000000000000000128,
                    "tie": 1000000000000000.25,
                },
            },
        },
        {
            "name": "24_previous_hashes_content_exclusion",
            "tuple": {
                "tuple_type": "REASONING_STEP",
                "id": "rs-edge",
                "time": "2026-01-01T00:00:20Z",
                "previous_hashes": ["a" * 64, "b" * 64],
                "tuple_data": {
                    "trace_id": "tr",
                    "step_id": "s1",
                    "step_type": "hypothesis",
                    "content": "edge",
                    "parent_ids": ["p1", "p2"],
                    "children_ids": [],
                    "branch_kind": "RETICULATION",
                    "base120_models": ["P1"],
                    "confidence": 0.5,
                    "evidence_status": "PENDING",
                },
            },
        },
    ])

    # Add a live 3-node transitive chain (vectors 20, 21, 22)
    chain_1 = {
        "tuple_type": "CONTRACT",
        "id": "chain-001",
        "time": "2026-07-01T00:00:00Z",
        "state": "ok",
        "drift": 0.0,
        "tier": 1,
        "agent": "agent-alpha",
        "tool": "task-delegator",
        "intent_id": "intent-chain-001",
        "task_id": "task-chain-001",
        "tuple_data": {
            "contract_id": "chain-demo",
            "delegatee": "agent-beta",
            "objective": "Chain demo step 1",
            "allowed_tools": ["demo:step1"],
            "outputs": ["result-1"],
            "risk_tier": "low",
        },
    }
    h1 = canonical_hash(chain_1)

    chain_2 = {
        "tuple_type": "EVIDENCE",
        "id": "chain-002",
        "time": "2026-07-01T00:01:00Z",
        "state": "ok",
        "drift": 0.0,
        "tier": 1,
        "agent": "agent-beta",
        "tool": "demo:step1",
        "intent_id": "intent-chain-001",
        "task_id": "task-chain-001",
        "previous_hash": h1,
        "tuple_data": {
            "event": "step1_completed",
            "evidence_id": "ev-chain-002",
            "duration_s": 30,
            "warnings_count": 0,
            "agents_ready": True,
            "budget_exceeded": False,
        },
    }
    h2 = canonical_hash(chain_2)

    chain_3 = {
        "tuple_type": "ATTEST",
        "id": "chain-003",
        "time": "2026-07-01T00:02:00Z",
        "state": "ok",
        "drift": 0.0,
        "tier": 1,
        "agent": "agent-verifier",
        "tool": "verifier",
        "intent_id": "intent-chain-001",
        "task_id": "task-chain-001",
        "previous_hash": h2,
        "tuple_data": {
            "event": "step1_completed",
            "evidence_hash": h2,
            "verifier_id": "agent-verifier",
            "passed": True,
            "findings": ["chain_intact", "hashes_match"],
        },
    }

    cases.extend(
        [
            {"name": "20_transitive_chain_step1_genesis", "tuple": chain_1},
            {"name": "21_transitive_chain_step2_evidence", "tuple": chain_2},
            {"name": "22_transitive_chain_step3_attest", "tuple": chain_3},
        ]
    )
    return cases


def main() -> None:
    cases = _build_vectors()
    output_path = Path(__file__).parent.parent / "conformance_vectors.jsonl"
    with output_path.open("w", encoding="utf-8") as f:
        for tc in cases:
            t = tc["tuple"]
            cj = canonical_json(t)
            th = canonical_hash(t)
            ch = canonical_content_hash(t)
            record = {
                "name": tc["name"],
                "tuple": t,
                "canonical_json": cj,
                "hash": th,
                "content_hash": ch,
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Wrote {len(cases)} RFC 8785 conformance vectors to {output_path}")


if __name__ == "__main__":
    main()
