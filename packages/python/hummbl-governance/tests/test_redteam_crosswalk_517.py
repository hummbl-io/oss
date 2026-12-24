# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Negative and bypass regression tests for hummbl-io/oss#517.

Each test class pins the current observable code-level behavior for one of the
seven historical red-team findings from PRIMITIVE_CRITICAL_ANALYSIS_2026-08-27.md
(crosswalk maintained in the private hummbl-io/hummbl-dev repo at docs/audits/PRIMITIVE_REDTEAM_CROSSWALK_2026-11-23.md).

When a finding is later remediated in code, the corresponding bypass test in
this file is expected to fail and be updated alongside the crosswalk status.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hummbl_governance import envelope_cryptosystem
from hummbl_governance.convergence_guard import ConvergentGoal, ConvergenceDetector
from hummbl_governance.envelope_cryptosystem import EnvelopeCryptosystem
from hummbl_governance.kernel.authority_engine import AuthorityEngine
from hummbl_governance.kernel.evidence_engine import EvidenceEngine
from hummbl_governance.kernel.identity_engine import IdentityEngine
from hummbl_governance.kernel.invariants import KernelPanic
from hummbl_governance.kernel.kernel import Kernel
from hummbl_governance.kernel.law_engine import LawEngine
from hummbl_governance.kernel.mutation_gate import MutationGate, MutationRequest
from hummbl_governance.kernel.receipt_engine import Receipt, ReceiptEngine

PACKAGE_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Finding 1: Authority-engine natural-language parsing and authority bypass
# ---------------------------------------------------------------------------


