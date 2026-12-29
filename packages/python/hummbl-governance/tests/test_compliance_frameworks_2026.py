# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Tests for 2026 regulatory compliance framework specs (Art.50, FINRA, TRAIGA, RUAIH)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from hummbl_governance.compliance_frameworks import (
    framework_count,
    get_framework,
    list_frameworks,
)
from hummbl_governance.compliance_mapper import ComplianceMapper


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _write_entries(gov_dir: Path, entries: list[dict]) -> None:
    path = gov_dir / f"governance-{_today()}.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")


def _sample_entries() -> list[dict]:
    ts = f"{_today()}T12:00:00Z"
    return [
        {
            "timestamp": ts,
            "entry_id": "e1",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "INTENT",
            "tuple_data": {"agent": "agy", "objective": "disclose AI interaction", "phase": "runtime"},
            "signature": "sig-1",
        },
        {
            "timestamp": ts,
            "entry_id": "e2",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "ATTEST",
            "tuple_data": {"claim": "synthetic output marked", "outcome": "pass"},
            "signature": "sig-2",
        },
        {
            "timestamp": ts,
            "entry_id": "e3",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "CONTRACT",
            "tuple_data": {"issuer": "operator", "operations": ["read_report"]},
            "signature": "sig-3",
        },
        {
            "timestamp": ts,
            "entry_id": "e4",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "DCT",
            "tuple_data": {
                "issuer": "operator",
                "subject": "agy",
                "resource_selectors": ["db:readonly"],
                "ops_allowed": ["read"],
            },
            "signature": "sig-4",
        },
        {
            "timestamp": ts,
            "entry_id": "e5",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "CAPABILITY_FENCE",
            "tuple_data": {"action": "deny_prohibited_practice"},
            "signature": "sig-5",
        },
        {
            "timestamp": ts,
            "entry_id": "e6",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "COST_GOVERNOR",
            "tuple_data": {"agent": "agy", "decision": "ALLOW", "spend": 1.25, "budget": 10.0},
            "signature": "sig-6",
        },
        {
            "timestamp": ts,
            "entry_id": "e7",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "CIRCUIT_BREAKER",
            "tuple_data": {"state": "OPEN", "adapter": "broker-api"},
            "signature": "sig-7",
        },
        {
            "timestamp": ts,
            "entry_id": "e8",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "KILLSWITCH",
            "tuple_data": {"state": "EMERGENCY", "adapter": "fleet-core"},
            "signature": "sig-8",
        },
        {
            "timestamp": ts,
            "entry_id": "e9",
            "intent_id": "i1",
            "task_id": "t1",
            "tuple_type": "DCTX",
            "tuple_data": {"delegator": "operator", "delegatee": "agy", "event": "grant"},
            "signature": "sig-9",
        },
    ]


def test_registry_includes_2026_frameworks():
    assert framework_count() >= 21
    ids = list_frameworks()
    for expected in ("eu-ai-act", "finra-ai", "tx-traiga", "jc-ruaih"):
        assert expected in ids


def test_eu_ai_act_includes_article_50_controls(tmp_path: Path):
    spec = get_framework("eu-ai-act")
    assert len(spec.control_ids) == 14
    for cid in ("Art.50(1)", "Art.50(2)", "Art.50(3)", "Art.50(4)"):
        assert cid in spec.control_ids

    _write_entries(tmp_path, _sample_entries())
    report = ComplianceMapper(governance_dir=tmp_path).generate_report("eu-ai-act")
    assert report.framework == "EU_AI_ACT"
    for cid in ("Art.50(1)", "Art.50(2)", "Art.50(3)", "Art.50(4)"):
        assert len(report.controls[cid]) >= 1
    assert any(ev.get("auto_generated") is True for ev in report.controls["Art.50(2)"])


def test_finra_ai_maps_supervision_and_killswitch(tmp_path: Path):
    spec = get_framework("finra-ai")
    assert spec.name == "FINRA_AI"
    assert len(spec.control_ids) == 7

    _write_entries(tmp_path, _sample_entries())
    report = ComplianceMapper(governance_dir=tmp_path).generate_report("finra-ai")
    for cid in spec.control_ids:
        assert len(report.controls[cid]) >= 1, f"missing evidence for {cid}"
    ks_ev = report.controls["FINRA-AGENT-KILLSWITCH"]
    assert any(ev.get("human_initiated") is True for ev in ks_ev)


def test_tx_traiga_maps_disclosure_and_safe_harbor(tmp_path: Path):
    spec = get_framework("tx-traiga")
    assert spec.name == "TX_TRAIGA"
    assert len(spec.control_ids) == 5

    _write_entries(tmp_path, _sample_entries())
    report = ComplianceMapper(governance_dir=tmp_path).generate_report("tx-traiga")
    for cid in spec.control_ids:
        assert len(report.controls[cid]) >= 1, f"missing evidence for {cid}"


def test_jc_ruaih_maps_all_five_domains(tmp_path: Path):
    spec = get_framework("jc-ruaih")
    assert spec.name == "JC_RUAIH"
    assert len(spec.control_ids) == 5

    _write_entries(tmp_path, _sample_entries())
    report = ComplianceMapper(governance_dir=tmp_path).generate_report("jc-ruaih")
    for cid in spec.control_ids:
        assert len(report.controls[cid]) >= 1, f"missing evidence for {cid}"
