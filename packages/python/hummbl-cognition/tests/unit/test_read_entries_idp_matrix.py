"""ENABLE_IDP env-matrix tests for hummbl_cognition.ledger_writer.read_entries."""

from __future__ import annotations

from types import SimpleNamespace
from pathlib import Path

import pytest

from hummbl_cognition.ledger_writer import post_entry, read_entries
from hummbl_cognition.models import LedgerEntry, LedgerEntryType, LedgerScope


def _seed_ledger(tmp_path: Path) -> Path:
    ledger = tmp_path / "ledger.jsonl"
    entry = LedgerEntry.create(
        agent="agy",
        vendor="google",
        model="gemini-2.5",
        entry_type=LedgerEntryType.LESSON,
        scope=LedgerScope.PROJECT,
        content="IDP matrix read test entry",
    )
    post_entry(entry, ledger_path=ledger)
    return ledger


@pytest.mark.parametrize("env_val", [None, "true", "TRUE", "True"])
def test_read_entries_enforces_token_when_enabled_or_unset(
    env_val: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _seed_ledger(tmp_path)
    monkeypatch.delenv("ENABLE_IDP", raising=False)
    if env_val is not None:
        monkeypatch.setenv("ENABLE_IDP", env_val)

    allowed = SimpleNamespace(ops_allowed=("read:ledger",))
    denied = SimpleNamespace(ops_allowed=("write:ledger",))

    entries = read_entries(ledger_path=ledger, delegation_token=allowed)
    assert len(entries) == 1

    with pytest.raises(PermissionError, match="read:ledger"):
        read_entries(ledger_path=ledger, delegation_token=denied)


@pytest.mark.parametrize("env_val", ["false", "FALSE", "", "0", "invalid"])
def test_read_entries_fails_closed_when_token_supplied_and_idp_disabled(
    env_val: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _seed_ledger(tmp_path)
    monkeypatch.setenv("ENABLE_IDP", env_val)

    token = SimpleNamespace(ops_allowed=("read:ledger",))
    with pytest.raises(PermissionError, match="fail closed"):
        read_entries(ledger_path=ledger, delegation_token=token)

    # Un-tokenized callers remain backward compatible
    entries = read_entries(ledger_path=ledger)
    assert len(entries) == 1
