#!/usr/bin/env python3
"""Tests for RFC 8785 (JCS) canonicalization and transitive hash chaining."""

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from hummbl_tuples import (
    AttestTuple as RealAttestTuple,
)
from hummbl_tuples import (
    ContractTuple as RealContractTuple,
)
from hummbl_tuples import (
    EvidenceTuple as RealEvidenceTuple,
)
from hummbl_tuples import (
    TraceEvidenceTuple,
    canonical_content_hash,
    canonical_hash,
    canonical_json,
    format_jcs_number,
    verify_sequence,
)
from hummbl_tuples.base import IDPTuple, _sha256_hex


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractTuple(IDPTuple):
    tuple_type: str = "CONTRACT"


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceTuple(IDPTuple):
    tuple_type: str = "EVIDENCE"


@dataclass(frozen=True, slots=True, kw_only=True)
class AttestTuple(IDPTuple):
    tuple_type: str = "ATTEST"


def test_idptuple_has_previous_hash():
    """IDPTuple should have a previous_hash field."""
    t = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    assert hasattr(t, "previous_hash")
    assert t.previous_hash is None


def test_content_hash_excludes_previous_hash_while_transitive_hash_includes_it():
    """content_hash is chain-independent; hash commits transitively to previous_hash."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    t2 = t1.with_chain("a" * 64)

    # Unchained tuple: hash == content_hash
    assert t1.hash == t1.content_hash
    # Chained tuple: content_hash stays identical, transitive hash MUST change
    assert t1.content_hash == t2.content_hash
    assert t1.hash != t2.hash


def test_signature_excluded_from_both_hash_and_content_hash():
    """Signature is excluded from both .hash and .content_hash."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1", previous_hash="a" * 64)
    t2 = ContractTuple(
        id=t1.id,
        time=t1.time,
        agent="alpha",
        intent_id="i1",
        task_id="t1",
        previous_hash="a" * 64,
        signature="ed25519:deadbeef",
    )
    assert t1.hash == t2.hash
    assert t1.content_hash == t2.content_hash


def test_with_chain_sets_previous_hash():
    """with_chain should return a new tuple with previous_hash set."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    assert t1.previous_hash is None
    t2 = t1.with_chain("abc123")
    assert t2.previous_hash == "abc123"
    assert t1.previous_hash is None


def test_with_chain_none_clears_link():
    """with_chain(None) should clear the chain link."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1", previous_hash="abc")
    t2 = t1.with_chain(None)
    assert t2.previous_hash is None
    assert t2.hash == t2.content_hash


def test_verify_chain_match():
    """verify_chain should return True when hashes match."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    t2 = t1.with_chain(t1.hash)
    assert t2.verify_chain(t1.hash) is True


def test_verify_chain_mismatch():
    """verify_chain should return False when hashes don't match."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    t2 = t1.with_chain("wrong_hash")
    assert t2.verify_chain(t1.hash) is False


def test_verify_chain_both_none():
    """verify_chain should return True when both are None (unchained)."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    assert t1.verify_chain(None) is True


def test_chain_construction_and_verify_sequence():
    """A 3-tuple chain should verify end-to-end via verify_sequence."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    t2 = EvidenceTuple(agent="beta", intent_id="i1", task_id="t1").with_chain(t1.hash)
    t3 = AttestTuple(agent="verifier", intent_id="i1", task_id="t1").with_chain(t2.hash)

    assert t2.verify_chain(t1.hash) is True
    assert t3.verify_chain(t2.hash) is True
    assert verify_sequence([t1, t2, t3]) is True
    assert verify_sequence([]) is True
    # Sub-chain without genesis fails by default, passes with require_genesis=False
    assert verify_sequence([t2, t3]) is False
    assert verify_sequence([t2, t3], require_genesis=False) is True


def test_chain_tamper_detection_2_node():
    """Tampering with a predecessor breaks direct chain verification."""
    t1 = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    t2 = EvidenceTuple(agent="beta", intent_id="i1", task_id="t1").with_chain(t1.hash)
    t1_tampered = ContractTuple(id=t1.id, time=t1.time, agent="eve", intent_id="i1", task_id="t1")
    assert t2.verify_chain(t1_tampered.hash) is False


def test_chain_tamper_detection_3_node_prefix_splice():
    """Replacing A -> A_evil and relinking B MUST invalidate C and tip hash."""
    a = ContractTuple(agent="alpha", intent_id="i1", task_id="t1")
    b = EvidenceTuple(agent="beta", intent_id="i1", task_id="t1").with_chain(a.hash)
    c = AttestTuple(agent="verifier", intent_id="i1", task_id="t1").with_chain(b.hash)

    a_evil = ContractTuple(id=a.id, time=a.time, agent="eve", intent_id="i1", task_id="t1")
    b_spliced = b.with_chain(a_evil.hash)

    # Same B content, DIFFERENT transitive hash
    assert b.content_hash == b_spliced.content_hash
    assert b.hash != b_spliced.hash
    # Anchored tip C detects the upstream splice immediately
    assert c.verify_chain(b_spliced.hash) is False
    assert verify_sequence([a_evil, b_spliced, c]) is False


