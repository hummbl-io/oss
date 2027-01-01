# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Checks the limits stated for P7, P14, P29 and P30 in PRIMITIVES.md.

If one of these fails because the code now does more, update the description
in PRIMITIVES.md, README.md and primitive_registry.py as well.
"""

from __future__ import annotations

import inspect
from dataclasses import fields
from pathlib import Path

import pytest
from hummbl_governance import IdentityEngine, ReceiptEngine, circuit_breaker, kill_switch
from hummbl_governance.coordination_bus import BusWriter, PolicyLevel, sign_message, verify_message
from hummbl_governance.delegation import DelegationToken
from hummbl_governance.kernel import receipt_integrity_monitor as monitor


def test_p7_token_has_no_chain_depth() -> None:
    assert [f.name for f in fields(DelegationToken) if "depth" in f.name] == []


@pytest.mark.parametrize("policy", list(PolicyLevel))
def test_p14_bus_neither_signs_nor_checks(tmp_path: Path, policy: PolicyLevel) -> None:
    bus = BusWriter(tmp_path / "bus.tsv", policy=policy)
    bus.post("a", "b", "STATUS", "pay 10")
    text = bus.bus_path.read_text(encoding="utf-8")
    assert text.rstrip("\n").split("\t")[1:] == ["a", "b", "STATUS", "pay 10"]
    bus.bus_path.write_text(text.replace("pay 10", "pay 99"), encoding="utf-8")
    assert bus.read_all()[0]["message"] == "pay 99"


def test_p14_helpers_detect_a_changed_message() -> None:
    signature = sign_message("pay 10", "secret")
    assert verify_message("pay 10", signature, "secret")
    assert not verify_message("pay 99", signature, "secret")


@pytest.mark.parametrize("module", [kill_switch, circuit_breaker])
def test_p29_is_not_called_by_the_halt_modules(module) -> None:
    source = inspect.getsource(module)
    assert "recovery_verifier" not in source
    assert "validate_recovery" not in source


def test_p30_misses_a_bad_signature_that_verify_chain_finds(tmp_path: Path) -> None:
    identity = IdentityEngine(tmp_path)
    identity.register("agent")
    engine = ReceiptEngine(tmp_path, signing_secret=b"k" * 32, identity_engine=identity)
    receipt = engine.create_and_store(agent_id="agent", action_type="X", payload={"n": 1})
    assert engine.verify_chain("agent")[0] is True

    forged = "0" * len(receipt.signature)
    path = next(tmp_path.rglob("agent.jsonl"))
    path.write_text(path.read_text(encoding="utf-8").replace(receipt.signature, forged), encoding="utf-8")
    row = {
        "receipt_id": receipt.receipt_id,
        "sequence_id": 0,
        "receipt_hash": receipt.compute_hash(),
        "prev_receipt_hash": "",
        "timestamp": receipt.timestamp,
        "signature": forged,
    }
    for check in (monitor.check_sequence, monitor.check_hash_chain, monitor.check_timestamps):
        assert check([row])[0] is True
    assert engine.verify_chain("agent")[0] is False
