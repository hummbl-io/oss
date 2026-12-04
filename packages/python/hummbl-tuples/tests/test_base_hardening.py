"""Regression tests for TypedTuple.from_dict() envelope precedence and verify_chain()."""

from __future__ import annotations

import pytest

from hummbl_tuples.idp import ContractTuple


def test_from_dict_tuple_data_cannot_overwrite_envelope_fields() -> None:
    payload = {
        "tuple_type": "CONTRACT",
        "id": "real-id",
        "time": "2026-12-04T00:00:00Z",
        "agent": "alice",
        "signature": "real-sig",
        "previous_hash": "prev-hash-1",
        "tuple_data": {
            "objective": "ship",
            "agent": "spoofed-attacker",
            "signature": "forged-sig",
            "previous_hash": "forged-prev",
            "tuple_type": "FORGED",
        },
    }
    tup = ContractTuple.from_dict(payload)
    assert tup.agent == "alice"
    assert tup.signature == "real-sig"
    assert tup.previous_hash == "prev-hash-1"
    assert tup.tuple_type == "CONTRACT"
    assert tup.objective == "ship"


def test_from_dict_rejects_non_dict_tuple_data() -> None:
    for bad in ("not-a-dict", ["a"], 123, None):
        with pytest.raises(ValueError, match="tuple_data"):
            ContractTuple.from_dict({"tuple_type": "CONTRACT", "tuple_data": bad})


def test_verify_chain_handles_non_ascii_and_none_safely() -> None:
    t1 = ContractTuple(objective="a", agent="alice")
    assert t1.verify_chain(None) is True
    assert t1.verify_chain("abc") is False

    t2 = t1.with_chain(t1.hash)
    assert t2.verify_chain(t1.hash) is True
    assert t2.verify_chain("é" * 64) is False
    assert t2.verify_chain(None) is False
