# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""A tuple must not be able to choose a label that turns its signature check off."""

from __future__ import annotations

import pytest

from hummbl_governance.primitives.basen_tuple import (
    BaseNTuple,
    create_evidence_tuple,
    sign_tuple,
    sign_tuple_ed25519,
    verify_tuple,
)

SECRET = b"k" * 32
REFUSED = (False, "TUPLE_E_SIGNATURE_INVALID")
SIGNED = sign_tuple(create_evidence_tuple("agent", "tool", {"x": 1}), SECRET)


def _with(**changes: object) -> BaseNTuple:
    return BaseNTuple(**{**SIGNED.to_dict(), **changes})


def test_valid_hmac_signature_passes() -> None:
    assert verify_tuple(SIGNED, secret=SECRET) == (True, None)
    assert verify_tuple(SIGNED, secret=SECRET, require_signature=True) == (True, None)


@pytest.mark.parametrize("label", ["ed25519", "hmac-sha256", "none", None])
def test_forged_signature_is_refused_whatever_its_label(label: str | None) -> None:
    assert verify_tuple(_with(signature="0" * 64, signature_algorithm=label), secret=SECRET) == REFUSED


@pytest.mark.parametrize("label", ["hmac-sha256", "none", None])
def test_public_key_alone_does_not_accept_another_label(label: str | None) -> None:
    forged = _with(signature="0" * 64, signature_algorithm=label)
    assert verify_tuple(forged, ed25519_public_key=b"\x01" * 32) == REFUSED


def test_unsigned_tuple_is_refused_only_when_a_signature_is_required() -> None:
    unsigned = _with(signature=None, signature_algorithm=None)
    assert verify_tuple(unsigned, secret=SECRET) == (True, None)
    assert verify_tuple(unsigned, secret=SECRET, require_signature=True) == REFUSED


def test_required_signature_without_any_key_is_refused() -> None:
    assert verify_tuple(SIGNED) == (True, None)
    assert verify_tuple(SIGNED, require_signature=True) == REFUSED


def test_ed25519_signature_needs_the_public_key() -> None:
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    signed = sign_tuple_ed25519(create_evidence_tuple("agent", "tool", {"x": 1}), private.private_bytes_raw())
    assert verify_tuple(signed, ed25519_public_key=public) == (True, None)
    assert verify_tuple(signed, secret=SECRET, ed25519_public_key=public) == (True, None)
    assert verify_tuple(signed, secret=SECRET) == REFUSED