def test_jcs_number_formatting_and_non_finite_rejection():
    """RFC 8785 number formatting matches ES6 and rejects NaN/Infinity."""
    assert format_jcs_number(0.0) == "0"
    assert format_jcs_number(-0.0) == "0"
    assert format_jcs_number(1.0) == "1"
    assert format_jcs_number(0.75) == "0.75"
    assert format_jcs_number(0.00001) == "0.00001"
    assert format_jcs_number(0.00004) == "0.00004"
    assert format_jcs_number(1e-6) == "0.000001"
    assert format_jcs_number(1e-7) == "1e-7"
    assert format_jcs_number(1e20) == "100000000000000000000"
    assert format_jcs_number(1e21) == "1e+21"

    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="RFC 8785"):
            format_jcs_number(bad)


def test_base_and_canonical_module_hash_parity():
    """TypedTuple.hash matches reference_impl canonical_hash on float & nested-None tuples."""
    ev = RealEvidenceTuple(id="e1", time="2026-01-01T00:00:00Z", event="test", drift=0.0)
    assert ev.hash == canonical_hash(ev.to_dict())
    assert ev.content_hash == canonical_content_hash(ev.to_dict())
    # Integer-valued float 0.0 serializes identically to int 0
    assert '"drift":0,' in ev.to_json() or '"drift":0}' in ev.to_json()

    te = TraceEvidenceTuple(
        id="t1",
        time="2026-01-01T00:00:00Z",
        problem_id="p1",
        run_id="r1",
        control_mode="HITL_INFLUENCED",
        path_id="path-1",
        claim="check",
        evidence_status="PENDING",
        metric_bundle={"token_cost": 0.00001, "drop_me": None},
    )
    assert '"drop_me"' not in te.to_json()
    assert '"token_cost":0.00001' in te.to_json()
    assert te.hash == canonical_hash(te.to_dict())


def test_integer_binary64_parity_and_rejection():
    """Integers use ECMAScript binary64 formatting; unsafe ints are rejected."""
    assert canonical_json({"n": 10**21}) == '{"n":1e+21}'
    assert canonical_json({"n": 1000000000000000128}) == '{"n":1000000000000000100}'
    assert canonical_json({"n": 42}) == '{"n":42}'
    with pytest.raises(ValueError, match="binary64"):
        canonical_json({"n": 2**53 + 1})


def test_lone_surrogates_rejected_before_hashing():
    """Unpaired surrogates fail closed instead of at UTF-8 encode time."""
    with pytest.raises(ValueError, match="surrogate"):
        canonical_json({"s": "\ud800"})
    assert canonical_json({"s": "\U0001F600"}) == '{"s":"\U0001F600"}'


def test_previous_hashes_excluded_from_content_hash():
    """Reasoning-step multi-parent hashes are chain data, not content."""
    base = {
        "tuple_type": "REASONING_STEP",
        "id": "rs",
        "time": "2026-01-01T00:00:00Z",
        "previous_hashes": ["a" * 64],
        "tuple_data": {"content": "x"},
    }
    other = {**base, "previous_hashes": ["b" * 64]}
    assert canonical_content_hash(base) == canonical_content_hash(other)
    assert canonical_hash(base) != canonical_hash(other)


def test_small_floats_do_not_collide():
    """Distinct sub-1e-4 floats produce distinct hashes (fixes v1 4dp collision)."""
    d1 = {"tuple_type": "EVIDENCE", "id": "x", "time": "2026-01-01T00:00:00Z", "tuple_data": {"cost": 0.00001}}
    d2 = {"tuple_type": "EVIDENCE", "id": "x", "time": "2026-01-01T00:00:00Z", "tuple_data": {"cost": 0.00004}}
    assert canonical_json(d1) != canonical_json(d2)
    assert canonical_hash(d1) != canonical_hash(d2)


def test_conformance_vectors_python_parity():
    """All >=20 RFC 8785 conformance vectors match Python canonical functions."""
    path = REPO_ROOT / "reference_impl" / "conformance_vectors.jsonl"
    lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) >= 20
    for line in lines:
        vec = json.loads(line)
        t = vec["tuple"]
        assert canonical_json(t) == vec["canonical_json"], vec["name"]
        assert canonical_hash(t) == vec["hash"], vec["name"]
        assert canonical_content_hash(t) == vec["content_hash"], vec["name"]


def test_sha256_hex():
    """_sha256_hex should produce a 64-char hex string."""
    h = _sha256_hex("test")
    assert len(h) == 64
    assert all(c in "0123456789abcdef" for c in h)


def test_schema_extension_exists():
    """The hash chaining schema extension should exist."""
    schema = REPO_ROOT / "schemas" / "extensions" / "hash_chaining.schema.json"
    assert schema.exists()


def test_design_doc_exists():
    """The design rationale document should exist."""
    doc = REPO_ROOT / "docs" / "specs" / "HASH_CHAINING_DESIGN.md"
    assert doc.exists()


def test_worked_examples_form_valid_transitive_chain():
    """The three worked examples form a cryptographically valid transitive chain."""
    examples_dir = REPO_ROOT / "examples" / "hash_chaining"
    s1 = RealContractTuple.from_dict(
        json.loads((examples_dir / "chain_step1.json").read_text(encoding="utf-8"))
    )
    s2 = RealEvidenceTuple.from_dict(
        json.loads((examples_dir / "chain_step2.json").read_text(encoding="utf-8"))
    )
    s3 = RealAttestTuple.from_dict(
        json.loads((examples_dir / "chain_step3.json").read_text(encoding="utf-8"))
    )
    assert s1.previous_hash is None
    assert s2.previous_hash == s1.hash
    assert s3.previous_hash == s2.hash
    assert s3.evidence_hash == s2.hash
    assert verify_sequence([s1, s2, s3]) is True
