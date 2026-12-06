"""Regression tests for basen_tuple and basen_tier validation and durability."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from basen.basen_tier import classify, classify_with_context, is_governed, is_read
from basen.basen_tuple import (
    BaseNTuple,
    append_tuple,
    create_evidence_tuple,
    sign_tuple,
    verify_tuple_signature,
)


@pytest.mark.parametrize("bad_drift", [-0.1, 1.1, float("nan"), float("inf"), True])
def test_basen_tuple_rejects_invalid_drift(bad_drift) -> None:
    with pytest.raises(ValueError, match="drift"):
        BaseNTuple(drift=bad_drift)


@pytest.mark.parametrize("bad_tier", [-1, 4, True, False, 1.5])
def test_basen_tuple_rejects_invalid_tier(bad_tier) -> None:
    with pytest.raises(ValueError, match="tier"):
        BaseNTuple(tier=bad_tier)


def test_sign_and_verify_reject_empty_secret_and_handle_non_ascii_sig() -> None:
    tup = create_evidence_tuple("agy", "bus.post", {"msg": "hi"})
    with pytest.raises(ValueError, match="non-empty bytes"):
        sign_tuple(tup, b"")
    with pytest.raises(ValueError, match="non-empty bytes"):
        verify_tuple_signature(tup, b"")

    signed = sign_tuple(tup, b"secret-key")
    assert verify_tuple_signature(signed, b"secret-key") is True

    bad_sig_tuple = BaseNTuple(**{**tup.to_dict(), "signature": "é" * 64})
    assert verify_tuple_signature(bad_sig_tuple, b"secret-key") is False


def test_append_tuple_fsyncs_log(tmp_path: Path) -> None:
    log_file = tmp_path / "tuples.jsonl"
    tup = create_evidence_tuple("agy", "bus.post", {"k": "v"})
    with patch("basen.basen_tuple.os.fsync") as mock_fsync:
        append_tuple(tup, str(log_file))
        assert mock_fsync.call_count == 1
    assert log_file.is_file()


def test_basen_tier_guards_unhashable_and_empty_previous_hash() -> None:
    assert classify(["bus_read"]) == 1  # type: ignore[arg-type]
    assert is_read(["bus_read"]) is False  # type: ignore[arg-type]
    assert is_governed(["idp_attest"]) is False  # type: ignore[arg-type]
    assert classify_with_context("idp_attest", "") == 2
    assert classify_with_context("idp_attest", "   ") == 2
    assert classify_with_context("idp_attest", "abc123") == 3
