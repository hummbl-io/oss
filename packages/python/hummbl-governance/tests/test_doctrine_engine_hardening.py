"""Regression tests for kernel.doctrine_engine D1/D4/D5/D6/D7 hardening."""

from __future__ import annotations

from pathlib import Path

from hummbl_governance.kernel.doctrine_engine import DoctrineEngine, Stage


def test_d1_playground_blocks_path_traversal_escapes(tmp_path: Path) -> None:
    engine = DoctrineEngine(tmp_path)

    # Legitimate isolated paths pass
    assert engine.validate_playground_context("agy", ["playground/exp.py", "/tmp/scratch.txt"]).valid is True

    # Traversal escapes must fail closed
    for escape in (
        "playground/../fleet/secret.json",
        "playground/../../etc/passwd",
        "/tmp/../fleet/rules.md",
        r"playground\..\rules\guardrail.md",
    ):
        res = engine.validate_playground_context("agy", [escape])
        assert res.valid is False, f"Expected D1 block for {escape!r}"


def test_d4_divergence_containment_blocks_normalized_convergent_paths(tmp_path: Path) -> None:
    engine = DoctrineEngine(tmp_path)

    assert engine.validate_divergence_containment("brainstorm", ["playground/draft.md"]).valid is True

    for bypass in (
        "./fleet/config.yaml",
        "sandbox/../rules/bus-protocol.md",
        "/skills/deploy/SKILL.md",
        r"agents\codex.md",
    ):
        res = engine.validate_divergence_containment("brainstorm", [bypass])
        assert res.valid is False, f"Expected D4 block for {bypass!r}"


def test_d5_d6_promotion_rejects_blank_signature_and_handles_unhashable_contest(tmp_path: Path) -> None:
    engine = DoctrineEngine(tmp_path, receipt_verifier=lambda _receipt: True)

    # Whitespace-only signature must fail D5
    res = engine.validate_promotion(
        Stage.PLAYGROUND,
        Stage.SANDBOX,
        operator_receipt={"action_type": "PROMOTE", "signature": "   "},
    )
    assert res.valid is False

    # Unhashable contest_status must not crash with TypeError
    res = engine.validate_promotion(
        Stage.PLAYGROUND,
        Stage.SANDBOX,
        operator_receipt={"action_type": "PROMOTE", "signature": "ed25519:valid"},
        open_contests=[{"contest_id": "c1", "contest_status": ["flagged"]}],
    )
    assert res.valid is True


def test_d7_invariant_change_requires_exact_true_and_non_blank_evidence_and_hash(tmp_path: Path) -> None:
    engine = DoctrineEngine(tmp_path)

    # Truthy non-bool operator_approval must fail D7
    res = engine.validate_invariant_change(
        {
            "authority": {"operator_approval": "false", "approver_id": "op-1"},
            "evidence": {"evidence_refs": ["audit-1"]},
            "receipt": {"receipt_hash": "abc123"},
        }
    )
    assert res.valid is False

    # Blank evidence_refs entry must fail D7
    res = engine.validate_invariant_change(
        {
            "authority": {"operator_approval": True, "approver_id": "op-1"},
            "evidence": {"evidence_refs": ["   "]},
            "receipt": {"receipt_hash": "abc123"},
        }
    )
    assert res.valid is False

    # Blank receipt_hash must fail D7
    res = engine.validate_invariant_change(
        {
            "authority": {"operator_approval": True, "approver_id": "op-1"},
            "evidence": {"evidence_refs": ["audit-1"]},
            "receipt": {"receipt_hash": "   "},
        }
    )
    assert res.valid is False
