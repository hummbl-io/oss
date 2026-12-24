"""A circuit breaker that no call goes through must not be reported as healthy."""

import governance_mcp_sandbox
import governance_mcp_server
import pytest
from hummbl_governance import CircuitBreaker


def _fail():
    raise RuntimeError("service down")


@pytest.mark.parametrize("module", [governance_mcp_server, governance_mcp_sandbox])
def test_breaker_state(module):
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=60)
    assert module.breaker_state(cb) == "NOT_IN_USE"
    cb.call(lambda: None)
    assert module.breaker_state(cb) == "CLOSED"
    with pytest.raises(RuntimeError):
        cb.call(_fail)
    assert module.breaker_state(cb) == "OPEN"


def test_the_server_reports_it(monkeypatch):
    monkeypatch.setitem(governance_mcp_server._instances, "cb", CircuitBreaker())
    assert governance_mcp_server._handle_circuit_breaker_status({})["state"] == "NOT_IN_USE"
