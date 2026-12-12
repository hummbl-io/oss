"""Verify hummbl-mcp aligns with idp-spec's canonical ENABLE_IDP=true default."""

from __future__ import annotations

import pytest

from hummbl_mcp import _governance_bus, mcp_call_tracer


@pytest.mark.parametrize("env_val", [None, "true", "TRUE", "True"])
def test_mcp_idp_enabled_by_default(env_val: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENABLE_IDP", raising=False)
    if env_val is not None:
        monkeypatch.setenv("ENABLE_IDP", env_val)
    assert _governance_bus._is_idp_enabled() is True
    assert mcp_call_tracer._is_idp_enabled() is True


@pytest.mark.parametrize("env_val", ["false", "FALSE", "", "0", "1", "yes", "invalid"])
def test_mcp_idp_disabled_for_non_true_values(env_val: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_IDP", env_val)
    assert _governance_bus._is_idp_enabled() is False
    assert mcp_call_tracer._is_idp_enabled() is False
