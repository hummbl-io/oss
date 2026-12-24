"""A chain written by the real 0.2.2 release must still be checkable."""

import copy
import json
from pathlib import Path

import pytest

from hummbl_tuples import (
    AttestTuple,
    ContractTuple,
    EvidenceTuple,
    canonical_hash_v1,
    verify_sequence,
    verify_sequence_v1,
)

SAVED = json.loads(
    (Path(__file__).parent / "fixtures" / "chain_written_by_0_2_2.json").read_text(encoding="utf-8")
)["records"]
CLASSES = {"CONTRACT": ContractTuple, "EVIDENCE": EvidenceTuple, "ATTEST": AttestTuple}


@pytest.fixture
def records():
    return [json.loads(r["line"]) for r in SAVED]


def test_old_hashes_are_reproduced(records):
    assert [canonical_hash_v1(r) for r in records] == [r["hash"] for r in SAVED]


def test_old_chain_verifies_only_with_the_old_rule(records):
    assert verify_sequence_v1(records)
    rebuilt = [CLASSES[r["tuple_type"]].from_dict(r) for r in records]
    assert not verify_sequence(rebuilt)


@pytest.mark.parametrize("index", [0, 1, 2])
@pytest.mark.parametrize("field", ["agent", "time", "drift", "tuple_data"])
def test_a_changed_record_is_caught(records, index, field):
    records[index][field] = {"x": 1} if field == "tuple_data" else "changed"
    assert not verify_sequence_v1(records)


def test_the_last_record_needs_its_hash_from_elsewhere(records):
    known = SAVED[-1]["hash"]
    assert verify_sequence_v1(records, last_hash=known)
    assert not verify_sequence_v1(records[:-1], last_hash=known)
    assert not verify_sequence_v1([], last_hash=known)
    records[-1]["agent"] = "changed"
    assert verify_sequence_v1(records)  # nothing in the chain points at the last record
    assert not verify_sequence_v1(records, last_hash=known)


def test_removed_or_reordered_records_are_caught(records):
    assert not verify_sequence_v1([records[0], *records[2:]])
    assert not verify_sequence_v1([records[1], records[0], *records[2:]])


def test_first_record_must_start_the_chain(records):
    assert not verify_sequence_v1(records[1:])
    assert verify_sequence_v1(records[1:], require_genesis=False)
    assert verify_sequence_v1([])


def test_checking_does_not_change_the_records(records):
    before = copy.deepcopy(records)
    verify_sequence_v1(records)
    assert records == before


def test_new_chain_is_not_accepted_by_the_old_rule():
    first = ContractTuple(id="a", time="t")
    second = EvidenceTuple(id="b", time="t", previous_hash=first.hash)
    assert verify_sequence([first, second])
    assert not verify_sequence_v1([first.to_dict(), second.to_dict()])
