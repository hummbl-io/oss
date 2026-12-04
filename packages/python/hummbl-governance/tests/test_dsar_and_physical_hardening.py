# Copyright 2024-2026 HUMMBL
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

"""Regression tests for DSARHandler and PhysicalGovernor hardening."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from hummbl_governance.dsar_handler import DSARHandler
from hummbl_governance.physical_governor import (
    KinematicGovernor,
    PhysicalSafetyMode,
    pHRISafetyMonitor,
)


def test_dsar_load_store_skips_non_dict_jsonl_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key-32-bytes-minimum!")
    store = tmp_path / "dsar.jsonl"
    store.write_text('[]\n"string"\n123\n{corrupt\n', encoding="utf-8")
    handler = DSARHandler(storage_path=store)
    assert handler.list_overdue() == []


def test_dsar_compile_response_fsyncs_and_ignores_non_dict_grep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key-32-bytes-minimum!")
    store = tmp_path / "dsar.jsonl"
    gate = tmp_path / "gate.jsonl"
    gate.write_text(
        '["sub-1"]\n'
        '{"data_subject_id": "sub-1", "action": "allow"}\n'
        '{"data_subject_id": "sub-2", "action": "deny"}\n',
        encoding="utf-8",
    )
    handler = DSARHandler(storage_path=store, gate_store_path=gate)
    rec = handler.receive("sub-1", "req-1")
    out = tmp_path / "resp.json"
    with patch("hummbl_governance.dsar_handler.os.fsync") as mock_fsync:
        handler.compile_response(rec.dsar_id, out)
        assert mock_fsync.call_count >= 2
    payload = json.loads(out.read_text(encoding="utf-8"))
    gate_entries = [s["entries"] for s in payload["records"] if s["source"] == "gate_receipts"][0]
    assert len(gate_entries) == 1
    assert gate_entries[0]["data_subject_id"] == "sub-1"


def test_physical_governor_handles_overflow_int_without_crash():
    with pytest.raises(ValueError, match="non-negative finite"):
        KinematicGovernor(max_velocity=10**400)
    gov = KinematicGovernor()
    res = gov.check_motion(velocity=10**400)
    assert res["allowed"] is False

    mon = pHRISafetyMonitor()
    safety = mon.check_safety(distance=10**400)
    assert safety["mode"] == PhysicalSafetyMode.EMERGENCY


def test_phri_rejects_critical_distance_greater_than_min_distance():
    with pytest.raises(ValueError, match="critical_distance"):
        pHRISafetyMonitor(min_distance=0.2, critical_distance=0.5)


def test_dsar_grep_matches_tuple_data_and_json_escaped_subject_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key-32-bytes-minimum!")
    store = tmp_path / "dsar.jsonl"
    gate = tmp_path / "gate.jsonl"
    escaped_id = 'subj-"q"'
    gate.write_text(
        json.dumps({"data_subject_id": escaped_id, "k": "top"})
        + "\n"
        + json.dumps({"tuple_data": {"data_subject_id": escaped_id}, "k": "tuple"})
        + "\n"
        + json.dumps({"details": {"data_subject_id": escaped_id}, "k": "details"})
        + "\n"
        + json.dumps({"data_subject_id": "other", "note": escaped_id})
        + "\n",
        encoding="utf-8",
    )
    handler = DSARHandler(storage_path=store, gate_store_path=gate)
    hits = handler._grep_jsonl(gate, escaped_id)
    assert [h["k"] for h in hits] == ["top", "tuple", "details"]
