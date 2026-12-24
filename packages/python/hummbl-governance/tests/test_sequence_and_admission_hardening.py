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

"""Regression tests for SequenceEngine and admission_control hardening."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from hummbl_governance.kernel.admission_control import validate_gateway_emitted_fields
from hummbl_governance.kernel.invariants import KernelPanic
from hummbl_governance.kernel.sequence_engine import SequenceEngine


@pytest.mark.parametrize("bad_json", ['[]', '{"agy": "bad"}', '{"agy": true}', '{"agy": -1}'])
def test_sequence_engine_panics_on_malformed_counters_file(
    tmp_path: Path, bad_json: str
) -> None:
    (tmp_path / "sequence_counters.json").write_text(bad_json, encoding="utf-8")
    with pytest.raises(KernelPanic):
        SequenceEngine(tmp_path)


def test_sequence_engine_next_fsyncs_and_validate_rejects_bool_and_float(
    tmp_path: Path,
) -> None:
    engine = SequenceEngine(tmp_path)
    with patch("hummbl_governance.kernel.sequence_engine.os.fsync") as mock_fsync:
        assert engine.next("agy") == 1
        assert mock_fsync.call_count == 1
    assert engine.validate("agy", True) is False
    assert engine.validate("agy", float("inf")) is False  # type: ignore[arg-type]
    assert engine.validate("agy", 2) is True


def test_sequence_engine_check_continuity_detects_duplicates_and_bounds_huge_gaps(
    tmp_path: Path,
) -> None:
    engine = SequenceEngine(tmp_path)
    dup_report = engine.check_continuity("agy", [{"sequence_id": 1}, {"sequence_id": 1}])
    assert dup_report["continuous"] is False
    assert dup_report["duplicates"] == [1]

    huge_gap = engine.check_continuity(
        "agy", [{"sequence_id": 1}, {"sequence_id": 10_000_000_000}]
    )
    assert huge_gap["continuous"] is False
    assert huge_gap["gaps"] == [(2, 10_000_000_000)]


def test_admission_control_gateway_fields_handles_non_dict_proposal() -> None:
    violations = validate_gateway_emitted_fields("not-a-dict", is_proposer=True)  # type: ignore[arg-type]
    assert violations == ["proposal must be a dict"]


def _worker_allocate_sequences(state_dir: str, agent_id: str, count: int) -> list[int]:
    engine = SequenceEngine(Path(state_dir))
    return [engine.next(agent_id) for _ in range(count)]


def test_sequence_engine_multiprocess_strictly_unique_monotonic(tmp_path: Path) -> None:
    """FW-OSS-SEQPYPI-01: 4 concurrent processes must allocate strictly unique IDs 1..100."""
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(_worker_allocate_sequences, str(tmp_path), "agy", 25)
            for _ in range(4)
        ]
        all_ids = [seq for fut in futures for seq in fut.result(timeout=30)]

    assert len(all_ids) == 100
    assert sorted(all_ids) == list(range(1, 101))


def test_sequence_engine_reconstruct_and_continuity_filter_by_agent_id(tmp_path: Path) -> None:
    engine = SequenceEngine(tmp_path)
    mixed = [
        {"agent_id": "agy", "sequence_id": 1},
        {"agent_id": "codex", "sequence_id": 1},
        {"agent_id": "codex", "sequence_id": 99},
        {"agent_id": "agy", "sequence_id": 2},
    ]
    reconstructed = engine.reconstruct("agy", mixed)
    assert [r["sequence_id"] for r in reconstructed] == [1, 2]
    report = engine.check_continuity("agy", mixed)
    assert report["continuous"] is True
    assert report["total"] == 2
    assert report["duplicates"] == []
    assert report["gaps"] == []
