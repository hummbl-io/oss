# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Fail-closed caveat enforcement and rate-limit counting (oss#682 review findings).

A caveat the evaluator cannot enforce must never authorize. These tests cover
the create-time rejection and the evaluation-time denial for tokens that reach
evaluation without create_token (deserialized, or issued by an older version).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from hummbl_governance.delegation import (
    E_DCT_VIOLATION,
    E_TOKEN_EXPIRED,
    Caveat,
    DelegationTokenManager,
    TokenBinding,
)
from hummbl_governance.kernel.authority_engine import AuthorityCheck
from hummbl_governance.kernel.mutation_gate import MutationGate, MutationRequest

UNENFORCEABLE = [
    pytest.param(Caveat("tb", "TIME_BOUND", {}), "TIME_BOUND needs", id="time-bound-empty"),
    pytest.param(Caveat("tb", "TIME_BOUND", {"max_hours": 2}), "TIME_BOUND needs", id="time-bound-unread-key"),
    pytest.param(Caveat("tb", "TIME_BOUND", {"not_after": "soon"}), "ISO 8601", id="time-bound-garbage"),
    pytest.param(Caveat("rl", "RATE_LIMIT", {"max_calls": "3"}), "max_calls", id="rate-limit-string"),
    pytest.param(Caveat("rl", "RATE_LIMIT", {"max_per_hour": 100}), "max_calls", id="rate-limit-unread-key"),
    pytest.param(Caveat("rl", "RATE_LIMIT", {"max_calls": True}), "max_calls", id="rate-limit-bool"),
    pytest.param(Caveat("rl", "RATE_LIMIT", {"max_calls": 0}), "max_calls", id="rate-limit-zero"),
    pytest.param(Caveat("rl", "RATE_LIMIT", {"max_calls": 2.0}), "max_calls", id="rate-limit-float"),
    pytest.param(Caveat("x", "GEO_FENCE", {}), "unknown caveat type", id="unknown-type"),  # type: ignore[arg-type]
]


def _mgr() -> DelegationTokenManager:
    return DelegationTokenManager(secret=b"test-secret")


def _token(mgr: DelegationTokenManager, caveats: list[Caveat] | None = None, **kw):
    return mgr.create_token(
        issuer="orch",
        subject="worker",
        ops_allowed=["read"],
        binding=TokenBinding("t1", "c1"),
        caveats=caveats,
        **kw,
    )


