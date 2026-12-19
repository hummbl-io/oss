"""Regression tests for kernel.receipt_engine path-traversal and signature hardening."""

from __future__ import annotations

from pathlib import Path

import pytest

from hummbl_governance.kernel.identity_engine import IdentityEngine
from hummbl_governance.kernel.receipt_engine import Receipt, ReceiptEngine


def test_receipt_verify_signature_rejects_empty_or_non_bytes_secret() -> None:
    r = Receipt(
        receipt_id="r-1",
        agent_id="agy",
        sequence_id=0,
        prev_receipt_hash="",
        timestamp="2026-12-04T10:00:00Z",
        action_type="STATUS",
        signature="deadbeef",
    )
    assert r.verify_signature(b"") is False
    assert r.verify_signature("not-bytes") is False  # type: ignore[arg-type]


def test_receipt_engine_blocks_agent_id_path_traversal(tmp_path: Path) -> None:
    ie = IdentityEngine(tmp_path)
    re_eng = ReceiptEngine(tmp_path, signing_secret=b"test-secret-key", identity_engine=ie)

    for bad_id in ("../escape", "a/b", r"a\b", "..", "", "   ", "agent\x00evil"):
        with pytest.raises(ValueError, match="Invalid agent_id"):
            re_eng.list_for_agent(bad_id)

        bad_receipt = Receipt(
            receipt_id="r-bad",
            agent_id=bad_id,
            sequence_id=0,
            prev_receipt_hash="",
            timestamp="2026-12-04T10:00:00Z",
            action_type="STATUS",
            signature="abc",
        )
        with pytest.raises(ValueError, match="Invalid agent_id"):
            re_eng.store(bad_receipt)


def test_register_agent_key_rejects_non_bytes_and_blank_agent_id(tmp_path: Path) -> None:
    ie = IdentityEngine(tmp_path)
    re_eng = ReceiptEngine(tmp_path, signing_secret=b"test-secret-key", identity_engine=ie)

    with pytest.raises(ValueError, match="non-empty"):
        re_eng.register_agent_key("agy", "not-bytes")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="non-empty"):
        re_eng.register_agent_key("   ", b"secret")

    ie.register("agy", trust_tier="TRUSTED")
    re_eng.register_agent_key("agy", b"dedicated-key")
    r = re_eng.create_and_store("agy", "STATUS", {"ok": True})
    assert re_eng.validate(r) is True
    ok, last_hash = re_eng.verify_chain("agy")
    assert ok is True
    assert last_hash == r.compute_hash()
