"""Regression tests for kernel.identity_engine and kernel.training_receipt hardening."""

from __future__ import annotations

from pathlib import Path

import pytest

from hummbl_governance.kernel.identity_engine import IdentityEngine
from hummbl_governance.kernel.invariants import KernelPanic
from hummbl_governance.kernel.training_receipt import auto_register, register_training_result


def test_identity_engine_rejects_blank_agent_id_and_blocks_revoked_confirm_role(tmp_path: Path) -> None:
    engine = IdentityEngine(tmp_path)

    with pytest.raises(KernelPanic, match="Invalid agent_id"):
        engine.register("   ")

    engine.register("agent-a", trust_tier="MEDIUM")
    engine.claim_role("agent-a", "reviewer")
    claim = engine._role_claims["agent-a:reviewer"]
    claim["receipts_submitted"] = 10
    claim["receipts_compliant"] = 10

    # Revoking the agent during probation must prevent confirm_role from succeeding
    engine.update_tier("agent-a", "REVOKED")
    assert engine.confirm_role("agent-a", "reviewer") is False
    assert "reviewer" not in engine.resolve("agent-a").active_roles  # type: ignore[union-attr]

    # Persistence round-trip via atomic writes
    reloaded = IdentityEngine(tmp_path)
    assert "agent-a" in reloaded.list_identities()


def test_training_receipt_guards_bool_non_finite_overflow_and_none_metrics(tmp_path: Path) -> None:
    reg_path = str(tmp_path / "models.jsonl")

    with pytest.raises(TypeError, match="result must be a dict"):
        register_training_result("m1", "bad", "char_lm", registry_path=reg_path)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="best_val_loss"):
        register_training_result("m1", {"best_val_loss": True}, "char_lm", registry_path=reg_path)

    with pytest.raises(ValueError, match="finite"):
        register_training_result("m1", {"best_val_loss": float("nan")}, "char_lm", registry_path=reg_path)

    with pytest.raises(ValueError, match="overflows perplexity"):
        register_training_result("m1", {"best_val_loss": 1000.0}, "char_lm", registry_path=reg_path)

    # None optional metrics and non-dict config should not crash
    auto_register(
        {"best_val_loss": 1.5, "train_tokens": None, "n_params": None, "config": None},
        registry_path=reg_path,
    )
    assert Path(reg_path).exists()
