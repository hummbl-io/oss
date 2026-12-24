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

"""Tests for hummbl_governance.dsar_handler (P55 DSARHandler)."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from hummbl_governance.dsar_handler import DSARHandler

@pytest.fixture
def store_dir(tmp_path):
    return tmp_path

@pytest.fixture
def mock_gate_store(store_dir):
    gate_file = store_dir / "gates.jsonl"
    with open(gate_file, "w") as f:
        f.write('{"gate_id": "g1", "data_subject_id": "subj-1", "status": "approved"}\n')
        f.write('{"gate_id": "g2", "data_subject_id": "subj-2", "status": "denied"}\n')
    return gate_file

@pytest.fixture
def mock_contestation_store(store_dir):
    c_file = store_dir / "contestations.jsonl"
    with open(c_file, "w") as f:
        f.write('{"contestation_id": "c1", "data_subject_id": "subj-1"}\n')
    return c_file

@pytest.fixture
def handler(store_dir, mock_gate_store, mock_contestation_store):
    store_file = store_dir / "dsars.jsonl"
    return DSARHandler(
        storage_path=store_file,
        gate_store_path=mock_gate_store,
        contestation_store_path=mock_contestation_store,
    )

def test_receive_creates_received_record(handler):
    record = handler.receive("subj-1", "ref-1")
    assert record.status == "received"
    assert record.data_subject_id == "subj-1"
    assert record.requester_ref == "ref-1"

def test_receive_sets_30_day_deadline(handler):
    record = handler.receive("subj-1", "ref")
    sub = datetime.strptime(record.timestamp_received, "%Y-%m-%dT%H:%M:%SZ")
    dead = datetime.strptime(record.deadline_iso, "%Y-%m-%dT%H:%M:%SZ")
    assert (dead - sub).days == 30

def test_compile_response_writes_json_file(handler, store_dir):
    record = handler.receive("subj-1", "ref")
    out_file = store_dir / "response.json"
    
    updated = handler.compile_response(record.dsar_id, out_file)
    assert updated.status == "in_review"
    assert out_file.exists()
    
    with open(out_file) as f:
        data = json.load(f)
    assert data["dsar_id"] == record.dsar_id

def test_compile_response_searches_gate_store(handler, store_dir):
    record = handler.receive("subj-1", "ref")
    out_file = store_dir / "resp.json"
    handler.compile_response(record.dsar_id, out_file)
    
    with open(out_file) as f:
        data = json.load(f)
        
    records = {r["source"]: r["entries"] for r in data["records"]}
    assert len(records["gate_receipts"]) == 1
    assert records["gate_receipts"][0]["gate_id"] == "g1"

def test_compile_response_searches_contestation_store(handler, store_dir):
    record = handler.receive("subj-1", "ref")
    out_file = store_dir / "resp.json"
    handler.compile_response(record.dsar_id, out_file)
    
    with open(out_file) as f:
        data = json.load(f)
        
    records = {r["source"]: r["entries"] for r in data["records"]}
    assert len(records["contestation_records"]) == 1
    assert records["contestation_records"][0]["contestation_id"] == "c1"

def test_compile_response_art15_structure(handler, store_dir):
    record = handler.receive("subj-1", "ref")
    out_file = store_dir / "resp.json"
    handler.compile_response(record.dsar_id, out_file)
    
    with open(out_file) as f:
        data = json.load(f)
        
    assert "art15_disclosure" in data
    assert "confirmation_of_processing" in data["art15_disclosure"]
    assert "purposes" in data["art15_disclosure"]
    assert "categories" in data["art15_disclosure"]
    assert "recipients" in data["art15_disclosure"]

def test_extend_adds_60_days(handler):
    record = handler.receive("s", "r")
    updated = handler.extend(record.dsar_id, "Complex request")
    
    sub = datetime.strptime(updated.timestamp_received, "%Y-%m-%dT%H:%M:%SZ")
    dead = datetime.strptime(updated.deadline_iso, "%Y-%m-%dT%H:%M:%SZ")
    assert (dead - sub).days == 90
    assert updated.extended is True

def test_extend_only_once_allowed(handler):
    record = handler.receive("s", "r")
    handler.extend(record.dsar_id, "Reason 1")
    with pytest.raises(ValueError, match="already extended"):
        handler.extend(record.dsar_id, "Reason 2")

def test_close_complete_sets_status(handler):
    record = handler.receive("s", "r")
    updated = handler.close(record.dsar_id, "complete")
    assert updated.status == "complete"
    assert updated.timestamp_completed is not None

def test_close_refused_sets_status(handler):
    record = handler.receive("s", "r")
    updated = handler.close(record.dsar_id, "refused")
    assert updated.status == "refused"

def test_list_overdue_returns_past_deadline(handler):
    record = handler.receive("s", "r")
    record.deadline_iso = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    
    overdue = handler.list_overdue()
    assert len(overdue) == 1

def test_list_overdue_excludes_complete(handler):
    record = handler.receive("s", "r")
    record.deadline_iso = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    handler.close(record.dsar_id, "complete")
    
    assert len(handler.list_overdue()) == 0

def test_generate_ai_act_notice_contains_dsar_id(handler):
    record = handler.receive("s", "r")
    notice = handler.generate_ai_act_notice(record.dsar_id)
    assert record.dsar_id in notice

def test_generate_ai_act_notice_mentions_ai_act(handler):
    record = handler.receive("s", "r")
    notice = handler.generate_ai_act_notice(record.dsar_id)
    assert "AI Act" in notice

def test_boundary_note_in_compiled_response(handler, store_dir):
    record = handler.receive("s", "r")
    out_file = store_dir / "resp.json"
    handler.compile_response(record.dsar_id, out_file)
    
    with open(out_file) as f:
        data = json.load(f)
    assert "boundary_note" in data
    assert "HUMMBL is not a supervisory authority" in data["boundary_note"]

def test_get_unknown_dsar_raises(handler):
    with pytest.raises(KeyError):
        handler.get("unknown")

def test_store_survives_reload(handler, store_dir):
    record = handler.receive("s", "r")
    handler.close(record.dsar_id, "complete")
    
    store_file = store_dir / "dsars.jsonl"
    handler2 = DSARHandler(storage_path=store_file)
    reloaded = handler2.get(record.dsar_id)
    assert reloaded.status == "complete"


def test_compile_response_prevents_cross_subject_prose_leak_and_handles_json_escapes(store_dir):
    gate_file = store_dir / "gate_exact.jsonl"
    # Entry 1 belongs to subj-2, whose notes literally quote subj-1's JSON fragment
    other_subject_with_prose = {
        "gate_id": "g-other",
        "data_subject_id": "subj-2",
        "notes": 'Discussed {"data_subject_id": "subj-1"} in review',
    }
    # Entry 2 belongs to subj-1 with unusual JSON whitespace around colon
    target_with_spaces = '{"gate_id": "g-target", "data_subject_id" : "subj-1"}'
    # Entry 3 belongs to a subject whose ID contains a quote (JSON-escaped)
    quoted_id = 'subj-"quoted"'
    quoted_entry = {"gate_id": "g-quoted", "tuple_data": {"data_subject_id": quoted_id}}

    gate_file.write_text(
        json.dumps(other_subject_with_prose) + "\n"
        + target_with_spaces + "\n"
        + json.dumps(quoted_entry) + "\n",
        encoding="utf-8",
    )

    h = DSARHandler(storage_path=store_dir / "dsars_exact.jsonl", gate_store_path=gate_file)
    r1 = h.receive("subj-1", "ref-1")
    out1 = store_dir / "resp1.json"
    h.compile_response(r1.dsar_id, out1)
    records1 = json.loads(out1.read_text(encoding="utf-8"))["records"]
    entries1 = {r["source"]: r["entries"] for r in records1}["gate_receipts"]
    assert [e["gate_id"] for e in entries1] == ["g-target"]

    r2 = h.receive(quoted_id, "ref-2")
    out2 = store_dir / "resp2.json"
    h.compile_response(r2.dsar_id, out2)
    records2 = json.loads(out2.read_text(encoding="utf-8"))["records"]
    entries2 = {r["source"]: r["entries"] for r in records2}["gate_receipts"]
    assert [e["gate_id"] for e in entries2] == ["g-quoted"]


def test_compile_response_isolates_invalid_utf8_line_and_redacts_internal_paths(store_dir):
    gate_file = store_dir / "gate_corrupt.jsonl"
    valid_line = json.dumps({"gate_id": "g-valid-1", "data_subject_id": "subj-1"}).encode("utf-8")
    corrupt_line = b'\xff\xfe{"gate_id": "g-corrupt", "data_subject_id": "subj-1"}'
    gate_file.write_bytes(valid_line + b"\n" + corrupt_line + b"\n")

    h = DSARHandler(storage_path=store_dir / "dsars_corrupt.jsonl", gate_store_path=gate_file)
    rec = h.receive("subj-1", "ref-corrupt")
    out = store_dir / "resp_corrupt.json"
    h.compile_response(rec.dsar_id, out)

    raw_export = out.read_text(encoding="utf-8")
    payload = json.loads(raw_export)
    entries = {r["source"]: r["entries"] for r in payload["records"]}["gate_receipts"]
    # Valid line 1 must be recovered even though line 2 has invalid UTF-8 bytes
    assert [e["gate_id"] for e in entries] == ["g-valid-1"]
    assert payload["coverage_complete"] is False
    assert payload["incomplete_sources"] == [
        {"source": "gate_receipts", "line": 2, "reason": "encoding_error"}
    ]
    # Requester export must not leak absolute filesystem paths or OS details
    assert str(gate_file) not in raw_export
    assert str(store_dir) not in raw_export


def test_compile_response_flags_configured_but_missing_store(store_dir, mock_gate_store):
    missing_contestation = store_dir / "does_not_exist.jsonl"
    h = DSARHandler(
        storage_path=store_dir / "dsars_missing.jsonl",
        gate_store_path=mock_gate_store,
        contestation_store_path=missing_contestation,
    )
    rec = h.receive("subj-1", "ref-missing")
    out = store_dir / "resp_missing.json"
    h.compile_response(rec.dsar_id, out)

    raw_export = out.read_text(encoding="utf-8")
    payload = json.loads(raw_export)
    assert payload["coverage_complete"] is False
    assert payload["incomplete_sources"] == [
        {"source": "contestation_records", "line": None, "reason": "source_unavailable"}
    ]
    assert str(missing_contestation) not in raw_export
