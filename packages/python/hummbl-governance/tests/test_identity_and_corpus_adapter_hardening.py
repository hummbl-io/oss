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

"""Regression tests for AgentRegistry and CorpusAdapter hardening."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from hummbl_governance.corpus_adapter import CorpusAdapter
from hummbl_governance.identity import AgentRegistry, TrustTier


def test_identity_rejects_case_insensitive_alias_cycles_and_bad_inputs() -> None:
    with pytest.raises(ValueError, match="Invalid trust tier"):
        TrustTier.from_str(123)  # type: ignore[arg-type]

    reg = AgentRegistry()
    with pytest.raises(ValueError, match="non-empty"):
        reg.register_agent("   ")
    with pytest.raises(ValueError, match="itself"):
        reg.add_alias("Alice", "alice")

    reg.add_alias("A", "b")
    with pytest.raises(ValueError, match="cycle"):
        reg.add_alias("B", "a")

    assert reg.canonicalize(None) == ""  # type: ignore[arg-type]
    assert reg.is_valid_sender(None) is False  # type: ignore[arg-type]


def test_corpus_adapter_flush_retains_falsy_ingested_entries_and_fsyncs(
    tmp_path: Path,
) -> None:
    adapter = CorpusAdapter(state_dir=tmp_path)
    queue_dir = tmp_path / "corpus_queue"
    queue_dir.mkdir(parents=True)
    queue_file = queue_dir / "pending.jsonl"
    queue_file.write_text(
        json.dumps({"kernel_output": {"id": 1}})
        + "\n"
        + json.dumps({"kernel_output": {"id": 2}})
        + "\n"
        + '["not-a-dict"]\n',
        encoding="utf-8",
    )

    ingestor = MagicMock()
    ingestor.ingest_kernel_output.side_effect = ["pkt-1", None]
    adapter._ingestor = ingestor

    with patch("hummbl_governance.corpus_adapter.os.fsync") as mock_fsync:
        ingested = adapter.flush_queue()
        assert mock_fsync.call_count == 1

    assert ingested == ["pkt-1"]
    remaining = queue_file.read_text(encoding="utf-8").splitlines()
    assert len(remaining) == 2
    assert json.loads(remaining[0])["kernel_output"]["id"] == 2
    assert remaining[1] == '["not-a-dict"]'
