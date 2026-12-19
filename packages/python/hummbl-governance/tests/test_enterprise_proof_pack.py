"""Regression tests for examples/enterprise_proof_pack.py."""
from __future__ import annotations

import builtins
import importlib.util
from pathlib import Path


def _load_proof_pack():
    script_path = Path(__file__).resolve().parent.parent / "examples" / "enterprise_proof_pack.py"
    spec = importlib.util.spec_from_file_location("enterprise_proof_pack", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _assert_subset(actual: dict, expected: dict) -> None:
    subset = {k: actual[k] for k in expected}
    assert subset == expected


def test_enterprise_proof_pack_end_to_end():
    mod = _load_proof_pack()
    res = mod.run_proof_pack()
    ed_avail = res["step1"]["ed25519_available"]

    _assert_subset(
        res["step1"],
        {
            "hmac_token_valid": True,
            "least_priv_allow": True,
            "least_priv_deny_blocked": True,
            "ed25519_token_valid": True if ed_avail else None,
        },
    )
    _assert_subset(
        res["step2"],
        {
            "ttr_pre_decision": "ALLOW",
            "ttr_pre_verified": True,
            "r2_prev_matches_r1": True,
            "chain_verified": True,
            "inclusion_verified": True,
            "sth_verified": True if ed_avail else None,
            "witness_cosig_verified": True if ed_avail else None,
            "ed25519_checks_status": "verified" if ed_avail else "skipped",
        },
    )
    _assert_subset(
        res["step3"],
        {
            "agent_critical_blocked": True,
            "single_approver_blocked": True,
            "two_person_permitted": True,
            "kill_switch_mode": "HALT_ALL",
            "ttr_blocked_decision": "HARD_BLOCK",
        },
    )
    _assert_subset(
        res["step4"],
        {
            "rim_panic_triggered": False,
            "d5_empty_approver_blocked": True,
            "eu_annex_iv_verified": True,
            "soc2_verified": True,
        },
    )


def test_enterprise_proof_pack_skipped_crypto_never_reports_true(monkeypatch):
    real_import = builtins.__import__

    def _block_cryptography(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "cryptography" or name.startswith("cryptography."):
            raise ImportError("simulated missing optional cryptography dependency")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _block_cryptography)

    mod = _load_proof_pack()
    res = mod.run_proof_pack()

    _assert_subset(
        res["step1"],
        {
            "ed25519_available": False,
            "ed25519_token_valid": None,
            "hmac_token_valid": True,
        },
    )
    _assert_subset(
        res["step2"],
        {
            "sth_verified": None,
            "witness_cosig_verified": None,
            "ed25519_checks_status": "skipped",
            "ttr_pre_verified": True,
            "chain_verified": True,
            "inclusion_verified": True,
        },
    )
    _assert_subset(
        res["step4"],
        {
            "eu_annex_iv_verified": True,
            "soc2_verified": True,
        },
    )


def test_enterprise_proof_pack_failed_sth_verification_reports_failed(monkeypatch):
    mod = _load_proof_pack()
    monkeypatch.setattr(mod, "verify_tree_head", lambda *_args, **_kwargs: False)

    res = mod.run_proof_pack()
    if res["step1"]["ed25519_available"]:
        assert res["step2"]["sth_verified"] is False
        assert res["step2"]["ed25519_checks_status"] == "failed"
    else:
        assert res["step2"]["sth_verified"] is None
        assert res["step2"]["ed25519_checks_status"] == "skipped"
