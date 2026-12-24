# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for verifier-only Ed25519 DelegationTokenManager, caveats/selectors/revocation,
signing_method binding, and AuthProvider wiring in MutationGate (FW-GOV-DELEG-AUTH-01).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from hummbl_governance.delegation import (
    E_DCT_VIOLATION,
    E_TOKEN_EXPIRED,
    E_TOKEN_INVALID,
    Caveat,
    DelegationTokenManager,
    ResourceSelector,
    TokenBinding,
)
from hummbl_governance.kernel.auth_provider import AgentCredential
from hummbl_governance.kernel.authority_engine import AuthorityCheck
from hummbl_governance.kernel.mutation_gate import MutationGate, MutationRequest


class _DummyKernel:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.authority = None

    def exercise_authority(self, agent_id: str, role_id: str, authority: str, context: dict) -> AuthorityCheck:
        return AuthorityCheck(
            permitted=True,
            reason="ok",
        )


class _MapAuthProvider:
    def __init__(self, mapping: dict[str, str]) -> None:
        self._mapping = mapping

    def resolve(self, agent_id: str) -> AgentCredential | None:
        tok = self._mapping.get(agent_id)
        if not tok:
            return None
        return AgentCredential(agent_id=agent_id, token=tok, token_type="pat", scopes=["repo"])

    def list_configured_agents(self) -> list[str]:
        return list(self._mapping.keys())


def test_verifier_only_ed25519_manager_verifies_and_blocks_signing() -> None:
    ed25519 = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    priv = ed25519.Ed25519PrivateKey.generate()
    pub_bytes = priv.public_key().public_bytes_raw()

    issuer_mgr = DelegationTokenManager(signing_method="ed25519", private_key=priv)
    verifier_mgr = DelegationTokenManager(signing_method="ed25519", public_key=pub_bytes)
    verifier_obj_mgr = DelegationTokenManager(signing_method="ed25519", public_key=priv.public_key())

    token = issuer_mgr.create_token(
        issuer="orchestrator",
        subject="worker",
        ops_allowed=["read"],
        binding=TokenBinding("t1", "c1"),
    )
    assert verifier_mgr.validate_token(token) == (True, None)
    assert verifier_obj_mgr.validate_token(token) == (True, None)

    with pytest.raises(ValueError, match="verifier-only"):
        verifier_mgr.create_token(
            issuer="orchestrator",
            subject="worker",
            ops_allowed=["read"],
            binding=TokenBinding("t1", "c1"),
        )


def test_signing_method_bound_in_signed_payload_and_algorithm_pinned() -> None:
    mgr = DelegationTokenManager(secret=b"super-secret")
    token = mgr.create_token(
        issuer="orch",
        subject="worker",
        ops_allowed=["read"],
        binding=TokenBinding("t1", "c1"),
    )
    assert token.to_dict()["signing_method"] == "hmac_sha256"
    mutated = replace(token, signing_method="ed25519")
    assert mgr.validate_token(mutated) == (False, E_TOKEN_INVALID)


def test_token_revocation_fails_closed() -> None:
    mgr = DelegationTokenManager(secret=b"super-secret")
    token = mgr.create_token(
        issuer="orch",
        subject="worker",
        ops_allowed=["read"],
        binding=TokenBinding("t1", "c1"),
    )
    assert mgr.validate_token(token) == (True, None)
    mgr.revoke_token(token.token_id)
    assert mgr.is_revoked(token.token_id) is True
    assert mgr.validate_token(token) == (False, E_TOKEN_INVALID)


def test_resource_selectors_and_caveats_enforced_in_check_least_privilege() -> None:
    mgr = DelegationTokenManager(secret=b"super-secret")
    token = mgr.create_token(
        issuer="orch",
        subject="worker",
        ops_allowed=["read"],
        binding=TokenBinding("t1", "c1"),
        resource_selectors=[ResourceSelector("repo", "hummbl-io/oss*")],
        caveats=[
            Caveat("c-rate", "RATE_LIMIT", {"max_calls": 1}),
            Caveat("c-appr", "APPROVAL_REQUIRED", {}),
        ],
    )
    # Missing approval fails closed
    assert mgr.check_least_privilege(token, "read", requested_resource="hummbl-io/oss") == (False, E_DCT_VIOLATION)
    # Disallowed resource fails closed
    assert mgr.check_least_privilege(
        token, "read", requested_resource="other/repo", context={"approved": True}
    ) == (False, E_DCT_VIOLATION)
    # Valid resource + approval succeeds once (RATE_LIMIT max_calls=1)
    assert mgr.check_least_privilege(
        token, "read", requested_resource="hummbl-io/oss", resource_type="repo", context={"approved": True}
    ) == (True, None)
    # Second call hits RATE_LIMIT
    assert mgr.check_least_privilege(
        token, "read", requested_resource="hummbl-io/oss", resource_type="repo", context={"approved": True}
    ) == (False, E_DCT_VIOLATION)

    expired_caveat_tok = mgr.create_token(
        issuer="orch",
        subject="worker",
        ops_allowed=["read"],
        binding=TokenBinding("t1", "c1"),
        caveats=[Caveat("c-time", "TIME_BOUND", {"not_after": "2020-01-01T00:00:00Z"})],
    )
    assert mgr.check_least_privilege(expired_caveat_tok, "read") == (False, E_TOKEN_EXPIRED)


def test_mutation_gate_enforces_wired_auth_provider_fail_closed(tmp_path: Path) -> None:
    kernel = _DummyKernel(tmp_path)
    gate = MutationGate(kernel, auth_provider=_MapAuthProvider({"agy": "ghp_1234567890abcdef123456"}))

    blocked = gate.check(MutationRequest(mutation_type="commit", agent_id="unknown-agent", role_id="dev", target="oss"))
    assert blocked.permitted is False
    assert "AuthProvider" in blocked.reason

    allowed = gate.check(MutationRequest(mutation_type="commit", agent_id="agy", role_id="dev", target="oss"))
    assert allowed.permitted is True


def test_rate_limit_caveat_is_atomic_under_concurrent_threads() -> None:
    import threading

    mgr = DelegationTokenManager(secret=b"super-secret")
    token = mgr.create_token(
        issuer="orch",
        subject="worker",
        ops_allowed=["read"],
        binding=TokenBinding("t1", "c1"),
        caveats=[Caveat("c-rate", "RATE_LIMIT", {"max_calls": 3})],
    )
    n_threads = 16
    barrier = threading.Barrier(n_threads)
    results: list[tuple[bool, str | None]] = []
    results_lock = threading.Lock()

    def _worker() -> None:
        barrier.wait()
        res = mgr.check_least_privilege(token, "read")
        with results_lock:
            results.append(res)

    threads = [threading.Thread(target=_worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    allowed_count = sum(1 for ok, _ in results if ok)
    denied_count = sum(1 for ok, err in results if not ok and err == E_DCT_VIOLATION)
    assert allowed_count == 3
    assert denied_count == n_threads - 3
