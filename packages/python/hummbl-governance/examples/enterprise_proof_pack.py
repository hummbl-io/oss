#!/usr/bin/env python3
"""HUMMBL Governance v1.5.1 — 5-Minute Enterprise Proof Pack.

Self-contained, stdlib-first (+ optional [primitives] Ed25519) end-to-end verification of:
  Step 1: Identity registration (P6 AgentRegistry + K3 Kernel IdentityEngine)
          & scoped capability tokens (P7 DelegationTokenManager: HMAC-SHA256 + optional Ed25519)
  Step 2: Pre/Post ToolTransitionReceipts (P51), hash-chained Kernel Receipts (P26),
          & RFC 6962 Certificate Transparency MerkleAnchor (P50)
  Step 3: Pre-Mutation Gate (K6 MutationGate) CRITICAL two-person rule fail-closed
          enforcement & KillSwitch (P1 HALT_ALL) deterministic HARD_BLOCK
  Step 4: ReceiptIntegrityMonitor (P30 / K11) sequence + hash-chain audit &
          RegulatorExport (P35 / D5) EU AI Act Annex IV + SOC 2 Audit Packet export
"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Any

import hummbl_governance as hg
from hummbl_governance import (
    AgentRegistry,
    AuditLog,
    ComplianceMapper,
    DelegationTokenManager,
    ExportFormat,
    Kernel,
    KillSwitch,
    KillSwitchMode,
    KillSwitchReason,
    RegulatorExport,
    build_tool_transition_receipt,
    validate_monitor_report,
    verify_tool_transition_receipt,
)
from hummbl_governance.delegation import TokenBinding
from hummbl_governance.primitives.merkle_anchor import (
    MerkleTree,
    cosign_tree_head,
    sign_tree_head,
    verify_inclusion_proof,
    verify_tree_head,
    verify_witness_cosignature,
)


def _run_ed25519_token_check() -> tuple[bool, bool | None, Any]:
    """Optionally exercise Ed25519 delegation tokens when cryptography is installed."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError:
        return False, None, None

    ed_priv = Ed25519PrivateKey.generate()
    ed_mgr = DelegationTokenManager(signing_method="ed25519", private_key=ed_priv)
    ed_tok = ed_mgr.create_token(
        issuer="operator-01",
        subject="agent-prod-01",
        ops_allowed=["read_customer_ledger"],
        binding=TokenBinding(task_id="task-eu-42", contract_id="contract-fin-2026"),
    )
    ed_valid, _ = ed_mgr.validate_token(ed_tok)
    return True, ed_valid, ed_priv


def _run_merkle_ed25519_checks(
    tree: MerkleTree, ed_priv: Any
) -> tuple[bool | None, bool | None, str | None]:
    """Optionally sign and witness-cosign the Merkle tree head with Ed25519."""
    if ed_priv is None:
        return None, None, None

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )

    priv_bytes = ed_priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    pub_bytes = ed_priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    witness_key = Ed25519PrivateKey.generate()
    w_priv = witness_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    w_pub = witness_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    sth = sign_tree_head(tree, priv_bytes, key_id="enterprise-hsm-01")
    sth_ok = verify_tree_head(sth, pub_bytes)
    cosig = cosign_tree_head(sth, w_priv, witness_id="auditor-witness-01")
    cosig_ok = verify_witness_cosignature(sth, cosig, w_pub)
    return sth_ok, cosig_ok, sth.signature


def _ed25519_status_labels(
    sth_ok: bool | None, cosig_ok: bool | None
) -> tuple[str, str]:
    """Map optional Ed25519 verification booleans to explicit status strings."""
    if sth_ok is True:
        sth_status = "verified"
    elif sth_ok is None:
        sth_status = "skipped"
    else:
        sth_status = "failed"

    if sth_ok is None and cosig_ok is None:
        checks_status = "skipped"
    elif sth_ok is True and cosig_ok is True:
        checks_status = "verified"
    else:
        checks_status = "failed"
    return sth_status, checks_status