@pytest.mark.parametrize(("caveat", "message"), UNENFORCEABLE)
def test_create_token_rejects_unenforceable_caveat(caveat: Caveat, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _token(_mgr(), [caveat])


@pytest.mark.parametrize(("caveat", "message"), UNENFORCEABLE)
def test_unenforceable_caveat_denies_at_evaluation(caveat: Caveat, message: str) -> None:
    mgr = _mgr()
    smuggled = replace(_token(mgr), caveats=(caveat,))
    allowed, error = mgr._evaluate_caveats(smuggled, None)
    assert allowed is False
    assert error == (E_TOKEN_EXPIRED if caveat.type == "TIME_BOUND" else E_DCT_VIOLATION)


def test_time_bound_without_cutoff_cannot_outlive_a_token_with_no_expiry() -> None:
    # The reported case: no token expiry, so the caveat is the only time limit.
    mgr = _mgr()
    with pytest.raises(ValueError):
        _token(mgr, [Caveat("tb", "TIME_BOUND", {})], expiry_minutes=None)


def test_valid_time_bound_still_enforced() -> None:
    mgr = _mgr()
    future = _token(mgr, [Caveat("tb", "TIME_BOUND", {"not_after": "2099-01-01T00:00:00Z"})])
    past = _token(mgr, [Caveat("tb", "TIME_BOUND", {"expires_at": "2020-01-01T00:00:00+00:00"})])
    assert mgr.check_least_privilege(future, "read") == (True, None)
    assert mgr.check_least_privilege(past, "read") == (False, E_TOKEN_EXPIRED)


def test_valid_integer_rate_limit_still_counts() -> None:
    mgr = _mgr()
    token = _token(mgr, [Caveat("rl", "RATE_LIMIT", {"max_calls": 2})])
    assert [mgr.check_least_privilege(token, "read")[0] for _ in range(3)] == [True, True, False]


def test_duplicate_caveat_id_counts_one_call_per_authorization() -> None:
    # Two identical caveats share a counter key. Before the fix the first
    # authorization added two, so the second call failed after one success.
    mgr = _mgr()
    twin = Caveat("rl", "RATE_LIMIT", {"max_calls": 3})
    token = _token(mgr, [twin, twin])
    assert [mgr.check_least_privilege(token, "read")[0] for _ in range(4)] == [True, True, True, False]


def test_shared_key_uses_the_strictest_limit() -> None:
    mgr = _mgr()
    token = _token(mgr, [
        Caveat("rl", "RATE_LIMIT", {"max_calls": 5}),
        Caveat("rl", "RATE_LIMIT", {"max_calls": 2}),
    ])
    assert [mgr.check_least_privilege(token, "read")[0] for _ in range(3)] == [True, True, False]


def test_distinct_keys_each_move_by_one() -> None:
    mgr = _mgr()
    token = _token(mgr, [
        Caveat("a", "RATE_LIMIT", {"max_calls": 1}),
        Caveat("b", "RATE_LIMIT", {"max_calls": 3}),
    ])
    assert mgr.check_least_privilege(token, "read") == (True, None)
    assert mgr._rate_limit_counts == {(token.token_id, "a"): 1, (token.token_id, "b"): 1}
    # "a" is exhausted; the denial must not advance "b".
    assert mgr.check_least_privilege(token, "read") == (False, E_DCT_VIOLATION)
    assert mgr._rate_limit_counts[(token.token_id, "b")] == 1


def test_denied_authorization_does_not_burn_a_call() -> None:
    mgr = _mgr()
    token = _token(mgr, [
        Caveat("rl", "RATE_LIMIT", {"max_calls": 1}),
        Caveat("ap", "APPROVAL_REQUIRED", {}),
    ])
    assert mgr.check_least_privilege(token, "read") == (False, E_DCT_VIOLATION)
    assert mgr.check_least_privilege(token, "read", context={"approved": True}) == (True, None)


class _Kernel:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.authority = None

    def exercise_authority(self, agent_id: str, role_id: str, authority: str, context: dict) -> AuthorityCheck:
        return AuthorityCheck(permitted=True, reason="ok")


class _RaisingProvider:
    """Stands in for GitHubAppAuthProvider with an unreadable private-key file."""

    def resolve(self, agent_id: str):
        raise PermissionError("[Errno 13] Permission denied: 'C:/secret/path/app-key.pem'")

    def list_configured_agents(self) -> list[str]:
        return ["agy"]


def _request() -> MutationRequest:
    return MutationRequest(mutation_type="commit", agent_id="agy", role_id="dev", target="oss")


def test_provider_exception_becomes_a_logged_denial(tmp_path: Path) -> None:
    gate = MutationGate(_Kernel(tmp_path), auth_provider=_RaisingProvider())
    result = gate.check(_request())
    assert result.permitted is False
    assert "AuthProvider raised PermissionError" in result.reason
    assert "secret/path" not in result.reason
    log = (tmp_path / "mutation_gate.jsonl").read_text(encoding="utf-8")
    assert "AuthProvider raised PermissionError" in log
    assert "secret/path" not in log


def test_guard_blocks_instead_of_propagating_provider_exception(tmp_path: Path) -> None:
    gate = MutationGate(_Kernel(tmp_path), auth_provider=_RaisingProvider())
    ran: list[bool] = []
    with pytest.raises(PermissionError) as excinfo:
        gate.guard(_request(), lambda: ran.append(True))
    assert ran == []
    assert "AuthProvider raised PermissionError" in str(excinfo.value)
