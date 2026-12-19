"""Durability and fail-closed regression tests for ContestationHandler (P54)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from hummbl_governance.contestation_handler import (
    ContestationError,
    ContestationHandler,
)


def test_submit_persist_failure_does_not_publish_in_memory(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key")
    handler = ContestationHandler(storage_path=tmp_path / "contestations.jsonl")

    with patch("builtins.open", side_effect=OSError("disk full")):
        with pytest.raises(ContestationError, match="store write failed"):
            handler.submit(
                original_gate_id="gate-1",
                data_subject_id="subj-1",
                grounds="automated error",
            )

    assert handler.list_open() == []
    assert handler.list_by_subject("subj-1") == []


def test_begin_review_and_resolve_persist_failure_preserve_prior_state(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key")
    handler = ContestationHandler(storage_path=tmp_path / "contestations.jsonl")
    rec = handler.submit(
        original_gate_id="gate-1",
        data_subject_id="subj-1",
        grounds="automated error",
    )

    with patch("hummbl_governance.contestation_handler.os.fsync", side_effect=OSError("io err")):
        with pytest.raises(ContestationError, match="store write failed"):
            handler.begin_review(rec.contestation_id, reviewer_id="reviewer-1")

    assert handler.get(rec.contestation_id).status == "open"
    assert handler.get(rec.contestation_id).resolver_id is None

    with patch("hummbl_governance.contestation_handler.os.fsync", side_effect=OSError("io err")):
        with pytest.raises(ContestationError, match="store write failed"):
            handler.resolve(rec.contestation_id, outcome="overturned", resolver_id="reviewer-1")

    assert handler.get(rec.contestation_id).status == "open"
    assert handler.get(rec.contestation_id).outcome is None


def test_begin_review_and_resolve_reject_blank_actor_ids(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key")
    handler = ContestationHandler(storage_path=tmp_path / "contestations.jsonl")
    rec = handler.submit(
        original_gate_id="gate-1",
        data_subject_id="subj-1",
        grounds="automated error",
    )

    for bad in ("", "   ", None):
        with pytest.raises(ValueError, match="reviewer_id"):
            handler.begin_review(rec.contestation_id, reviewer_id=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="resolver_id"):
            handler.resolve(rec.contestation_id, outcome="upheld", resolver_id=bad)  # type: ignore[arg-type]


def test_load_store_skips_non_object_json_lines(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key")
    store = tmp_path / "contestations.jsonl"
    store.write_text('[]\nnull\n"bad"\n123\n{corrupt\n', encoding="utf-8")
    handler = ContestationHandler(storage_path=store)
    assert handler.list_open() == []
