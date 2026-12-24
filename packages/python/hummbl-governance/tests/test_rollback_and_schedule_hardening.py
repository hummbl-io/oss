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

"""Regression tests for kernel rollback (K9) and ScheduleEngine hardening."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from hummbl_governance.kernel.rollback import validate_reversibility
from hummbl_governance.kernel.schedule_engine import ScheduleEngine


@pytest.mark.parametrize(
    "bad_decl",
    [
        "not-a-dict",
        {},
        {"reversibility": ""},
        {"reversibility": "unknown"},
        {
            "reversibility": "irreversible",
            "irreversibility_acceptance": {"risk_description": "   ", "acceptor_id": "op"},
        },
        {
            "reversibility": "irreversible",
            "irreversibility_acceptance": {"risk_description": "ok", "acceptor_id": "   "},
        },
    ],
)
def test_validate_reversibility_fails_closed_on_missing_unknown_or_blank_fields(
    bad_decl,
) -> None:
    with pytest.raises(ValueError, match="Rollback declaration rejected"):
        validate_reversibility(bad_decl)


def test_schedule_engine_atomic_fsync_non_dict_load_and_bool_success(
    tmp_path: Path,
) -> None:
    (tmp_path / "loop_schedules.jsonl").write_text(
        '["not-a-dict"]\n{corrupt\n', encoding="utf-8"
    )
    engine = ScheduleEngine(tmp_path)
    assert engine.list_schedules() == []

    with patch("hummbl_governance.kernel.schedule_engine.os.fsync") as mock_fsync:
        sid = engine.register("reviewer", "DAILY")
        assert mock_fsync.call_count == 1

    with pytest.raises(TypeError, match="success must be a bool"):
        engine.record_run(sid, "false")  # type: ignore[arg-type]

    with patch("hummbl_governance.kernel.schedule_engine.os.fsync") as mock_fsync:
        sched = engine.record_run(sid, True)
        assert mock_fsync.call_count == 1
    assert sched.total_runs == 1
    assert sched.total_success == 1
