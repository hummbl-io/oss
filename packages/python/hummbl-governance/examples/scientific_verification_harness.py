"""Reproducible verification harness for AI-assisted scientific workflows.

Demonstrates how a researcher can treat AI agent steps like experimental
controls using hummbl-governance (stdlib-only, zero runtime dependencies):

1. Budget guard (CostGovernor): bound API spend per experiment run.
2. Tamper-evident provenance (ToolTransitionReceipt): bind each tool call,
   input parameters, and control state to a SHA-256 + HMAC-SHA256 receipt.
3. Deterministic halt (KillSwitch): stop downstream export/publication steps
   when a validation check detects divergence or unverified output.

Run:
    python examples/scientific_verification_harness.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Allow running directly from the package checkout without prior editable install
_PKG_ROOT = Path(__file__).resolve().parents[1]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from hummbl_governance import (  # noqa: E402
    CostGovernor,
    KillSwitch,
    KillSwitchMode,
    build_tool_transition_receipt,
    verify_tool_transition_receipt,
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> int:
    signing_secret = os.urandom(32)  # In a lab pipeline, load from your local secret store
    ks = KillSwitch()
    gov = CostGovernor(":memory:", soft_cap=5.0, hard_cap=10.0)

    # Step 1: Record an AI-assisted literature/data extraction step and emit a signed receipt
    gov.record_usage(provider="model-a", model="extractor-v1", tokens_in=4000, tokens_out=800, cost=0.04)
    receipt = build_tool_transition_receipt(
        runtime="lab-pipeline",
        hook="pre_tool_call",
        agent_id="extractor-agent",
        tool_name="run_statistical_fit",
        tool_input={"dataset_sha256": "sha256:abc123", "alpha": 0.05},
        kill_switch_result=ks.check_task_allowed("run_statistical_fit"),
        budget_status=gov.check_budget_status(),
        signing_secret=signing_secret,
    )
    _require(receipt.decision == "ALLOW", f"Expected ALLOW decision, got {receipt.decision!r}")
    _require(
        verify_tool_transition_receipt(receipt, signing_secret) is True,
        "Step 1 receipt verification failed",
    )
    print(f"[PASS] Step 1 authorized & signed: {receipt.receipt_id} ({receipt.decision_hash[:24]}...)")

    # Step 2: Demonstrate tamper detection — mutating any field breaks verification
    tampered = receipt.to_dict()
    tampered["decision"] = "SOFT_BLOCK"
    _require(
        verify_tool_transition_receipt(tampered, signing_secret) is False,
        "Step 2 tamper check failed: modified receipt was accepted",
    )
    print("[PASS] Step 2 tamper check: modified receipt rejected")

    # Step 3: Independent validation check fails (e.g., unverified citation or NaN divergence)
    # Engage kill switch so downstream export/publish steps are deterministically blocked
    ks.engage(
        KillSwitchMode.HALT_NONCRITICAL,
        reason="Independent replication check failed on cohort B",
        triggered_by="verifier-agent",
    )
    blocked = build_tool_transition_receipt(
        runtime="lab-pipeline",
        hook="pre_tool_call",
        agent_id="publisher-agent",
        tool_name="export_manuscript_table",
        tool_input={"table": "Table_2.csv"},
        kill_switch_result=ks.check_task_allowed("export_manuscript_table"),
        budget_status=gov.check_budget_status(),
        signing_secret=signing_secret,
    )
    _require(blocked.decision == "HARD_BLOCK", f"Expected HARD_BLOCK decision, got {blocked.decision!r}")
    _require(
        verify_tool_transition_receipt(blocked, signing_secret) is True,
        "Step 3 halted receipt verification failed",
    )
    print(f"[PASS] Step 3 halted & receipted: {blocked.receipt_id} -> {blocked.decision} ({blocked.reason})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