def _run_step1(tmp_path: Path, secret: bytes) -> tuple[Kernel, Any, Any, dict[str, Any], float]:
    s1_t0 = time.perf_counter()
    kernel = Kernel.boot(state_dir=tmp_path / "kernel")
    id_agent = kernel.identity.register(
        agent_id="agent-prod-01",
        trust_tier="TRUSTED",
        vendor="enterprise",
        model="governed-worker-v1",
        capabilities=["read_customer_ledger", "propose_settlement"],
    )
    kernel.identity.register(
        agent_id="operator-01",
        trust_tier="OWNER",
        capabilities=["production_deploy", "approve_export"],
    )
    reg = AgentRegistry()
    reg.register_agent("agent-prod-01", trust="high")
    reg.add_alias("worker-eu-1", "agent-prod-01")

    dct_mgr = DelegationTokenManager(secret=secret)
    token = dct_mgr.create_token(
        issuer="operator-01",
        subject="agent-prod-01",
        ops_allowed=["read_customer_ledger", "propose_settlement"],
        binding=TokenBinding(task_id="task-eu-42", contract_id="contract-fin-2026"),
        expiry_minutes=60,
    )
    tok_valid, _ = dct_mgr.validate_token(
        token,
        expected_task_id="task-eu-42",
        expected_contract_id="contract-fin-2026",
        expected_subject="agent-prod-01",
    )
    lp_allow, _ = dct_mgr.check_least_privilege(token, "read_customer_ledger")
    lp_deny, lp_deny_code = dct_mgr.check_least_privilege(token, "drop_database")
    ed_available, ed_valid, ed_priv = _run_ed25519_token_check()
    s1_ms = (time.perf_counter() - s1_t0) * 1000
    step1 = {
        "agent_id": id_agent.agent_id,
        "trust_tier": id_agent.trust_tier,
        "canonical_alias": reg.canonicalize("worker-eu-1"),
        "hmac_token_valid": tok_valid,
        "least_priv_allow": lp_allow,
        "least_priv_deny_blocked": (not lp_deny),
        "least_priv_deny_error_code": lp_deny_code,
        "ed25519_available": ed_available,
        "ed25519_token_valid": ed_valid,
    }
    return kernel, token, ed_priv, step1, s1_ms


def _run_step2(
    tmp_path: Path, kernel: Kernel, token: Any, ed_priv: Any, secret: bytes
) -> tuple[KillSwitch, dict[str, Any], dict[str, Any], float]:
    s2_t0 = time.perf_counter()
    ks = KillSwitch(state_dir=tmp_path / "ks", signing_secret=secret)
    ks_allow = ks.check_task_allowed("read_customer_ledger")
    ttr_pre = build_tool_transition_receipt(
        agent_id="agent-prod-01",
        actor="operator-01",
        tool_name="read_customer_ledger",
        tool_input={"account_id": "ACCT-9941", "region": "EU"},
        context={"token_id": token.token_id, "contract_id": "contract-fin-2026"},
        hook="before_tool_call",
        kill_switch_result=ks_allow,
        terminal_outcome="executed",
        evidence_refs=[token.token_id],
        signing_secret=secret,
    )
    ttr_pre_ok = verify_tool_transition_receipt(ttr_pre, signing_secret=secret)

    r1 = kernel.create_receipt(
        agent_id="agent-prod-01",
        action_type="TOOL_TRANSITION_PRE",
        payload={"ttr_id": ttr_pre.receipt_id, "decision_hash": ttr_pre.decision_hash},
        law_checks=["SL-07"],
    )
    kernel.store_receipt(r1)

    ttr_post = build_tool_transition_receipt(
        agent_id="agent-prod-01",
        actor="operator-01",
        tool_name="propose_settlement",
        tool_input={"account_id": "ACCT-9941", "amount_eur": 12500.00},
        context={"prev_ttr": ttr_pre.receipt_id},
        hook="after_tool_call",
        kill_switch_result=ks_allow,
        terminal_outcome="executed",
        evidence_refs=[r1.receipt_id],
        signing_secret=secret,
    )
    r2 = kernel.create_receipt(
        agent_id="agent-prod-01",
        action_type="TOOL_TRANSITION_POST",
        payload={"ttr_id": ttr_post.receipt_id, "decision_hash": ttr_post.decision_hash},
        law_checks=["SL-07"],
    )
    kernel.store_receipt(r2)
    chain_ok, _ = kernel.receipt.verify_chain("agent-prod-01")

    entry_hashes = [
        r1.compute_hash(),
        r2.compute_hash(),
        ttr_pre.decision_hash.removeprefix("sha256:"),
        ttr_post.decision_hash.removeprefix("sha256:"),
    ]
    tree = MerkleTree.from_entries(entry_hashes)
    merkle_root = tree.root_hash()
    inc_proof = tree.inclusion_proof(0)
    inc_ok = verify_inclusion_proof(
        tree.leaves[0], 0, inc_proof, merkle_root, tree_size=tree.size()
    )
    sth_ok, cosig_ok, sth_sig = _run_merkle_ed25519_checks(tree, ed_priv)
    sth_status, ed25519_checks_status = _ed25519_status_labels(sth_ok, cosig_ok)
    s2_ms = (time.perf_counter() - s2_t0) * 1000

    step2 = {
        "ttr_pre_decision": ttr_pre.decision,
        "ttr_pre_verified": ttr_pre_ok,
        "r2_prev_matches_r1": r2.prev_receipt_hash == r1.compute_hash(),
        "chain_verified": chain_ok,
        "merkle_root": merkle_root,
        "inclusion_verified": inc_ok,
        "sth_verified": sth_ok,
        "witness_cosig_verified": cosig_ok,
        "ed25519_checks_status": ed25519_checks_status,
    }
    artifacts = {
        "ttr_pre": ttr_pre,
        "r1": r1,
        "r2": r2,
        "merkle_root": merkle_root,
        "sth_status": sth_status,
        "sth_sig": sth_sig,
    }
    return ks, step2, artifacts, s2_ms


