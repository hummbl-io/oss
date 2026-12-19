"""Regression tests for kernel.github_auth and kernel.auth_provider hardening."""

from __future__ import annotations

import json
from pathlib import Path

from hummbl_governance.kernel.auth_provider import (
    AgentCredential,
    EnvVarAuthProvider,
    GitHubAppAuthProvider,
    PATAuthProvider,
)
from hummbl_governance.kernel.github_auth import AgentToken, GitHubAuthProvider


def test_token_repr_does_not_leak_secret_values() -> None:
    tok = AgentToken(agent_id="agy", token_type="pat", token_value="secret-pat-value-123456")
    assert "secret-pat-value-123456" not in repr(tok)

    cred = AgentCredential(agent_id="agy", token="secret-cred-value-123456", token_type="pat")
    assert "secret-cred-value-123456" not in repr(cred)


def test_github_auth_provider_handles_non_dict_config_bad_agent_id_and_non_ascii_token(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("HUMMBL_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)

    bad_cfg = tmp_path / "bad.json"
    bad_cfg.write_text("[1, 2, 3]\n", encoding="utf-8")
    p_bad = GitHubAuthProvider(config_path=bad_cfg)
    assert p_bad.get_token("agy") is None
    assert p_bad.get_token(["unhashable"]) is None  # type: ignore[arg-type]
    assert p_bad.get_token("   ") is None

    good_cfg = tmp_path / "tokens.json"
    good_cfg.write_text(json.dumps({"agy": {"token": "tok-12345"}, "bad": "not-a-dict"}), encoding="utf-8")
    p = GitHubAuthProvider(config_path=good_cfg)
    assert p.get_token("bad") is None
    assert p.verify_identity("agy", "tok-12345") is True
    # Non-ASCII token must return False without raising TypeError in hmac.compare_digest
    assert p.verify_identity("agy", "tök-ünicode") is False
    assert p.verify_identity("agy", "") is False


def test_auth_providers_guard_non_dict_config_and_bad_agent_id(tmp_path: Path) -> None:
    env_p = EnvVarAuthProvider()
    assert env_p.resolve(["bad"]) is None  # type: ignore[arg-type]
    assert env_p.resolve("  ") is None

    cfg = tmp_path / "pat.json"
    cfg.write_text('{"bad": "not-a-dict", "good": {"token": "pat-xyz"}}', encoding="utf-8")
    pat_p = PATAuthProvider(str(cfg))
    assert pat_p.resolve(["bad"]) is None  # type: ignore[arg-type]
    assert pat_p.resolve("bad") is None
    assert pat_p.resolve("good") is not None

    list_cfg = tmp_path / "list.json"
    list_cfg.write_text("[1, 2]\n", encoding="utf-8")
    app_p = GitHubAppAuthProvider(str(list_cfg))
    assert app_p.resolve("agy") is None
