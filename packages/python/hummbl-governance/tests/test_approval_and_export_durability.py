"""Durability and corrupt-state regression tests for ApprovalManager and RegulatorExporter."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from hummbl_governance._types import RiskLevel
from hummbl_governance.approval import ApprovalError, ApprovalManager
from hummbl_governance.regulator_export import RegulatorExport


def test_approval_manager_persists_with_fsync(tmp_path: Path) -> None:
    mgr = ApprovalManager(state_dir=tmp_path)
    with patch("hummbl_governance.approval.os.fsync") as mock_fsync:
        mgr.request_approval(
            agent_id="agent-1",
            action="deploy",
            action_args="prod",
            risk_level=RiskLevel.HIGH,
            justification="durability test",
        )
        assert mock_fsync.call_count >= 1


def test_damaged_approval_state_is_reported_and_left_alone(
    tmp_path: Path,
) -> None:
    state_file = tmp_path / "approval_state.json"

    for bad_payload in ("[]", "null", '"corrupt"', '{"requests": "not-a-list"}', '{"requests": [123, "bad"]}'):
        state_file.write_text(bad_payload, encoding="utf-8")
        with pytest.raises(ApprovalError, match="Cannot read"):
            ApprovalManager(state_dir=tmp_path)
        assert state_file.read_text(encoding="utf-8") == bad_payload


def test_regulator_export_persist_chain_uses_fsync(tmp_path: Path) -> None:
    exporter = RegulatorExport(state_dir=tmp_path)
    exporter._previous_hashes["eu_ai_act"] = "abc123"
    with patch("hummbl_governance.regulator_export.os.fsync") as mock_fsync:
        exporter._persist_chain()
        assert mock_fsync.call_count == 1
    assert (tmp_path / exporter._CHAIN_FILENAME).exists()