def _run_step3(
    kernel: Kernel, ks: KillSwitch, secret: bytes
) -> tuple[dict[str, Any], float]:
    s3_t0 = time.perf_counter()
    kernel.identity.register(
        agent_id="ciso-02",
        trust_tier="TRUSTED",
        capabilities=["approve_export"],
    )
    op_receipt = kernel.create_receipt(
        agent_id="operator-01",
        action_type="DECISION",
        payload={"decision": "approve eu-settlement-cluster production_deploy"},
    )
    kernel.store_receipt(op_receipt)
    ciso_receipt = kernel.create_receipt(
        agent_id="ciso-02",
        action_type="APPROVAL",
        payload={"decision": "second approver sign-off for eu-settlement-cluster"},
    )
    kernel.store_receipt(ciso_receipt)
    gate_agent_deny = kernel.check_mutation(
        mutation_type="production_deploy",
        agent_id="agent-prod-01",
        role_id="codex",
        target="eu-settlement-cluster",
    )
    gate_single_deny = kernel.check_mutation(
        mutation_type="production_deploy",
        agent_id="operator-01",
        role_id="operator",
        target="eu-settlement-cluster",
        operator_decision_receipt=op_receipt.receipt_id,
    )
    gate_dual_allow = kernel.check_mutation(
        mutation_type="production_deploy",
        agent_id="operator-01",
        role_id="operator",
        target="eu-settlement-cluster",
        operator_decision_receipt=op_receipt.receipt_id,
        second_approver_receipt=ciso_receipt.receipt_id,
        rollback_declaration={
            "schema_version": "1.0.0",
            "action_id": "deploy-eu-settlement",
            "reversibility": "reversible",
            "rollback_plan": {
                "rollback_steps": [{"step_id": "1", "description": "Redeploy the previous version"}]
            },
            "authority": {"declared_by": "operator-01"},
            "receipt": {"receipt_hash": op_receipt.compute_hash()},
        },
    )
    ks.engage(
        KillSwitchMode.HALT_ALL,
        reason="Anomalous cross-border settlement velocity",
        triggered_by="ciso-monitor",
        failure_class=KillSwitchReason.CAPABILITY_MISUSE,
    )
    ks_block = ks.check_task_allowed("propose_settlement")
    ttr_blocked = build_tool_transition_receipt(
        agent_id="agent-prod-01",
        actor="operator-01",
        tool_name="propose_settlement",
        tool_input={"account_id": "ACCT-9941", "amount_eur": 999999.00},
        hook="before_tool_call",
        kill_switch_result=ks_block,
        terminal_outcome="blocked",
        signing_secret=secret,
    )
    s3_ms = (time.perf_counter() - s3_t0) * 1000
    return {
        "agent_critical_blocked": not gate_agent_deny.permitted,
        "single_approver_blocked": not gate_single_deny.permitted,
        "two_person_permitted": gate_dual_allow.permitted,
        "kill_switch_mode": ks.mode.name,
        "ttr_blocked_decision": ttr_blocked.decision,
    }, s3_ms


