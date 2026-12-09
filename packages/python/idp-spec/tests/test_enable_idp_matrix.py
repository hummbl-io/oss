"""Comprehensive ENABLE_IDP env-matrix fail-closed verification across idp-spec.

Verifies the canonical contract documented in README.md and tracked in
hummbl-io/oss#516:
- ENABLE_IDP unset or "true" (case-insensitive) -> enabled.
- ENABLE_IDP="false", "", "0", "1", "yes", or any unrecognized value ->
  strictly fail-closed across delegation_token, delegation_context, and
  governance_bus (no silent pass-through).
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from idp_spec import delegation_context as dctx_mod
from idp_spec import delegation_token as dt_mod
from idp_spec import governance_bus as gb_mod

ENABLED_VALUES = [None, "true", "TRUE", "True"]
FAIL_CLOSED_VALUES = ["false", "FALSE", "False", "", "0", "1", "yes", "invalid", " true "]
SECRET = b"matrix-test-hmac-secret-key-32b!"


@pytest.mark.parametrize("env_val", ENABLED_VALUES)
def test_enable_idp_enabled_matrix(env_val: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENABLE_IDP", raising=False)
    if env_val is not None:
        monkeypatch.setenv("ENABLE_IDP", env_val)

    assert dt_mod._is_idp_enabled() is True
    assert dctx_mod._is_idp_enabled() is True
    assert gb_mod._is_idp_enabled() is True

    mgr = dt_mod.DelegationTokenManager(secret=SECRET)
    binding = dt_mod.TokenBinding(task_id="t-1", contract_id="c-1")
    tok = mgr.create_token(
        issuer="agent-a",
        subject="agent-b",
        ops_allowed=["read"],
        binding=binding,
        expiry_minutes=30,
    )
    ok, err = mgr.validate_token(
        tok,
        expected_task_id=binding.task_id,
        expected_contract_id=binding.contract_id,
        expected_subject="agent-b",
    )
    assert ok is True and err is None
    lp_ok, lp_err = mgr.check_least_privilege(tok, "read", allowed_tools=["read", "write"])
    assert lp_ok is True and lp_err is None

    ctx = dctx_mod.create_root_context(
        intent_id="intent-1",
        delegator_id="agent-a",
        delegatee_id="agent-b",
        contract_id="c-1",
    )
    can_sub, sub_err = ctx.can_subdelegate()
    assert can_sub is True and sub_err is None
    child, child_err = ctx.create_child(delegatee_id="agent-c", contract_id="c-2")
    assert child is not None and child_err is None

    bus = gb_mod.GovernanceBus(base_dir=tmp_path)
    with patch.object(gb_mod, "_scrub_pii", side_effect=lambda d: dict(d)):
        written, bus_err = bus.append(
            intent_id="intent-1",
            task_id="t-1",
            tuple_type="DCT",
            tuple_data={"token_id": tok.token_id},
            contract_id="c-1",
            auto_sign=True,
        )
    assert written is True and bus_err is None
    assert len(list(bus.query_all())) == 1


@pytest.mark.parametrize("env_val", FAIL_CLOSED_VALUES)
def test_enable_idp_fail_closed_matrix(env_val: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # First create valid fixtures while enabled
    monkeypatch.setenv("ENABLE_IDP", "true")
    mgr = dt_mod.DelegationTokenManager(secret=SECRET)
    binding = dt_mod.TokenBinding(task_id="t-1", contract_id="c-1")
    tok = mgr.create_token(
        issuer="agent-a",
        subject="agent-b",
        ops_allowed=["read"],
        binding=binding,
        expiry_minutes=30,
    )
    ctx = dctx_mod.create_root_context(
        intent_id="intent-1",
        delegator_id="agent-a",
        delegatee_id="agent-b",
        contract_id="c-1",
    )

    # Now switch to fail-closed value
    monkeypatch.setenv("ENABLE_IDP", env_val)

    assert dt_mod._is_idp_enabled() is False
    assert dctx_mod._is_idp_enabled() is False
    assert gb_mod._is_idp_enabled() is False

    # 1. delegation_token fails closed
    with pytest.raises(RuntimeError, match="ENABLE_IDP"):
        mgr.create_token(
            issuer="agent-a",
            subject="agent-b",
            ops_allowed=["read"],
            binding=binding,
        )
    ok, err = mgr.validate_token(
        tok,
        expected_task_id=binding.task_id,
        expected_contract_id=binding.contract_id,
        expected_subject="agent-b",
    )
    assert ok is False and err == dt_mod.IDP_E_TOKEN_INVALID
    lp_ok, lp_err = mgr.check_least_privilege(tok, "read", allowed_tools=["read"])
    assert lp_ok is False and lp_err == dt_mod.IDP_E_DCT_VIOLATION

    # 2. delegation_context lifecycle fails closed without mutating status
    orig_status = ctx.status
    t_ok, t_err = ctx.transition("ISSUED")
    assert t_ok is False and t_err == dctx_mod.IDP_E_DISABLED
    assert ctx.status == orig_status

    can_sub, sub_err = ctx.can_subdelegate()
    assert can_sub is False and sub_err == dctx_mod.IDP_E_DISABLED

    child, child_err = ctx.create_child(delegatee_id="agent-c", contract_id="c-2")
    assert child is None and child_err == dctx_mod.IDP_E_DISABLED

    # 3. governance_bus fails closed without writing any log files
    bus = gb_mod.GovernanceBus(base_dir=tmp_path)
    with patch.object(gb_mod, "_scrub_pii", side_effect=lambda d: dict(d)):
        written, bus_err = bus.append(
            intent_id="intent-1",
            task_id="t-1",
            tuple_type="DCT",
            tuple_data={"token_id": tok.token_id},
            contract_id="c-1",
            auto_sign=True,
        )
    assert written is False and bus_err == gb_mod.IDP_E_AUDIT_INCOMPLETE
    assert list(tmp_path.glob("governance-*.jsonl*")) == []
    assert list(bus.query_all()) == []


def test_readme_documents_fail_closed_default_without_passthrough_contradiction() -> None:
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    assert "default to `ENABLE_IDP=true`" in readme
    assert "IDP_E_AUDIT_INCOMPLETE" in readme
    assert "IDP_E_DISABLED" in readme
    assert "There is no silent authorization or audit bypass" in readme
    assert "backward-compatible pass-through" not in readme.lower()
    assert "expected_task_id=" in readme
