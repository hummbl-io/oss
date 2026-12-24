"""Consolidation and research may run only when a signed state says nothing is stopped."""

import builtins
import json
from unittest.mock import patch

import pytest

from hummbl_cognition import consolidator, research_processor
from hummbl_cognition._kill_switch import is_kill_switch_engaged

KEY = "k" * 32


@pytest.fixture
def state(tmp_path, monkeypatch):
    """The state folder, configured with a signing key."""
    pytest.importorskip("hummbl_governance.kill_switch")
    monkeypatch.delenv("KILL_SWITCH_STATE_DIR", raising=False)
    monkeypatch.delenv("DCT_SECRET", raising=False)
    monkeypatch.setenv("HUMMBL_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HUMMBL_SIGNING_SECRET", KEY)
    return tmp_path


def _write(folder, mode="DISENGAGED", key=KEY, **change):
    from hummbl_governance.kill_switch import KillSwitch

    data = {"mode": mode, **change}
    signed = {**data, "signature": KillSwitch._compute_signature(data, key.encode())}
    (folder / "kill_switch_state.json").write_text(json.dumps(signed), encoding="utf-8")


def test_a_signed_clear_state_allows_the_job(state):
    _write(state)
    assert is_kill_switch_engaged() is False


def test_the_second_variable_works_too(state, monkeypatch):
    _write(state)
    monkeypatch.delenv("HUMMBL_STATE_DIR")
    monkeypatch.setenv("KILL_SWITCH_STATE_DIR", str(state))
    assert is_kill_switch_engaged() is False


@pytest.mark.parametrize("mode", ["HALT_NONCRITICAL", "HALT_ALL", "EMERGENCY"])
def test_every_stop_blocks(state, mode):
    _write(state, mode)
    assert is_kill_switch_engaged() is True


def test_no_folder_configured_blocks(state, monkeypatch):
    _write(state)
    monkeypatch.delenv("HUMMBL_STATE_DIR")
    assert is_kill_switch_engaged() is True


def test_missing_state_blocks(state):
    assert is_kill_switch_engaged() is True


@pytest.mark.parametrize("text", ["", "{oops", "{}", "[]", '{"mode": "DISENGAGED"}'])
def test_damaged_or_unsigned_state_blocks(state, text):
    (state / "kill_switch_state.json").write_text(text, encoding="utf-8")
    assert is_kill_switch_engaged() is True


def test_wrong_key_blocks(state):
    _write(state, key="x" * 32)
    assert is_kill_switch_engaged() is True


def test_unknown_mode_blocks(state):
    _write(state, "STOPPED")
    assert is_kill_switch_engaged() is True


def test_no_key_to_check_with_blocks(state, monkeypatch):
    _write(state)
    monkeypatch.delenv("HUMMBL_SIGNING_SECRET")
    assert is_kill_switch_engaged() is True


def test_governance_package_missing_blocks(state):
    _write(state)
    real = builtins.__import__

    def no_governance(name, *args, **kwargs):
        if name.startswith("hummbl_governance"):
            raise ImportError("simulated")
        return real(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=no_governance):
        assert is_kill_switch_engaged() is True


@pytest.mark.parametrize(
    ("job", "arguments"),
    [
        (consolidator, ["run", "--ledger"]),
        (research_processor, ["run", "--state-file"]),
    ],
)
def test_a_blocked_job_exits_with_an_error(
    job, arguments, monkeypatch, tmp_path, capsys
):
    # If the check ever breaks, the job must not reach the live model or memory server.
    def no_network(*args, **kwargs):
        raise AssertionError("a blocked job used the network")

    monkeypatch.setattr("socket.socket.connect", no_network)
    monkeypatch.setattr("socket.create_connection", no_network)
    monkeypatch.delenv("HUMMBL_STATE_DIR", raising=False)
    monkeypatch.delenv("KILL_SWITCH_STATE_DIR", raising=False)
    assert job.main([*arguments, str(tmp_path / "file")]) == 1
    assert "kill switch engaged" in capsys.readouterr().out