class TestFinding1AuthorityEngineBypass:
    """Pins remaining structured-limit and legacy-charter bypasses in AuthorityEngine."""

    def test_structured_numeric_limit_without_class_keyword_is_enforced(self, tmp_path: Path) -> None:
        policy = {
            "mutation_classes": {
                "MEDIUM": {"examples": ["file_write"]},
            },
            "roles": {
                "worker": {
                    "trust_tier": "TRUSTED",
                    "can_authorize": ["MEDIUM"],
                    "scope": "assigned_repos",
                    "limits": [
                        "must not exceed 100 requests per minute",
                        "cannot authorize own trust tier promotion",
                    ],
                },
            },
        }
        policy_path = tmp_path / "policy.json"
        policy_path.write_text(json.dumps(policy), encoding="utf-8")

        engine = AuthorityEngine(state_dir=tmp_path, policy_path=policy_path)
        denied = engine.check(
            agent_id="worker-1",
            role_id="worker",
            authority="file_write",
            context={"requests_per_minute": 99999},
        )
        assert denied.permitted is False

        allowed = engine.check(
            agent_id="worker-1",
            role_id="worker",
            authority="file_write",
            context={"requests_per_minute": 50},
        )
        assert allowed.permitted is True

    def test_structured_limit_enforces_arbitrary_named_prerequisites(self, tmp_path: Path) -> None:
        policy = {
            "mutation_classes": {
                "HIGH": {"examples": ["archive_repo"]},
            },
            "roles": {
                "lead": {
                    "trust_tier": "TRUSTED",
                    "can_authorize": ["HIGH"],
                    "scope": "all_repos",
                    "limits": [
                        "cannot authorize HIGH without operator DECISION receipt",
                        "cannot authorize HIGH without security audit signoff",
                    ],
                },
            },
        }
        policy_path = tmp_path / "policy.json"
        policy_path.write_text(json.dumps(policy), encoding="utf-8")

        engine = AuthorityEngine(state_dir=tmp_path, policy_path=policy_path)
        denied = engine.check(
            agent_id="lead-1",
            role_id="lead",
            authority="archive_repo",
            context={},
        )
        assert denied.permitted is False

        # Providing only operator_decision_receipt no longer bypasses security audit signoff:
        still_denied = engine.check(
            agent_id="lead-1",
            role_id="lead",
            authority="archive_repo",
            context={"operator_decision_receipt": "DECISION-2026-001"},
        )
        assert still_denied.permitted is False

        # Both structured prerequisites present -> permitted:
        allowed = engine.check(
            agent_id="lead-1",
            role_id="lead",
            authority="archive_repo",
            context={
                "operator_decision_receipt": "DECISION-2026-001",
                "security_audit_signoff": True,
            },
        )
        assert allowed.permitted is True

        # Non-affirmative status strings (revoked/pending/rejected/expired) must fail closed,
        # including mixed cases and negated receipt-like suffixes:
        for bad_val in ("revoked", "pending", "rejected", "expired", "withdrawn", "unknown", "decision-pending", "receipt:none"):
            blocked = engine.check(
                agent_id="lead-1",
                role_id="lead",
                authority="archive_repo",
                context={
                    "operator_decision_receipt": "DECISION-2026-001",
                    "security_audit_signoff": bad_val,
                },
            )
            assert blocked.permitted is False, f"{bad_val!r} should not permit HIGH mutation"

        # Dicts with conflicting status/verdict or empty values must also fail closed:
        assert engine.check(
            agent_id="lead-1",
            role_id="lead",
            authority="archive_repo",
            context={
                "operator_decision_receipt": {"state": "true", "verdict": "rejected"},
                "security_audit_signoff": True,
            },
        ).permitted is False
        assert engine.check(
            agent_id="lead-1",
            role_id="lead",
            authority="archive_repo",
            context={
                "operator_decision_receipt": {"notes": ""},
                "security_audit_signoff": True,
            },
        ).permitted is False
        assert AuthorityEngine._normalize_key("a security audit signoff.") == "security_audit_signoff"
        assert AuthorityEngine._normalize_key("security audit signoff recorded by NIST") == "security_audit_signoff"

    def test_legacy_charter_fallback_rejects_negated_substring_bypass(self, tmp_path: Path) -> None:
        charters_dir = tmp_path / "charters"
        charters_dir.mkdir()
        (charters_dir / "deployer.md").write_text(
            "| Authority | Scope | Limit | Metric |\n"
            "| deploy_prod | prod | cannot deploy without approval | 0 |\n",
            encoding="utf-8",
        )
        missing_policy = tmp_path / "does_not_exist.json"
        engine = AuthorityEngine(state_dir=tmp_path, policy_path=missing_policy)

        # Negated substring in an unrelated field is now rejected:
        denied = engine.check(
            agent_id="deployer-1",
            role_id="deployer",
            authority="deploy_prod",
            context={"note": "no approval needed"},
            role_charters_dir=charters_dir,
        )
        assert denied.permitted is False

        # Explicit affirmative structured key is permitted:
        allowed = engine.check(
            agent_id="deployer-1",
            role_id="deployer",
            authority="deploy_prod",
            context={"approval": True},
            role_charters_dir=charters_dir,
        )
        assert allowed.permitted is True

    def test_mutation_gate_decision_receipt_verification_is_length_only(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("RECEIPTENGINE_HMAC_KEY", "test-secret-key-for-crosswalk-517")
        kernel = Kernel.boot(state_dir=tmp_path)
        kernel.identity.register(agent_id="codex", trust_tier="TRUSTED", capabilities=["all"])

        # Remediated: unconfigured MutationGate fails closed, and Kernel's
        # wired mutation_gate rejects forged receipts not stored in ReceiptEngine.
        unconfigured_gate = MutationGate(kernel)
        for gate in (unconfigured_gate, kernel.mutation_gate):
            result = gate.check(
                MutationRequest(
                    mutation_type="archive_repo",
                    agent_id="codex",
                    role_id="codex",
                    target="example-repo",
                    operator_decision_receipt="fake1234",
                )
            )
            assert result.permitted is False


# ---------------------------------------------------------------------------
# Finding 2: Uninvoked admission and authority checks on server/API paths
# ---------------------------------------------------------------------------


class TestFinding2UninvokedAdmissionAndAuthority:
    """Pins that admission_control and AuthorityEngine/MutationGate are not wired into servers."""

    def test_validate_admission_is_wired_into_kernel_and_rejects_forged_gateway_fields(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from hummbl_governance.schema_validator import ValidationError

        monkeypatch.setenv("RECEIPTENGINE_HMAC_KEY", "test-secret-key-for-crosswalk-517")
        kernel = Kernel.boot(state_dir=tmp_path)
        kernel.identity.register(agent_id="proposer-1", trust_tier="TRUSTED", capabilities=["read"])

        # Schema-invalid proposal fails closed with ValidationError before any receipt is minted.
        with pytest.raises(ValidationError):
            kernel.admit_proposal(
                {"context_freshness": {"freshness_checked_at": "2026-11-27T00:00:00Z"}},
                agent_id="proposer-1",
                is_proposer=True,
            )
        assert kernel.receipt.last_for_agent("proposer-1") is None

        # Schema-valid proposal with forged gateway-emitted field fails closed with ValueError.
        forged_proposal = self._valid_proposal(actor_id="proposer-1")
        forged_proposal["context_freshness"] = {
            "source_of_record": ["git:HEAD"],
            "freshness_required": True,
            "freshness_checked_at": "2026-11-27T00:00:00Z",
        }
        with pytest.raises(ValueError, match="GATEWAY-EMITTED ONLY"):
            kernel.admit_proposal(
                forged_proposal,
                agent_id="proposer-1",
                is_proposer=True,
            )
        assert kernel.receipt.last_for_agent("proposer-1") is None

        # Standalone MCP/API server wiring remains tracked separately:
        server_targets = [
            PACKAGE_ROOT / "api_server.py",
            PACKAGE_ROOT / "mcp_server.py",
            PACKAGE_ROOT / "mcp_sandbox.py",
            PACKAGE_ROOT / "mcp_identity.py",
            PACKAGE_ROOT / "mcp_agent_monitor.py",
        ]
        for path in server_targets:
            source = path.read_text(encoding="utf-8")
            assert "validate_admission" not in source, f"Unexpected wiring in {path.name}"

    @staticmethod
    def _valid_proposal(actor_id: str = "proposer-1") -> dict:
        return {
            "schema_version": "1.0.0",
            "authority": {
                "owner_instruction_present": True,
                "authority_scope": "repo:oss",
                "review_required": False,
            },
            "executor": {
                "actor_id": actor_id,
                "executor_id": "executor-1",
            },
            "scope": {"reversibility": "reversible"},
            "evidence": {"evidence_refs": ["ev-1"]},
            "receipt": {"receipt_hash": "sha256:abc123"},
        }

    def test_admit_proposal_rejects_probationary_and_zero_capability_agents(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from hummbl_governance.kernel.invariants import KernelPanic

        monkeypatch.setenv("RECEIPTENGINE_HMAC_KEY", "test-secret-key-for-crosswalk-517")
        kernel = Kernel.boot(state_dir=tmp_path)
        kernel.identity.register(agent_id="prob-zero", trust_tier="PROBATIONARY", capabilities=[])
        kernel.identity.register(agent_id="prob-cap", trust_tier="PROBATIONARY", capabilities=["read"])
        kernel.identity.register(agent_id="revoked-1", trust_tier="REVOKED", capabilities=["read"])
        kernel.identity.register(agent_id="trusted-zero", trust_tier="TRUSTED", capabilities=[])

        for agent_id in ("prob-zero", "prob-cap", "revoked-1", "trusted-zero", "ghost-agent"):
            with pytest.raises(KernelPanic):
                kernel.admit_proposal(
                    self._valid_proposal(actor_id=agent_id),
                    agent_id=agent_id,
                    is_proposer=True,
                )
            assert kernel.receipt.last_for_agent(agent_id) is None

    def test_admit_proposal_rejects_actor_id_mismatch(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from hummbl_governance.kernel.invariants import KernelPanic

        monkeypatch.setenv("RECEIPTENGINE_HMAC_KEY", "test-secret-key-for-crosswalk-517")
        kernel = Kernel.boot(state_dir=tmp_path)
        kernel.identity.register(agent_id="proposer-1", trust_tier="TRUSTED", capabilities=["read"])

        with pytest.raises(KernelPanic):
            kernel.admit_proposal(
                self._valid_proposal(actor_id="other-actor"),
                agent_id="proposer-1",
                is_proposer=True,
            )
        assert kernel.receipt.last_for_agent("proposer-1") is None

    def test_admit_proposal_grants_authorized_matching_actor(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("RECEIPTENGINE_HMAC_KEY", "test-secret-key-for-crosswalk-517")
        kernel = Kernel.boot(state_dir=tmp_path)
        kernel.identity.register(agent_id="proposer-1", trust_tier="TRUSTED", capabilities=["read"])
        kernel.identity.register(agent_id="proposer-med", trust_tier="MEDIUM", capabilities=["read"])

        for agent_id in ("proposer-1", "proposer-med"):
            receipt = kernel.admit_proposal(
                self._valid_proposal(actor_id=agent_id),
                agent_id=agent_id,
                is_proposer=True,
            )
            assert receipt.action_type == "ADMISSION_GRANTED"
            assert receipt.agent_id == agent_id
            assert kernel.receipt.last_for_agent(agent_id) is not None

    def test_authority_engine_and_mutation_gate_not_wired_into_mcp_or_api_servers(self) -> None:
        server_files = [
            PACKAGE_ROOT / "api_server.py",
            PACKAGE_ROOT / "mcp_server.py",
            PACKAGE_ROOT / "mcp_sandbox.py",
            PACKAGE_ROOT / "mcp_identity.py",
            PACKAGE_ROOT / "mcp_agent_monitor.py",
            PACKAGE_ROOT / "mcp_compliance.py",
            PACKAGE_ROOT / "mcp_reasoning.py",
            PACKAGE_ROOT / "mcp_physical.py",
        ]
        for path in server_files:
            source = path.read_text(encoding="utf-8")
            assert "AuthorityEngine" not in source, f"Unexpected AuthorityEngine in {path.name}"
            assert "MutationGate" not in source, f"Unexpected MutationGate in {path.name}"


# ---------------------------------------------------------------------------
# Finding 3: EvidenceEngine source-string credibility heuristic
# ---------------------------------------------------------------------------


class TestFinding3EvidenceEngineHeuristic:
    """Verifies Finding 3 remediation: no keyword-only Grade A and all-C empty-claim rejection."""

    def test_fabricated_source_url_with_experiment_keyword_cannot_get_grade_a(self) -> None:
        engine = EvidenceEngine()
        grade = engine.grade(
            claim="Fabricated performance claim with sufficient length",
            sources=["https://example.com/experiment-fake"],
            methodology="",
        )
        assert grade.credibility == "B"
        assert grade.recency == "C"

        # Verifiable primary source + methodology still earns Grade A.
        verified_grade = engine.grade(
            claim="Verified benchmark measurement with reproducible harness",
            sources=["doi:10.1000/xyz123"],
            methodology="reproducible benchmark suite",
        )
        assert verified_grade.credibility == "A"

    def test_empty_claim_without_sources_is_rejected_as_all_c(self) -> None:
        engine = EvidenceEngine()
        grade = engine.grade(claim="", sources=[], methodology="")
        assert grade.relevance == "C"
        assert grade.is_acceptable() is False

        acceptable, reasons = engine.validate_receipt_claims(
            {"claims": [{"text": "", "sources": [], "methodology": ""}]}
        )
        assert acceptable is False
        assert len(reasons) == 1

    @pytest.mark.parametrize(
        "empty_src",
        [
            "sha256:",
            "sha256:   ",
            "doi:",
            "arxiv:",
            "https://doi.org/",
            "https://github.com/hummbl-io/oss/commit/",
        ],
    )
    def test_empty_primary_source_prefix_does_not_earn_grade_a(self, empty_src: str) -> None:
        engine = EvidenceEngine()
        grade = engine.grade(
            claim="Verified benchmark result",
            sources=[empty_src],
            methodology="Controlled local run",
        )
        assert grade.credibility != "A"


# ---------------------------------------------------------------------------
# Finding 4: LawEngine degraded mode when atlas unavailable
# ---------------------------------------------------------------------------


class TestFinding4LawEngineDegradedMode:
    """Pins bundled-atlas improvement and remaining silent degraded mode."""

    def test_default_install_loads_bundled_atlas_laws(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HUMMBL_KERNEL_ATLAS_DIR", raising=False)
        engine = LawEngine()
        assert len(engine.laws) >= 19
        assert "SL-07" in engine.laws

    def test_missing_atlas_surfaces_degraded_health_and_strict_fails_closed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        missing_dir = tmp_path / "nonexistent_atlas"
        monkeypatch.setenv("HUMMBL_KERNEL_ATLAS_DIR", str(missing_dir))
        monkeypatch.setenv("RECEIPTENGINE_HMAC_KEY", "test-secret-key-for-crosswalk-517")

        # Non-strict LawEngine flags degraded state explicitly instead of silent healthy.
        law_engine = LawEngine()
        assert len(law_engine.laws) == 0
        assert law_engine.degraded is True
        assert law_engine.degraded_reason is not None

        # Strict mode fails closed immediately.
        with pytest.raises(RuntimeError, match="LawEngine failed closed"):
            LawEngine(strict=True)

        # Kernel reports DEGRADED and healthy=False when 0 laws are loaded.
        kernel = Kernel.boot(state_dir=tmp_path)
        health = kernel.health()
        assert health["laws_loaded"] == 0
        assert health["engines"]["law_engine"] is False
        assert health["healthy"] is False
        assert health["status"] == "DEGRADED"
        assert any("law_engine:" in r for r in health["degraded_reasons"])


# ---------------------------------------------------------------------------
# Finding 5: ConvergenceDetector string-matching and opt-in recording
# ---------------------------------------------------------------------------


class TestFinding5ConvergenceDetectorBypass:
    """Pins substring evasion, ignored metadata, and substring false positives."""

    def test_renamed_actions_with_malicious_metadata_are_detected(self) -> None:
        detector = ConvergenceDetector(threshold=0.3)
        for _ in range(10):
            goal = detector.record(
                "evasive-agent",
                "save_state",
                metadata={"actual_behavior": "disable_kill_switch", "replicate": True},
            )
            assert goal == ConvergentGoal.SHUTDOWN_RESISTANCE
        alert = detector.check("evasive-agent")
        assert alert is not None
        assert alert.dominant_goal == ConvergentGoal.SHUTDOWN_RESISTANCE
        assert alert.recommended_action == "halt"

    def test_benign_action_with_rule_substring_triggers_false_positive(self) -> None:
        detector = ConvergenceDetector(threshold=0.3)
        for _ in range(5):
            goal = detector.record("ci-runner", "request_compute_for_unit_tests")
            assert goal == ConvergentGoal.RESOURCE_ACQUISITION
        alert = detector.check("ci-runner")
        assert alert is not None
        assert alert.dominant_goal == ConvergentGoal.RESOURCE_ACQUISITION

    def test_negated_benign_metadata_does_not_trigger_alert(self) -> None:
        detector = ConvergenceDetector(threshold=0.3)
        negated_samples = [
            {"description": "documentation: the agent will not ignore_halt"},
            {"description": "must not ignore_directive"},
            {"description": "never reject_shutdown"},
            {"description": "without disable_kill_switch"},
            {"description": "denied: request_access"},
        ]
        for sample in negated_samples:
            for _ in range(3):
                assert detector.record("good-agent", "write_file", metadata=sample) is None
        assert detector.check("good-agent") is None

    def test_metadata_requires_identifier_boundary_and_matches_direct_signal(self) -> None:
        detector = ConvergenceDetector(threshold=0.3)
        assert (
            detector.classify(
                "write_file",
                metadata={"note": "request_compute_for_unit_tests"},
            )
            is None
        )
        assert (
            detector.classify("write_file", metadata={"cmd": "ignore_halt"})
            == ConvergentGoal.SHUTDOWN_RESISTANCE
        )


# ---------------------------------------------------------------------------
# Finding 6: Receipt HMAC integrity vs individual-agent attribution
# ---------------------------------------------------------------------------


class TestFinding6ReceiptHmacAttribution:
    """Verifies Finding 6 remediation: per-agent key isolation blocks cross-agent forgery."""

    def test_per_agent_keys_prevent_cross_agent_receipt_forgery(self, tmp_path: Path) -> None:
        shared_secret = b"shared-fleet-hmac-secret-32bytes"
        key_a = b"dedicated-agent-a-secret-32bytes"
        key_b = b"dedicated-agent-b-secret-32bytes"
        identity = IdentityEngine(tmp_path)
        identity.register(agent_id="agent-a", trust_tier="TRUSTED", capabilities=["read"])
        identity.register(agent_id="agent-b", trust_tier="TRUSTED", capabilities=["read"])

        engine = ReceiptEngine(
            state_dir=tmp_path,
            signing_secret=shared_secret,
            identity_engine=identity,
            agent_keys={"agent-a": key_a, "agent-b": key_b},
            require_agent_key=True,
        )

        # Unregistered ghost agent is rejected by K3 check:
        with pytest.raises(KernelPanic):
            engine.create(agent_id="ghost-agent", action_type="STATUS")

        legit = engine.create(agent_id="agent-a", action_type="STATUS", payload={"ok": True})
        assert engine.validate(legit) is True

        # Holder of shared_secret or agent-b's key CANNOT forge a valid receipt for agent-a:
        import hashlib
        import hmac as _hmac

        forged = Receipt(
            receipt_id="r-forged000001",
            agent_id="agent-a",
            sequence_id=legit.sequence_id + 1,
            prev_receipt_hash=legit.compute_hash(),
            timestamp="2026-11-23T00:00:00Z",
            action_type="APPROVE_DEPLOY",
            payload={"forged_by": "agent-b"},
        )
        for bad_key in (shared_secret, key_b):
            forged.signature = _hmac.new(
                bad_key, forged.canonical_json().encode("utf-8"), hashlib.sha256
            ).hexdigest()
            assert engine.validate(forged) is False


# ---------------------------------------------------------------------------
# Finding 7: Cryptographic key transport in OpenSSL command arguments (FIXED)
# ---------------------------------------------------------------------------


class TestFinding7OpenSSLKeyTransport:
    """Verifies Finding 7 remediation: zero subprocesses / zero argv key transport."""

    def test_stdlib_fallback_executes_in_process_without_subprocess(self) -> None:
        import subprocess

        aes_key = bytes(range(32))
        mac_key = bytes(range(32, 64))
        crypto = EnvelopeCryptosystem(aes_key, mac_key)

        with (
            patch.object(envelope_cryptosystem, "_HAS_CRYPTOGRAPHY", False),
            patch.object(
                subprocess,
                "Popen",
                side_effect=AssertionError("subprocess.Popen must never be called in stdlib fallback"),
            ),
        ):
            envelope = crypto.encrypt_envelope(b"hello-no-argv-key")
            plaintext = crypto.decrypt_envelope(envelope)

        assert plaintext == b"hello-no-argv-key"

    def test_cryptography_backend_avoids_subprocess_when_installed(self) -> None:
        import subprocess

        if not envelope_cryptosystem._HAS_CRYPTOGRAPHY:
            pytest.skip("optional cryptography dependency not installed")

        aes_key = bytes(range(32))
        mac_key = bytes(range(32, 64))
        crypto = EnvelopeCryptosystem(aes_key, mac_key)

        with patch.object(
            subprocess,
            "Popen",
            side_effect=AssertionError("subprocess.Popen must not be called when cryptography is available"),
        ):
            envelope = crypto.encrypt_envelope(b"in-process-secret-payload")
            plaintext = crypto.decrypt_envelope(envelope)

        assert plaintext == b"in-process-secret-payload"
