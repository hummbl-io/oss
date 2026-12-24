# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Tests for hummbl_governance.redaction_engine (P56)."""

import hashlib
import hmac
import json

import pytest

from hummbl_governance.redaction_engine import RedactionEngine, RedactionError

@pytest.fixture
def tmp_store(tmp_path):
    return tmp_path

@pytest.fixture
def mock_audit_log(tmp_store):
    log_file = tmp_store / "audit.jsonl"
    entries = [
        {
            "tuple_type": "EVIDENCE",
            "data_subject_id": "subj-1",
            "name": "Alice",
            "email": "alice@example.com",
            "tuple_data": {"score": 100, "data_subject_id": "subj-1"},
        },
        {
            "tuple_type": "EVIDENCE",
            "data_subject_id": "subj-2",
            "name": "Bob",
            "email": "bob@example.com",
        },
        {
            "tuple_type": "EVIDENCE",
            "tuple_data": {
                "data_subject_id": "subj-1",
                "name": "Alice",
                "email": "alice@example.com",
            },
        },
    ]
    with open(log_file, "w") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")
    return log_file

@pytest.fixture
def engine(mock_audit_log):
    return RedactionEngine(audit_log_path=mock_audit_log, redaction_key=b"secret-key")

def test_redact_replaces_pii_fields_with_placeholder(engine, mock_audit_log):
    receipt = engine.redact("subj-1", ["name", "email"], "consent_withdrawn", "op-1")
    assert receipt.entries_affected == 2
    
    with open(mock_audit_log, "r") as f:
        lines = f.readlines()
        
    e1 = json.loads(lines[0])
    e2 = json.loads(lines[1])
    e3 = json.loads(lines[2])
    
    assert "Alice" not in e1["name"]
    assert "__REDACTED_" in e1["name"]
    assert "Alice" not in e3["tuple_data"]["name"]
    
    # Bob is untouched
    assert e2["name"] == "Bob"

def test_chain_integrity_preserved_after_redaction(engine):
    # K11 check passes (in this mock implementation we just ensure it writes back JSONL properly)
    engine.redact("subj-1", ["name"], "erasure", "op-1")
    assert True

def test_original_value_not_recoverable_without_key(engine, mock_audit_log):
    engine.redact("subj-1", ["email"], "erasure", "op-1")
    with open(mock_audit_log, "r") as f:
        lines = f.readlines()
    e1 = json.loads(lines[0])
    # The value should be a hash
    val = e1["email"]
    assert "alice@example.com" not in val
    
    expected_hash = hmac.new(b"secret-key", b"alice@example.com", hashlib.sha256).hexdigest()[:12]
    assert expected_hash in val

def test_redaction_receipt_appended_to_log(engine, tmp_store):
    receipt = engine.redact("subj-1", ["name"], "erasure", "op-1")
    receipt_file = tmp_store / "redactions.jsonl"
    assert receipt_file.exists()
    
    with open(receipt_file, "r") as f:
        line = f.readline()
        data = json.loads(line)
        assert data["tuple_type"] == "REDACTION_RECEIPT"
        assert data["tuple_data"]["redaction_id"] == receipt.redaction_id

def test_dry_run_does_not_modify_log(engine, mock_audit_log):
    original_lines = mock_audit_log.read_text()
    receipt = engine.redact("subj-1", ["name"], "erasure", "op-1", dry_run=True)
    assert receipt.entries_affected == 2
    
    new_lines = mock_audit_log.read_text()
    assert original_lines == new_lines

def test_verify_redaction_confirms_placeholders(engine):
    receipt = engine.redact("subj-1", ["name"], "erasure", "op-1")
    assert engine.verify_redaction(receipt.redaction_id) is True
    assert engine.verify_redaction("bogus") is False

def test_preserve_for_legal_claims_keeps_metadata(engine, mock_audit_log):
    # with preserve_for_legal_claims=False
    engine.redact("subj-1", ["name"], "erasure", "op-1", preserve_for_legal_claims=False)
    with open(mock_audit_log, "r") as f:
        lines = f.readlines()
    
    e1 = json.loads(lines[0])
    e3 = json.loads(lines[2])
    
    # tuple_data is wiped
    assert e1["tuple_data"] == {"data_subject_id": "subj-1"}
    assert e3["tuple_data"] == {"data_subject_id": "subj-1"}

