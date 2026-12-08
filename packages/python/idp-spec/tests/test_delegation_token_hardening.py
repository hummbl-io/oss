"""Regression tests for idp_spec.delegation_token trust-bound and HMAC hardening."""

from __future__ import annotations

import pytest
from idp_spec.delegation_token import (
    DelegationCapabilityToken,
    TokenBinding,
    depth_bound_lookup,
)


@pytest.mark.parametrize(
    "bad_trust",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        -0.1,
        1.5,
        True,
        False,
        10**400,
        "0.95",
        None,
    ],
)
def test_depth_bound_lookup_fails_closed_on_invalid_trust(bad_trust):
    assert depth_bound_lookup("merge_kill_switch", bad_trust) == 0
    assert depth_bound_lookup("routine_analysis", bad_trust) == 0


def test_depth_bound_lookup_accepts_valid_trust():
    assert depth_bound_lookup("code_edit", 0.8) == 4
    assert depth_bound_lookup("code_edit", 0.5) == 0


def test_verify_signature_fails_closed_on_non_ascii_and_empty_signature():
    token_non_ascii = DelegationCapabilityToken(
        token_id="tok-1",
        issuer="lead",
        subject="worker",
        binding=TokenBinding(task_id="t1", contract_id="c1"),
        signature="deadbeef-\u00e9",
    )
    assert token_non_ascii.verify_signature(b"secret-key") is False

    token_empty = DelegationCapabilityToken(
        token_id="tok-2",
        issuer="lead",
        subject="worker",
        binding=TokenBinding(task_id="t1", contract_id="c1"),
        signature="",
    )
    assert token_empty.verify_signature(b"secret-key") is False
