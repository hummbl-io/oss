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

"""Unit tests for hummbl_bus.bus_integration."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from hummbl_bus.bus_integration import (
    BusIntegrationMixin,
    BusSafetyError,
    _read_recent_bus_entries,
)


class _DummyAdapter(BusIntegrationMixin):
    pass


def _ts(offset_minutes: int = 0) -> str:
    return (datetime.now(UTC) + timedelta(minutes=offset_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_read_recent_bus_entries_filters_stale_blank_and_malformed(tmp_path: Path) -> None:
    missing = tmp_path / "missing.tsv"
    assert _read_recent_bus_entries(missing) == []

    bus_file = tmp_path / "messages.tsv"
    old_ts = _ts(-60)
    fresh_ts = _ts(0)
    bus_file.write_text(
        "\n".join(
            [
                "",
                "malformed\tonly-two-cols",
                f"{old_ts}\tcodex\tall\tSTATUS\told message",
                f"{fresh_ts}\tagy\tall\tSTATUS\tfresh message",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    entries = _read_recent_bus_entries(bus_file, since_minutes=5)
    assert len(entries) == 1
    assert entries[0]["sender"] == "agy"
    assert entries[0]["message"] == "fresh message"


def test_init_and_publish_helpers_write_canonical_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BUS_REMOTE_URL", raising=False)
    monkeypatch.delenv("BUS_ENV", raising=False)

    adapter = _DummyAdapter()
    assert adapter._publish_status("ready", {}) is False
    assert adapter._publish_task_complete("t1", True) is False

    bus_file = tmp_path / "messages.tsv"
    assert adapter._init_bus_integration("codex", str(bus_file)) is True
    assert adapter.bus_enabled is True
    assert adapter._publish_status("busy", {"step": 1}) is True
    assert adapter._publish_task_complete("job-1", True, {"count": 2}) is True
    assert adapter._publish_task_complete("job-2", False, {"reason": "oops"}) is True

    lines = bus_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4
    msg_types = [line.split("\t")[3] for line in lines]
    assert msg_types == ["STATUS", "STATUS", "COMPLETE", "ERROR"]
    assert json.loads(lines[0].split("\t")[4]) == {"status": "initialized"}
    assert json.loads(lines[2].split("\t")[4]) == {"count": 2, "success": True, "task": "job-1"}


def test_init_bus_integration_handles_publish_failure() -> None:
    adapter = _DummyAdapter()
    with patch.object(adapter, "_publish_status", side_effect=RuntimeError("boom")):
        assert adapter._init_bus_integration("codex", "unused.tsv") is False
    assert adapter.bus_enabled is False


def test_circuit_breaker_local_and_verified_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BUS_SAFETY_VERIFY_SIGNATURES", raising=False)
    adapter = _DummyAdapter()
    assert adapter._check_circuit_breaker("github") is True

    bus_file = tmp_path / "messages.tsv"
    adapter._bus_path = str(bus_file)
    adapter.bus_enabled = True

    fresh = _ts(0)
    bus_file.write_text(
        f"{fresh}\tsystem\tall\tSAFETY\tCircuitBreaker github OPEN reason=rate\n",
        encoding="utf-8",
    )
    assert adapter._check_circuit_breaker("github") is False

    bus_file.write_text(
        f"{fresh}\tsystem\tall\tSAFETY\tCircuitBreaker github CLOSED ok\n",
        encoding="utf-8",
    )
    assert adapter._check_circuit_breaker("github") is True

    monkeypatch.setenv("BUS_SAFETY_VERIFY_SIGNATURES", "true")
    with patch(
        "hummbl_bus.bus_integration.read_verified_messages",
        return_value=[{"msg_type": "SAFETY", "message": "CircuitBreaker github OPEN"}],
    ) as mock_verified:
        assert adapter._check_circuit_breaker("github") is False
    mock_verified.assert_called_once()


def test_kill_switch_precedence_and_enforce_safety(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BUS_SAFETY_VERIFY_SIGNATURES", raising=False)
    adapter = _DummyAdapter()
    assert adapter._check_kill_switch() is None
    assert adapter._is_operation_allowed("github") == (True, None)

    bus_file = tmp_path / "messages.tsv"
    adapter._bus_path = str(bus_file)
    adapter.bus_enabled = True

    fresh = _ts(0)
    bus_file.write_text(
        f"{fresh}\toperator\tall\tSAFETY\tKill switch engaged HALT_NONCRITICAL\n",
        encoding="utf-8",
    )
    assert adapter._check_kill_switch() == "HALT_NONCRITICAL"
    adapter._enforce_safety("github")

    bus_file.write_text(
        "\n".join(
            [
                f"{fresh}\toperator\tall\tSAFETY\tKill switch engaged HALT_ALL",
                f"{fresh}\toperator\tall\tSAFETY\tKill switch disengaged",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    assert adapter._check_kill_switch() is None

    bus_file.write_text(
        f"{fresh}\toperator\tall\tSAFETY\tKill switch engaged HALT_ALL\n",
        encoding="utf-8",
    )
    assert adapter._check_kill_switch() == "HALT_ALL"
    allowed, reason = adapter._is_operation_allowed("github")
    assert allowed is False
    assert reason is not None and "HALT_ALL" in reason
    with pytest.raises(BusSafetyError, match="HALT_ALL"):
        adapter._enforce_safety("github")

    monkeypatch.setenv("BUS_SAFETY_VERIFY_SIGNATURES", "1")
    with patch(
        "hummbl_bus.bus_integration.read_verified_messages",
        return_value=[{"msg_type": "SAFETY", "message": "Kill switch engaged HALT_NONCRITICAL"}],
    ):
        assert adapter._check_kill_switch() == "HALT_NONCRITICAL"
