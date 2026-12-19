"""Regression tests for hummbl-eval SARIF, Record, and cycle-check hardening."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hummbl_eval.records import Record, RecordError, Relation, new_urn_uuid7
from hummbl_eval.validation import _has_cycle
from scripts.check_codeql_sarif import summarize_sarif


def test_summarize_sarif_rejects_malformed_shapes_and_coerces_non_string_rule_id(
    tmp_path: Path,
) -> None:
    for payload in ("[]", '{"runs": null}', '{"runs": ["bad"]}', '{"runs": [{"results": null}]}'):
        sub = tmp_path / f"case_{abs(hash(payload))}"
        sub.mkdir()
        (sub / "a.sarif").write_text(payload, encoding="utf-8")
        with pytest.raises(TypeError):
            summarize_sarif(sub)

    good = tmp_path / "non_string_rule"
    good.mkdir()
    (good / "a.sarif").write_text(
        json.dumps({"runs": [{"results": [{"ruleId": 123}, {"ruleId": "py/test"}]}]}),
        encoding="utf-8",
    )
    count, rules = summarize_sarif(good)
    assert count == 1
    assert rules == {"py/test": 1, "unknown-rule": 1}


def test_records_reject_bool_float_timestamp_non_str_urn_and_empty_explicit_fields() -> None:
    for bad_ts in (True, False, 1.5, "100"):
        with pytest.raises(RecordError, match="integer"):
            new_urn_uuid7(timestamp_ms=bad_ts)  # type: ignore[arg-type]

    with pytest.raises(RecordError, match="record_id"):
        Record.create("hummbl:Claim", "s", "1.0", {}, "a", "src", 0, record_id="")
    with pytest.raises(RecordError, match="record_id"):
        Record.create("hummbl:Claim", "s", "1.0", {}, "a", "src", 0, record_id=123)  # type: ignore[arg-type]
    with pytest.raises(RecordError, match="created_at"):
        Record.create("hummbl:Claim", "s", "1.0", {}, "a", "src", 0, created_at="")

    u1 = new_urn_uuid7()
    u2 = new_urn_uuid7()
    with pytest.raises(RecordError, match="relation_id"):
        Relation.create("hummbl:supports", u1, u2, "a", 0, relation_id="")
    with pytest.raises(RecordError, match="asserted_at"):
        Relation.create("hummbl:supports", u1, u2, "a", 0, asserted_at="")


def test_has_cycle_handles_deep_acyclic_and_cyclic_chains_without_recursion_error() -> None:
    deep_edges = [(f"n{i}", f"n{i + 1}") for i in range(2500)]
    assert _has_cycle(deep_edges) is False
    assert _has_cycle([*deep_edges, ("n2500", "n0")]) is True
