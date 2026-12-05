"""Regression tests for primitives.merkle_anchor and primitives.tuple_schema_registry hardening."""

from __future__ import annotations

import hashlib

import pytest

from hummbl_governance.primitives.merkle_anchor import (
    MerkleTree,
    verify_consistency_proof,
    verify_inclusion_proof,
)
from hummbl_governance.primitives.tuple_schema_registry import (
    TupleSchemaRegistry,
    get_golden_fixture,
    migrate_tuple,
)


def _h(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def test_verify_inclusion_proof_rejects_out_of_range_negative_bool_and_bad_hex() -> None:
    tree = MerkleTree.from_entries([_h("e0")])
    root = tree.root_hash()
    leaf = tree.leaves[0]

    # Valid size-1 tree proof
    assert verify_inclusion_proof(leaf, 0, [], root, tree_size=1) is True

    # Previously leaf_index=5 with tree_size=1 and proof=[] returned True!
    assert verify_inclusion_proof(leaf, 5, [], root, tree_size=1) is False
    assert verify_inclusion_proof(leaf, -1, [], root, tree_size=1) is False
    assert verify_inclusion_proof(leaf, False, [], root, tree_size=1) is False
    assert verify_inclusion_proof(leaf, 0, [], root, tree_size=0) is False
    assert verify_inclusion_proof(leaf, 0, [], root, tree_size=True) is False

    # Malformed hex must return False, not raise ValueError
    assert verify_inclusion_proof("not-hex", 0, [], "not-hex", tree_size=1) is False
    assert verify_inclusion_proof(leaf, 0, ["not-hex"], root, tree_size=2) is False


def test_verify_consistency_proof_rejects_negative_bool_and_bad_hex() -> None:
    root = _h("root")
    # Previously negative equal sizes returned True!
    assert verify_consistency_proof(root, -1, root, -1, []) is False
    assert verify_consistency_proof(root, 0, root, -1, []) is False
    assert verify_consistency_proof(root, False, root, True, []) is False

    # Malformed hex in proof must return False, not raise ValueError
    assert verify_consistency_proof(root, 1, root, 2, ["zz", "yy"]) is False


def test_tuple_schema_registry_deepcopy_and_mode_validation() -> None:
    # Mutating nested dict in golden fixture must not corrupt global GOLDEN_FIXTURES
    f1 = get_golden_fixture("1.0.0")
    f1["evidence"]["ops_executed"].append("MUTATED")
    f2 = get_golden_fixture("1.0.0")
    assert "MUTATED" not in f2["evidence"]["ops_executed"]

    # Non-dict tuple_dict raises TypeError
    with pytest.raises(TypeError, match="tuple_dict must be a dict"):
        migrate_tuple("not-a-dict")  # type: ignore[arg-type]

    # Invalid compatibility mode rejected at construction time
    with pytest.raises(ValueError, match="Invalid compatibility mode"):
        TupleSchemaRegistry(compatibility_mode="INVALID")

    reg = TupleSchemaRegistry(compatibility_mode="FULL")
    assert reg.compatibility_mode == "FULL"
