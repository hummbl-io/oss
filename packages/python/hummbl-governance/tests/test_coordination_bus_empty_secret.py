"""Regression tests for coordination_bus empty HMAC secret rejection (P2 follow-up to #616)."""

from __future__ import annotations

import pytest

from hummbl_governance.coordination_bus import sign_message, verify_message


def test_sign_and_verify_reject_empty_secret_and_non_ascii_sig() -> None:
    with pytest.raises(ValueError, match="non-empty string"):
        sign_message("hello", "")
    with pytest.raises(ValueError, match="non-empty string"):
        sign_message("hello", None)  # type: ignore[arg-type]

    sig = sign_message("hello", "valid-secret")
    assert verify_message("hello", sig, "valid-secret") is True
    assert verify_message("hello", sig, "") is False
    assert verify_message("hello", "", "valid-secret") is False
    # Non-ASCII signature must return False, not raise TypeError in compare_digest
    assert verify_message("hello", "sïg-ünicode", "valid-secret") is False
