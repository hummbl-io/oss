"""Security and durability regression tests for AuditTrailPersistence."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from hummbl_kernel.audit.file_persistence import AuditTrailPersistence


def test_blocks_path_traversal_on_save_and_load(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(base_dir=str(store_dir), signing_key="secret-key")
    outside = tmp_path / "outside.json"
    outside.write_text('{"audit_trail_id": "outside", "signature": "x"}', encoding="utf-8")

    for bad_id in ("../outside", "..\\outside", "/tmp/evil", "a/b", "a\\b", ".hidden", "-flag"):
        assert persistence.save_audit_trail({"audit_trail_id": bad_id, "mission_id": "m1"}) is False
        assert persistence.load_audit_trail(bad_id) is None

    # Outside file must remain untouched
    assert json.loads(outside.read_text(encoding="utf-8"))["audit_trail_id"] == "outside"


def test_save_uses_atomic_utf8_fsync(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(base_dir=str(store_dir), signing_key="secret-key")
    trail = {"audit_trail_id": "trail-001", "mission_id": "m1", "note": "caf\u00e9 \u2014 ok"}

    with patch("hummbl_kernel.audit.file_persistence.os.fsync") as mock_fsync:
        assert persistence.save_audit_trail(trail) is True
        assert mock_fsync.call_count == 1

    loaded = persistence.load_audit_trail("trail-001")
    assert loaded is not None
    assert loaded["note"] == "caf\u00e9 \u2014 ok"


def test_verify_signature_handles_non_ascii_and_non_string(tmp_path: Path) -> None:
    persistence = AuditTrailPersistence(base_dir=str(tmp_path / "trails"), signing_key="secret-key")
    assert persistence._verify_signature({"audit_trail_id": "a", "signature": "\u00e9-bad"}) is False
    assert persistence._verify_signature({"audit_trail_id": "a", "signature": None}) is False
    assert persistence._verify_signature({"audit_trail_id": "a", "signature": 123}) is False


def test_handles_non_dict_json_files_in_store(tmp_path: Path) -> None:
    store_dir = tmp_path / "trails"
    persistence = AuditTrailPersistence(base_dir=str(store_dir), signing_key="secret-key")
    (store_dir / "bad.json").write_text("[1, 2, 3]", encoding="utf-8")

    assert persistence.load_audit_trail("bad") is None
    assert persistence.list_audit_trails() == []
    stats = persistence.get_audit_trail_stats()
    assert stats["total_audit_trails"] == 1
    assert stats["mission_counts"] == {}
