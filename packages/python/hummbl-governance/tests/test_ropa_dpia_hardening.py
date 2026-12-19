"""Regression tests for RecordsOfProcessing (P57) and DPIAGenerator (P58) hardening."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from hummbl_governance.dpia_generator import DPIAGenerator
from hummbl_governance.records_of_processing import RecordsOfProcessing


def test_ropa_rejects_invalid_employee_count() -> None:
    ropa = RecordsOfProcessing()
    for bad in (-1, True, False, 10.5, "10", None):
        with pytest.raises(ValueError, match="employee_count"):
            ropa.check_sme_exemption(bad)  # type: ignore[arg-type]


def test_ropa_rejects_unhashable_role_and_non_string_format(tmp_path: Path) -> None:
    ropa = RecordsOfProcessing()
    with pytest.raises(ValueError, match="Invalid role"):
        ropa.generate(role=[], controller_name="Acme", controller_contact="c@example.com")  # type: ignore[arg-type]

    rec = ropa.generate(
        role="controller",
        controller_name="Acme",
        controller_contact="c@example.com",
    )
    with pytest.raises(ValueError, match="Unsupported export format"):
        ropa.export(rec, tmp_path / "out.json", format=None)  # type: ignore[arg-type]


def test_ropa_export_uses_fsync_and_atomic_replace(tmp_path: Path) -> None:
    ropa = RecordsOfProcessing()
    rec = ropa.generate(
        role="controller",
        controller_name="Acme",
        controller_contact="c@example.com",
    )
    json_path = tmp_path / "nested" / "ropa.json"
    md_path = tmp_path / "nested" / "ropa.md"
    with patch("os.fsync") as mock_fsync:
        ropa.export(rec, json_path, format="json")
        ropa.export(rec, md_path, format="markdown")
    assert mock_fsync.call_count == 2
    assert json.loads(json_path.read_text(encoding="utf-8"))["record_id"] == rec.record_id
    assert rec.record_id in md_path.read_text(encoding="utf-8")


def test_dpia_check_solely_automated_ignores_non_dict_jsonl(tmp_path: Path) -> None:
    store = tmp_path / "review_gate.jsonl"
    store.write_text(
        '[]\n"corrupt"\n123\nnull\n{"solely_automated": true}\n',
        encoding="utf-8",
    )
    gen = DPIAGenerator(review_gate_store=store)
    triggers = gen.detect_art35_triggers()
    assert len(triggers) == 1
    assert "solely_automated_decisions" in triggers[0]


def test_dpia_export_creates_parents_fsyncs_and_guards_format(tmp_path: Path) -> None:
    gen = DPIAGenerator()
    doc = gen.generate(
        system_name="TestSys",
        system_description="Desc",
        processing_purposes=["testing"],
        data_categories=["logs"],
    )
    with pytest.raises(ValueError, match="Unknown export format"):
        gen.export(doc, tmp_path / "bad.json", format=123)  # type: ignore[arg-type]

    out_json = tmp_path / "sub" / "dpia.json"
    out_md = tmp_path / "sub" / "dpia.md"
    with patch("os.fsync") as mock_fsync:
        gen.export(doc, out_json, format="json")
        gen.export(doc, out_md, format="markdown")
    assert mock_fsync.call_count == 2
    assert json.loads(out_json.read_text(encoding="utf-8"))["dpia_id"] == doc.dpia_id
    assert doc.system_name in out_md.read_text(encoding="utf-8")
