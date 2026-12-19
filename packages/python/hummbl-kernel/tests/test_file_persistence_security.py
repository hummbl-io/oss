"""Security and durability regression tests for AuditTrailPersistence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

from hummbl_kernel.audit.file_persistence import AuditTrailPersistence


def test_blocks_path_traversal_on_save_and_load(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(
        base_dir=str(store_dir), signing_key="secret-key"
    )
    outside = tmp_path / "outside.json"
    outside.write_text(
        '{"audit_trail_id": "outside", "signature": "x"}', encoding="utf-8"
    )

    bad_ids = (
        "../outside",
        "..\\outside",
        "/abs/evil",
        "a/b",
        "a\\b",
        ".hidden",
        "-flag",
    )
    for bad_id in bad_ids:
        payload = {"audit_trail_id": bad_id, "mission_id": "m1"}
        assert persistence.save_audit_trail(payload) is False
        assert persistence.load_audit_trail(bad_id) is None


def test_save_audit_trail_uses_fsync_and_utf8_atomic_replace(
    tmp_path: Path,
) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(
        base_dir=str(store_dir), signing_key="secret-key"
    )
    trail = {
        "audit_trail_id": "trail_1",
        "mission_id": "m-1",
        "note": "unicode-\u00e9",
    }

    with patch("os.fsync") as mock_fsync:
        assert persistence.save_audit_trail(trail) is True
    assert mock_fsync.call_count == (1 if os.name == "nt" else 2)

    saved = json.loads((store_dir / "trail_1.json").read_text(encoding="utf-8"))
    assert saved["note"] == "unicode-\u00e9"
    loaded = persistence.load_audit_trail("trail_1")
    assert loaded is not None
    assert loaded["note"] == "unicode-\u00e9"


def test_save_fsyncs_parent_directory(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(
        base_dir=str(store_dir), signing_key="secret-key"
    )
    trail = {"audit_trail_id": "trail_dir", "mission_id": "m-1"}

    with patch.object(persistence, "_fsync_directory", return_value=True) as sync_dir:
        assert persistence.save_audit_trail(trail) is True
    sync_dir.assert_called_once_with(store_dir)


def test_fsync_directory_uses_os_fsync(tmp_path: Path) -> None:
    persistence = AuditTrailPersistence(
        base_dir=str(tmp_path / "trails"), signing_key="secret-key"
    )
    with patch("hummbl_kernel.audit.file_persistence.os.name", "posix"), patch(
        "hummbl_kernel.audit.file_persistence.os.open", return_value=123
    ) as mock_open, patch(
        "hummbl_kernel.audit.file_persistence.os.close"
    ) as mock_close, patch(
        "hummbl_kernel.audit.file_persistence.os.fsync"
    ) as mock_fsync:
        assert persistence._fsync_directory(tmp_path) is True

    mock_open.assert_called_once_with(
        tmp_path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    )
    mock_fsync.assert_called_once_with(123)
    mock_close.assert_called_once_with(123)


def test_load_rejects_signed_trail_with_mismatched_id(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(
        base_dir=str(store_dir), signing_key="secret-key"
    )
    trail = {"audit_trail_id": "original", "mission_id": "m-1"}
    assert persistence.save_audit_trail(trail) is True

    source = store_dir / "original.json"
    (store_dir / "other.json").write_text(
        source.read_text(encoding="utf-8"), encoding="utf-8"
    )

    assert persistence.load_audit_trail("other") is None
    assert persistence.load_audit_trail("original") is not None


def test_verify_signature_handles_non_ascii_and_non_string(
    tmp_path: Path,
) -> None:
    persistence = AuditTrailPersistence(
        base_dir=str(tmp_path / "trails"), signing_key="secret-key"
    )
    assert (
        persistence._verify_signature(
            {"audit_trail_id": "a", "signature": "\u00e9-bad"}
        )
        is False
    )
    assert (
        persistence._verify_signature({"audit_trail_id": "a", "signature": None})
        is False
    )
    assert (
        persistence._verify_signature({"audit_trail_id": "a", "signature": 123})
        is False
    )


def test_verify_signature_rejects_lone_surrogates_without_raising(
    tmp_path: Path,
) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(
        base_dir=str(store_dir), signing_key="secret-key"
    )
    for index, signature in enumerate(("\ud800", "\udd00")):
        trail = {"audit_trail_id": f"sig_{index}", "signature": signature}
        assert persistence._verify_signature(trail) is False
        (store_dir / f"sig_{index}.json").write_text(
            json.dumps(trail), encoding="utf-8"
        )
        assert persistence.load_audit_trail(f"sig_{index}") is None


def test_save_deeply_nested_payload_fails_gracefully(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(
        base_dir=str(store_dir), signing_key="secret-key"
    )
    payload: dict = {"audit_trail_id": "deep"}
    for _ in range(1500):
        payload = {"n": payload}
    payload["audit_trail_id"] = "deep"

    assert persistence.save_audit_trail(payload) is False
    assert list(store_dir.iterdir()) == []


def test_unparsable_nesting_is_skipped_not_raised(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(
        base_dir=str(store_dir), signing_key="secret-key"
    )
    (store_dir / "deep.json").write_text("{}", encoding="utf-8")

    with patch(
        "hummbl_kernel.audit.file_persistence.json.load",
        side_effect=RecursionError,
    ):
        assert persistence.load_audit_trail("deep") is None
        assert persistence.list_audit_trails() == []
        stats = persistence.get_audit_trail_stats()

    assert stats["total_audit_trails"] == 1
    assert stats["mission_counts"] == {}


def test_handles_non_dict_json_files_in_store(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(
        base_dir=str(store_dir), signing_key="secret-key"
    )
    (store_dir / "bad.json").write_text("[1, 2, 3]", encoding="utf-8")

    assert persistence.load_audit_trail("bad") is None
    assert persistence.list_audit_trails() == []
    stats = persistence.get_audit_trail_stats()
    assert stats["total_audit_trails"] == 1
    assert stats["mission_counts"] == {}
