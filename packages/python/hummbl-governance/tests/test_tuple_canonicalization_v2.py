"""New governance Tuples hash RFC 8785 JSON ("v2"); older records keep verifying."""

import json
import math
from pathlib import Path

import pytest

from hummbl_governance.primitives import tuple_schema_registry as registry
from hummbl_governance.primitives.basen_tuple import (
    BaseNTuple,
    append_tuple,
    create_chain_tuple,
    create_evidence_tuple,
    create_governed_tuple,
    create_read_evidence_tuple,
    create_revocation_tuple,
    sign_tuple,
    verify_tuple,
    verify_tuple_signature,
)

KEY = b"test-secret"
OLD = json.loads(
    (Path(__file__).parent / "fixtures" / "tuples_signed_by_1_6_0.json").read_text(encoding="utf-8")
)
OLD_RECORDS = [pytest.param(r, id=r["name"]) for r in OLD["records"]]

NEW_TUPLES = {
    "evidence": lambda: create_evidence_tuple("a", "t", {"x": 1}),
    "read": lambda: create_read_evidence_tuple("a", "pii", "/data"),
    "governed": lambda: create_governed_tuple("a", "t", {}, "c", "d"),
    "chain": lambda: create_chain_tuple("a", "t", {}, "c", "d", "b" * 64),
    "revocation": lambda: create_revocation_tuple("a", "d", "leak", "operator"),
}


def _reload(t: BaseNTuple) -> BaseNTuple:
    return BaseNTuple(**json.loads(t.to_json()))


@pytest.mark.parametrize("record", OLD_RECORDS)
def test_records_signed_by_1_6_0_still_verify(record):
    t = BaseNTuple(**json.loads(record["line"]))
    assert t.canonicalization is None
    assert t.content_hash() == record["content_hash"]
    assert t.to_json() == record["line"]
    assert verify_tuple_signature(t, OLD["secret"].encode())


@pytest.mark.parametrize("name", NEW_TUPLES)
def test_new_tuples_are_marked_and_verify_after_reload(name):
    t = sign_tuple(NEW_TUPLES[name](), KEY)
    assert t.canonicalization == "v2"
    assert verify_tuple_signature(_reload(t), KEY)
    assert verify_tuple(_reload(t), secret=KEY) == (True, None)


def test_hash_matches_the_answer_worked_out_in_javascript():
    # Both values come from Node's JSON.stringify and crypto, not from this package.
    made = create_evidence_tuple(
        "Zo\u00eb",
        "file.write",
        {"path": "caf\u00e9.txt", "ratio": 0.00001, "count": 2},
        evidence={"ops_executed": ["write"], "\ufb33": 1, "\U0001f600": 2},
    )
    t = BaseNTuple(**{**made.to_dict(), "id": "abc123def456", "time": "2026-12-24T12:00:00Z"})
    assert t.args_hash == "32edebeb99bfa6cebed6813af6f934c10597d217cc023478181f5809247da624"
    assert t.content_hash() == "10983115a036537e3c713020e6fecdcc9a137fa9e5592d9471ba95bbd88494c5"


@pytest.mark.parametrize("mark", [None, "v1", "v3", ""])
def test_removing_or_changing_the_mark_breaks_the_signature(mark):
    d = sign_tuple(create_evidence_tuple("a", "t", {"x": 1}), KEY).to_dict()
    d["canonicalization"] = mark
    changed = BaseNTuple(**d)
    assert not verify_tuple_signature(changed, KEY)
    assert verify_tuple(changed, secret=KEY) == (False, "TUPLE_E_SIGNATURE_INVALID")


def test_adding_the_mark_to_an_old_record_breaks_the_signature():
    d = json.loads(OLD["records"][0]["line"])
    assert not verify_tuple_signature(BaseNTuple(**{**d, "canonicalization": "v2"}), KEY)


def test_unknown_mark_is_refused_when_hashing():
    with pytest.raises(ValueError, match="Unknown canonicalization"):
        BaseNTuple(canonicalization="v3").content_hash()


def test_whole_numbers_written_either_way_hash_the_same():
    a = BaseNTuple(id="i", time="t", drift=1.0, canonicalization="v2")
    b = BaseNTuple(id="i", time="t", drift=1, canonicalization="v2")
    assert a.content_hash() == b.content_hash()


@pytest.mark.parametrize("bad", [{"x": math.nan}, {"x": 2**60 + 1}, {"x": b"raw"}, {1: "x"}])
def test_arguments_with_no_exact_json_form_are_refused(bad):
    with pytest.raises((TypeError, ValueError)):
        create_evidence_tuple("a", "t", bad)


def test_a_tuple_that_cannot_be_written_leaves_the_log_alone(tmp_path):
    log = tmp_path / "tuples.jsonl"
    append_tuple(create_evidence_tuple("a", "t", {}), str(log))
    before = log.read_bytes()
    with pytest.raises(ValueError):
        append_tuple(create_evidence_tuple("a", "t", {}, drift=math.nan), str(log))
    assert log.read_bytes() == before


def test_migration_leaves_old_records_unmarked():
    d = json.loads(OLD["records"][0]["line"])
    moved = registry.migrate_tuple({**d, "schema_version": "1.4.0"})
    assert moved["schema_version"] == "1.5.0"
    assert "canonicalization" not in moved


def test_every_schema_version_has_a_fixture_that_loads():
    for version in registry.SCHEMA_VERSIONS:
        fixture = registry.get_golden_fixture(version)
        assert fixture.pop("schema_version") == version
        BaseNTuple(**fixture).content_hash()
