"""Hardening regression tests for AuditLog retention, HMAC, prefix, and async index."""

from __future__ import annotations

import gzip
import hmac
from hashlib import sha256
from pathlib import Path

import pytest

from hummbl_governance._types import AuditEntry
from hummbl_governance.audit_log import (
    E_AUDIT_IMMUTABLE,
    E_AUDIT_SIGNATURE_INVALID,
    AuditLog,
)


def test_file_prefix_blocks_path_traversal(tmp_path: Path) -> None:
    for bad in ("../escape", "a/b", "a\\b", ".hidden", "-flag", ""):
        with pytest.raises(ValueError, match="Invalid file_prefix"):
            AuditLog(base_dir=tmp_path, file_prefix=bad)


def test_enforce_retention_handles_hyphenated_prefix_and_gz_files(tmp_path: Path) -> None:
    log = AuditLog(
        base_dir=tmp_path,
        retention_days=30,
        file_prefix="my-service-audit",
        require_signature=False,
    )
    old_plain = tmp_path / "my-service-audit-2020-01-01.jsonl"
    old_plain.write_text("", encoding="utf-8")
    old_gz = tmp_path / "my-service-audit-2020-01-02.jsonl.gz"
    with gzip.open(old_gz, "wt", encoding="utf-8") as fh:
        fh.write("")
    fresh = tmp_path / "my-service-audit-2099-01-01.jsonl"
    fresh.write_text("", encoding="utf-8")

    deleted = log.enforce_retention()
    assert deleted == 2
    assert not old_plain.exists()
    assert not old_gz.exists()
    assert fresh.exists()


def test_non_ascii_signature_rejected_cleanly_without_type_error(tmp_path: Path) -> None:
    log = AuditLog(base_dir=tmp_path, hmac_key=b"test-secret")
    ok, err = log.append(
        intent_id="i1",
        task_id="t1",
        tuple_type="SYSTEM",
        tuple_data={"k": "v"},
        signature="\u00e9-non-ascii",
    )
    assert ok is False
    assert err == E_AUDIT_SIGNATURE_INVALID

    entry = AuditEntry(
        timestamp="2026-12-04T00:00:00Z",
        entry_id="e1",
        intent_id="i1",
        task_id="t1",
        tuple_type="SYSTEM",
        tuple_data={"k": "v"},
        signature="\u00e9-non-ascii",
    )
    assert log.verify_entry(entry) is False


def test_async_flush_updates_entry_index(tmp_path: Path) -> None:
    log = AuditLog(base_dir=tmp_path, enable_async=True, require_signature=False)
    # Prime the lazy index before appending
    assert log.query_by_entry_id("nonexistent") is None

    ok, err = log.append(
        intent_id="i1",
        task_id="t1",
        tuple_type="SYSTEM",
        tuple_data={"k": "v"},
    )
    assert ok is True and err is None
    log.close()

    entries = list(log.query_by_intent("i1"))
    assert len(entries) == 1
    assert log.query_by_entry_id(entries[0].entry_id) is not None


def test_auto_sign_persists_verifiable_entry_across_restart(tmp_path: Path) -> None:
    key = b"audit-log-hmac-key-32-bytes-long"
    with AuditLog(base_dir=tmp_path, hmac_key=key) as log:
        assert log.has_hmac_key is True
        ok, err = log.append(
            intent_id="intent-auto",
            task_id="task-1",
            tuple_type="EVIDENCE",
            tuple_data={"event_type": "test.auto"},
            auto_sign=True,
        )
        assert ok is True
        assert err is None

    # Reload in a fresh AuditLog instance (simulating process restart)
    with AuditLog(base_dir=tmp_path, hmac_key=key) as reloaded:
        entries = list(reloaded.query_by_intent("intent-auto"))
        assert len(entries) == 1
        assert reloaded.verify_entry(entries[0]) is True


def test_auto_sign_without_hmac_key_fails_closed(tmp_path: Path) -> None:
    with AuditLog(base_dir=tmp_path) as log:
        assert log.has_hmac_key is False
        ok, err = log.append(
            intent_id="intent-nokey",
            task_id="task-1",
            tuple_type="EVIDENCE",
            tuple_data={"event_type": "test.nokey"},
            auto_sign=True,
        )
        assert ok is False
        assert err == E_AUDIT_IMMUTABLE


def test_presigned_entry_with_explicit_id_and_timestamp_accepted(tmp_path: Path) -> None:
    key = b"presign-key-32-bytes-long-000000"
    entry = AuditEntry(
        timestamp="2026-12-28T20:00:00Z",
        entry_id="custom-entry-001",
        intent_id="intent-pre",
        task_id="task-pre",
        tuple_type="CONTRACT",
        tuple_data={"scope": "test"},
    )
    sig = hmac.new(key, AuditLog.canonical_bytes(entry), sha256).hexdigest()

    with AuditLog(base_dir=tmp_path, hmac_key=key) as log:
        ok, err = log.append(
            intent_id=entry.intent_id,
            task_id=entry.task_id,
            tuple_type=entry.tuple_type,
            tuple_data=entry.tuple_data,
            signature=sig,
            entry_id=entry.entry_id,
            timestamp=entry.timestamp,
        )
        assert ok is True
        assert err is None
        saved = log.query_by_entry_id("custom-entry-001")
        assert saved is not None
        assert log.verify_entry(saved) is True
