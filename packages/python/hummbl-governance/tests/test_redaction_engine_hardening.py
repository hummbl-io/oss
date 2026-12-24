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

"""Regression tests for RedactionEngine atomic writes, fsync, and non-dict JSONL guards."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from hummbl_governance.redaction_engine import RedactionEngine


@pytest.mark.parametrize("bad_key", [b"", "not-bytes", None])
def test_init_rejects_empty_or_non_bytes_redaction_key(tmp_path: Path, bad_key):
    with pytest.raises(ValueError, match="redaction_key"):
        RedactionEngine(tmp_path / "audit.jsonl", bad_key)  # type: ignore[arg-type]


def test_redact_skips_non_dict_jsonl_lines_and_fsyncs_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key-32-bytes-minimum!")
    audit = tmp_path / "audit.jsonl"
    audit.write_text(
        '["sub-1", "ignore-list"]\n'
        '{"data_subject_id": "sub-1", "email": "alice@example.com"}\n',
        encoding="utf-8",
    )
    engine = RedactionEngine(audit, b"redaction-secret-key")
    with patch("hummbl_governance.redaction_engine.os.fsync") as mock_fsync:
        receipt = engine.redact(
            data_subject_id="sub-1",
            pii_fields=["email"],
            art17_ground="consent_withdrawn",
            operator_id="op-1",
        )
        assert mock_fsync.call_count == 2
    assert receipt.entries_affected == 1
    lines = audit.read_text(encoding="utf-8").splitlines()
    assert lines[0] == '["sub-1", "ignore-list"]'
    redacted = json.loads(lines[1])
    assert redacted["email"].startswith("__REDACTED_")


def test_redact_completes_across_stores_when_record_contains_nan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("HUMMBL_RECEIPT_KEY", "test-secret-key-32-bytes-minimum!")
    audit = tmp_path / "audit.jsonl"
    extra = tmp_path / "extra.jsonl"
    audit.write_text(
        '{"data_subject_id": "s1", "name": "Alice"}\n',
        encoding="utf-8",
    )
    extra.write_text(
        '{"data_subject_id": "s1", "name": "Bob", "score": NaN}\n',
        encoding="utf-8",
    )
    engine = RedactionEngine(audit, b"redaction-secret-key", additional_stores=[extra])
    receipt = engine.redact(
        data_subject_id="s1",
        pii_fields=["name"],
        art17_ground="consent_withdrawn",
        operator_id="op-1",
    )
    assert receipt.entries_affected == 2
    assert "Alice" not in audit.read_text(encoding="utf-8")
    assert "Bob" not in extra.read_text(encoding="utf-8")
    assert (tmp_path / "redactions.jsonl").is_file()
