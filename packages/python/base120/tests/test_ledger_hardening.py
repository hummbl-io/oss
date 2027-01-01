# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Regression tests for base120.ledger durability, non-dict JSONL, and cut/project guards."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from base120.ledger import Ledger
from base120.models import OperatorTuple


def test_append_calls_fsync_and_rejects_nan(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl")
    with patch("base120.ledger.os.fsync") as mock_fsync:
        ledger.append(OperatorTuple(id="P1", time="2026-12-04T00:00:00Z", state="ok", drift=0.1))
        assert mock_fsync.call_count == 1
    with pytest.raises(ValueError):
        ledger.append(
            OperatorTuple(id="P1", time="2026-12-04T00:00:01Z", state="ok", drift=float("nan"))
        )


def test_project_rejects_non_dict_jsonl_line_and_bool_n(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    path.write_text('["not", "a", "dict"]\n', encoding="utf-8")
    ledger = Ledger(path)
    with pytest.raises(ValueError, match="JSON object"):
        ledger.project()

    path.write_text('{"id":"P1","time":"t","state":"s","drift":0.1}\n', encoding="utf-8")
    for bad_n in (True, False, -1, 1.5):
        with pytest.raises(ValueError, match="non-negative integer"):
            ledger.project(n=bad_n)  # type: ignore[arg-type]


def test_project_validates_n_even_when_ledger_file_is_missing(tmp_path: Path) -> None:
    missing_ledger = Ledger(tmp_path / "does_not_exist.jsonl")
    assert missing_ledger.project() == []
    assert missing_ledger.project(n=0) == []
    for bad_n in (True, False, -1, 1.5):
        with pytest.raises(ValueError, match="non-negative integer"):
            missing_ledger.project(n=bad_n)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_drift", [float("nan"), float("inf"), float("-inf"), True, False, 10**400]
)
def test_cut_rejects_nonfinite_and_bool_max_drift(tmp_path: Path, bad_drift: object) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl")
    with pytest.raises(ValueError, match="max_drift"):
        ledger.cut(bad_drift)  # type: ignore[arg-type]
