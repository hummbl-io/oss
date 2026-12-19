"""Regression tests for P2 follow-ups to #638 (D4 path containment) and #636 (unsized merkle index)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from hummbl_governance.kernel.doctrine_engine import DoctrineEngine
from hummbl_governance.primitives.merkle_anchor import MerkleTree, verify_inclusion_proof


def test_d4_blocks_absolute_parent_traversal_and_case_variants(tmp_path: Path) -> None:
    engine = DoctrineEngine(tmp_path)

    assert engine.validate_divergence_containment("brainstorm", ["playground/draft.md"]).valid is True
    assert engine.validate_divergence_containment("brainstorm", ["/tmp/scratch.txt"]).valid is True

    for bypass in (
        "../fleet/x",
        "/repo/rules/a",
        "Fleet/x",
        "C:/repo/skills/x",
        r"C:\repo\AGENTS\codex.md",
        "./rules/a",
        "fleet/../fleet/x",
        "../outside.txt",
    ):
        res = engine.validate_divergence_containment("brainstorm", [bypass])
        assert res.valid is False, f"Expected D4 block for {bypass!r}"


def test_unsized_verify_inclusion_proof_requires_index_exhaustion() -> None:
    entries = [hashlib.sha256(f"e{i}".encode()).hexdigest() for i in range(2)]
    tree = MerkleTree.from_entries(entries)
    root = tree.root_hash()
    proof0 = tree.inclusion_proof(0)
    assert len(proof0) == 1

    # Legitimate index 0 passes
    assert verify_inclusion_proof(tree.leaves[0], 0, proof0, root) is True
    # Index 2 (binary 10) has the same low bit as 0, previously ignored high bit and returned True!
    assert verify_inclusion_proof(tree.leaves[0], 2, proof0, root) is False
    assert verify_inclusion_proof(tree.leaves[0], 4, proof0, root) is False
    assert verify_inclusion_proof(tree.leaves[0], -1, proof0, root) is False
