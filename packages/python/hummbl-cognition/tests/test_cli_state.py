"""Exercise state path precedence through the cognition CLI."""

import json

import pytest

from hummbl_cognition.__main__ import main
from hummbl_cognition.models import SharedState


@pytest.mark.parametrize(
    ("arguments", "state_override", "version"),
    [
        (["state"], False, 1),
        (["state"], True, 2),
        (["--ledger", "explicit-ledger/ledger.jsonl", "state"], True, 3),
        (["--ledger", "explicit-ledger/ledger.jsonl", "state", "--state", "explicit-state.json"], True, 4),
    ],
)
def test_state_path_precedence(tmp_path, monkeypatch, capsys, arguments, state_override, version):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COGNITION_LEDGER", str(tmp_path / "configured-ledger" / "ledger.jsonl"))
    monkeypatch.delenv("COGNITION_STATE", raising=False)
    if state_override:
        monkeypatch.setenv("COGNITION_STATE", str(tmp_path / "configured-state.json"))

    for number, name in enumerate(
        ("configured-ledger/state.json", "configured-state.json", "explicit-ledger/state.json", "explicit-state.json"),
        start=1,
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(SharedState(version=number).to_dict()), encoding="utf-8")

    assert main(arguments) == 0
    assert capsys.readouterr().out.splitlines()[0] == f"Version: {version}"
