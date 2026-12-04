"""Hardening regression tests for agent_governance.primitives."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest
from agent_governance.primitives import (
    ActionType,
    AuditBus,
    CircuitBreaker,
    CostGovernor,
    DelegationToken,
)


def test_cost_governor_rejects_negative_nan_inf_and_bool() -> None:
    for bad in (-1.0, float("nan"), float("inf"), float("-inf"), Decimal("NaN"), True):
        with pytest.raises(ValueError, match="max_budget_usd"):
            CostGovernor(bad)  # type: ignore[arg-type]

    gov = CostGovernor(10.0)
    gov.record_spend(4.0)
    for bad in (-5.0, float("nan"), float("inf"), Decimal(-1), True):
        with pytest.raises(ValueError, match="amount_usd"):
            gov.record_spend(bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="prospective_spend"):
            gov.is_within_budget(bad)  # type: ignore[arg-type]
    assert gov.spend_usd == Decimal("4.0")


def test_circuit_breaker_clears_half_open_probe_on_base_exception() -> None:
    cb = CircuitBreaker("test", failure_threshold=1, recovery_timeout=0.0)
    try:
        with cb:
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert cb.is_open is True

    # Simulate BaseException (e.g., KeyboardInterrupt / CancelledError) during half-open probe
    cb.last_failure_time = 0.0
    try:
        with cb:
            raise KeyboardInterrupt()
    except KeyboardInterrupt:
        pass

    assert cb.half_open_probe_active is False
    # Next probe must NOT be wedged
    with cb:
        pass
    assert cb.is_open is False


def test_delegation_token_rejects_nan_expiry_and_non_ascii_signature() -> None:
    tok = DelegationToken.issue("issuer", "delegate", "read", "secret-key")
    tok.expires_at = float("nan")
    assert tok.verify("secret-key") is False

    tok2 = DelegationToken.issue("issuer", "delegate", "read", "secret-key")
    tok2.signature = "\u00e9-non-ascii"
    assert tok2.verify("secret-key") is False
    tok2.signature = None  # type: ignore[assignment]
    assert tok2.verify("secret-key") is False


def test_audit_bus_persist_failure_does_not_advance_in_memory_chain(tmp_path: Path) -> None:
    log_path = tmp_path / "audit.jsonl"
    bus = AuditBus(log_file=str(log_path))
    r1 = bus.record_event("agent-1", ActionType.TOOL_EXECUTION, {"step": 1})
    assert r1.seq == 1

    with (
        patch("agent_governance.primitives.os.fsync", side_effect=OSError("disk full")),
        pytest.raises(OSError, match="disk full"),
    ):
        bus.record_event("agent-1", ActionType.TOOL_EXECUTION, {"step": 2})

    assert len(bus.records) == 1
    assert bus._seq == 1
    assert bus._last_hash == r1.entry_hash