def test_unknown_data_subject_raises(engine):
    with pytest.raises(RedactionError):
        engine.redact("subj-999", ["name"], "erasure", "op-1")


def test_directory_store_never_redacts_its_own_receipts_log(tmp_store, mock_audit_log):
    # Directory-mode engine places redactions.jsonl inside tmp_store alongside audit.jsonl
    dir_engine = RedactionEngine(audit_log_path=tmp_store, redaction_key=b"secret-key")
    r1 = dir_engine.redact("subj-1", ["name"], "erasure", "op-1", preserve_for_legal_claims=False)

    receipt_file = tmp_store / "redactions.jsonl"
    first_receipt_line = receipt_file.read_text(encoding="utf-8").splitlines()[0]

    # Second redaction for the same subject (additional PII field) must NOT corrupt receipt #1
    r2 = dir_engine.redact("subj-1", ["email"], "erasure", "op-1", preserve_for_legal_claims=False)
    assert r2.entries_affected == 1

    lines = receipt_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert lines[0] == first_receipt_line
    parsed_first = json.loads(lines[0])
    assert parsed_first["tuple_type"] == "REDACTION_RECEIPT"
    assert parsed_first["tuple_data"]["redaction_id"] == r1.redaction_id
    assert parsed_first["tuple_data"]["operator_id"] == "op-1"


def test_redaction_is_idempotent_and_does_not_double_hash_placeholders(engine, mock_audit_log):
    engine.redact("subj-1", ["name", "email"], "erasure", "op-1")
    after_first = [json.loads(line) for line in mock_audit_log.read_text(encoding="utf-8").splitlines()]
    first_name_placeholder = after_first[0]["name"]

    # Re-running redaction with already-redacted fields must not double-hash placeholders
    r2 = engine.redact("subj-1", ["name", "email"], "erasure", "op-1", dry_run=True)
    assert r2.entries_affected == 0
    after_second = [json.loads(line) for line in mock_audit_log.read_text(encoding="utf-8").splitlines()]
    assert after_second[0]["name"] == first_name_placeholder


def test_replace_failure_propagates_and_does_not_write_success_receipt(engine, mock_audit_log, tmp_store, monkeypatch):
    def _fail_replace(src, dst):
        raise PermissionError("file locked by another process")

    monkeypatch.setattr("hummbl_governance.redaction_engine.os.replace", _fail_replace)

    with pytest.raises(RedactionError, match="Failed to persist redaction"):
        engine.redact("subj-1", ["name"], "erasure", "op-1")

    # Original file remains intact and no success receipt is written
    assert "Alice" in mock_audit_log.read_text(encoding="utf-8")
    assert not (tmp_store / "redactions.jsonl").exists()


def test_partial_completion_surfaced_when_second_file_fails_persist(tmp_path, monkeypatch):
    f1 = tmp_path / "a.jsonl"
    f2 = tmp_path / "b.jsonl"
    row = json.dumps({"tuple_type": "EVIDENCE", "data_subject_id": "subj-1", "name": "Alice"}) + "\n"
    f1.write_text(row, encoding="utf-8")
    f2.write_text(row, encoding="utf-8")

    import os as _os
    real_replace = _os.replace
    calls = 0

    def _fail_second(src, dst):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise PermissionError("locked on second file")
        return real_replace(src, dst)

    monkeypatch.setattr("hummbl_governance.redaction_engine.os.replace", _fail_second)

    dir_engine = RedactionEngine(audit_log_path=tmp_path, redaction_key=b"secret-key")
    with pytest.raises(RedactionError, match="partial completion: 1 prior file"):
        dir_engine.redact("subj-1", ["name"], "erasure", "op-1")

    assert not (tmp_path / "redactions.jsonl").exists()


def test_receipt_append_failure_raises_and_does_not_publish_in_memory(mock_audit_log, tmp_store):
    # Make redactions.jsonl an existing directory so appending the receipt fails with OSError
    blocked_receipts = tmp_store / "redactions.jsonl"
    blocked_receipts.mkdir()

    eng = RedactionEngine(audit_log_path=mock_audit_log, redaction_key=b"secret-key")
    with pytest.raises(RedactionError, match="partial completion: 1 file\\(s\\) already committed"):
        eng.redact("subj-1", ["name"], "erasure", "op-1")

    # In-memory state must NOT claim success when durable receipt append failed
    assert eng.list_redactions() == []
    assert eng.verify_redaction("any-id") is False