def _run_step4(
    tmp_path: Path, kernel: Kernel, token: Any, artifacts: dict[str, Any]
) -> tuple[dict[str, Any], float]:
    s4_t0 = time.perf_counter()
    rim_report = kernel.check_receipt_integrity("agent-prod-01")
    validate_monitor_report(rim_report)

    audit_dir = tmp_path / "audit"
    audit_log = AuditLog(base_dir=audit_dir, require_signature=True)
    r1 = artifacts["r1"]
    r2 = artifacts["r2"]
    audit_log.append(
        "intent-eu-42", "task-eu-42", "DCT", token.to_dict(), signature=token.signature
    )
    audit_log.append(
        "intent-eu-42",
        "task-eu-42",
        "DCTX",
        {"agent_id": "agent-prod-01", "depth": 1},
        signature=r1.signature,
    )
    audit_log.append(
        "intent-eu-42",
        "task-eu-42",
        "EVIDENCE",
        {"merkle_root": artifacts["merkle_root"], "r2_hash": r2.compute_hash()},
        signature=r2.signature,
    )
    ev_entry = next(iter(audit_log.query_by_intent("intent-eu-42", tuple_type="EVIDENCE")))
    attest_payload: dict[str, Any] = {"sth_status": artifacts["sth_status"]}
    if artifacts["sth_sig"] is not None:
        attest_payload["sth_sig"] = artifacts["sth_sig"]
    audit_log.append(
        "intent-eu-42",
        "task-eu-42",
        "ATTEST",
        attest_payload,
        signature=artifacts["ttr_pre"].signature,
        verification_id=ev_entry.entry_id,
    )
    audit_log.close()

    mapper = ComplianceMapper(governance_dir=audit_dir)
    eu_report = mapper.generate_report("eu-ai-act", days=1)
    soc2_report = mapper.generate_report("soc2", days=1)

    exporter = RegulatorExport(state_dir=tmp_path / "exports")
    sys_id = {
        "system_name": "enterprise-settlement-agent",
        "system_version": "1.5.1",
        "provider_name": "Enterprise Corp / HUMMBL Substrate",
        "intended_purpose": "Governed EU financial settlement orchestration",
        "risk_classification": "high-risk",
    }
    d5_blocked = False
    try:
        exporter.export(
            eu_report, ExportFormat.EU_AI_ACT_TECHNICAL_FILE_ANNEX_IV, sys_id, approver_id=""
        )
    except ValueError:
        d5_blocked = True

    eu_env = exporter.export(
        report=eu_report,
        format=ExportFormat.EU_AI_ACT_TECHNICAL_FILE_ANNEX_IV,
        system_identity=sys_id,
        approver_id="ciso-operator-01",
    )
    soc2_env = exporter.export(
        report=soc2_report,
        format=ExportFormat.SOC2_AUDIT_PACKET,
        system_identity=sys_id,
        approver_id="ciso-operator-01",
    )
    s4_ms = (time.perf_counter() - s4_t0) * 1000
    return {
        "rim_panic_triggered": rim_report["panic_triggered"],
        "d5_empty_approver_blocked": d5_blocked,
        "eu_annex_iv_verified": eu_env.verify_integrity(),
        "soc2_verified": soc2_env.verify_integrity(),
    }, s4_ms


def run_proof_pack() -> dict[str, Any]:
    """Execute the 4-step Enterprise Proof Pack in an isolated temporary directory."""
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        secret = b"enterprise-proof-pack-hmac-key-2026"
        kernel, token, ed_priv, step1, s1_ms = _run_step1(tmp_path, secret)
        ks, step2, artifacts, s2_ms = _run_step2(tmp_path, kernel, token, ed_priv, secret)
        step3, s3_ms = _run_step3(kernel, ks, secret)
        step4, s4_ms = _run_step4(tmp_path, kernel, token, artifacts)

    total_ms = (time.perf_counter() - t0) * 1000
    return {
        "version": hg.__version__,
        "timing_ms": {
            "step1_identity_delegation": round(s1_ms, 2),
            "step2_receipts_merkle": round(s2_ms, 2),
            "step3_mutation_gate_killswitch": round(s3_ms, 2),
            "step4_integrity_regulator_export": round(s4_ms, 2),
            "total_ms": round(total_ms, 2),
        },
        "step1": step1,
        "step2": step2,
        "step3": step3,
        "step4": step4,
    }


if __name__ == "__main__":
    print(json.dumps(run_proof_pack(), indent=2))
