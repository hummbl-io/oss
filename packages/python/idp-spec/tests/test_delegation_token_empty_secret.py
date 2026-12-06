"""Regression tests for idp_spec delegation_token empty HMAC secret rejection (P2 follow-up to #608)."""

from __future__ import annotations

import pytest

from idp_spec.delegation_token import (
    DelegationTokenManager,
    TokenBinding,
    _compute_signature,
)


def test_compute_and_verify_signature_reject_empty_secret() -> None:
    with pytest.raises(ValueError, match="non-empty bytes"):
        _compute_signature({"a": 1}, b"")
    with pytest.raises(ValueError, match="non-empty bytes"):
        _compute_signature({"a": 1}, "not-bytes")  # type: ignore[arg-type]

    secret = b"valid-secret-key"
    mgr = DelegationTokenManager(secret=secret)
    dct = mgr.create_token(
        issuer="op",
        subject="agy",
        ops_allowed=["read"],
        binding=TokenBinding(task_id="t1", contract_id="c1"),
    )
    assert dct.verify_signature(secret) is True
    assert dct.verify_signature(b"") is False
    assert dct.verify_signature("not-bytes") is False  # type: ignore[arg-type]
