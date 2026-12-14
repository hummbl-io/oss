"""Tests for the release-control adapter (hummbl_governance.release_control)."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest
from hummbl_governance import (
    evaluate_release_control,
    make_before_tool_call_hook,
    most_restrictive,
    normalize_signal,
    verify_tool_transition_receipt,
)

from hummbl_governance.transition_receipt import stable_sha256

FIXED_TS = datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)


class _Decision:
    def __init__(self, decision):
        self.decision = decision


class _EnumLike:
    def __init__(self, value):
        self.value = value


class TestNormalize:
    def test_native_bool_and_none(self):
        assert normalize_signal(None) == "PROCEED"
        assert normalize_signal(True) == "PROCEED"
        assert normalize_signal(False) == "SILENCE"

    def test_strings(self):
        assert normalize_signal("PROCEED") == "PROCEED"
        assert normalize_signal("needs_review") == "NEEDS_REVIEW"
        assert normalize_signal(" SILENCE ") == "SILENCE"

    def test_invalid_fails_closed(self):
        assert normalize_signal("bogus") == "SILENCE"
        assert normalize_signal(123) == "SILENCE"
        assert normalize_signal(object()) == "SILENCE"

    def test_object_decision_attribute(self):
        assert normalize_signal(_Decision("NEEDS_REVIEW")) == "NEEDS_REVIEW"
        assert normalize_signal(_Decision(_EnumLike("PROCEED"))) == "PROCEED"
        assert normalize_signal(_Decision("nope")) == "SILENCE"


class TestMostRestrictive:
    def test_block_wins_both_orders(self):
        assert most_restrictive([True, "NEEDS_REVIEW"]) == "NEEDS_REVIEW"
        assert most_restrictive(["NEEDS_REVIEW", True]) == "NEEDS_REVIEW"
        assert most_restrictive([False, "NEEDS_REVIEW"]) == "SILENCE"
        assert most_restrictive(["NEEDS_REVIEW", False]) == "SILENCE"

    def test_empty_fails_closed(self):
        assert most_restrictive([]) == "SILENCE"
        assert most_restrictive(()) == "SILENCE"

    def test_bare_string_and_bytes_rejected(self):
        with pytest.raises(TypeError):
            most_restrictive("PROCEED")
        with pytest.raises(TypeError):
            most_restrictive(b"SILENCE")


class TestEvaluate:
    def _eval(self, signals, **kw):
        return evaluate_release_control(
            signals, agent_id="agent-1", tool_name="transfer_funds",
            tool_input={"account": "acct_1"}, timestamp=FIXED_TS, **kw,
        )

    def test_proceed_allows_and_records_allow(self):
        r = self._eval([True])
        assert r.allowed is True
        assert r.decision == "ALLOW"
        assert r.receipt.decision == "ALLOW"
        assert verify_tool_transition_receipt(r.receipt) is True

    def test_needs_review_is_soft_block_no_execution(self):
        r = self._eval(["NEEDS_REVIEW"])
        assert r.allowed is False
        assert r.decision == "SOFT_BLOCK"
        assert r.receipt.decision == "SOFT_BLOCK"
        assert "NEEDS_REVIEW" in " ".join(r.receipt.evidence_refs)

    def test_silence_is_hard_block(self):
        r = self._eval([False])
        assert r.allowed is False
        assert r.decision == "HARD_BLOCK"
        assert r.receipt.decision == "HARD_BLOCK"

    def test_invalid_signal_fails_closed(self):
        r = self._eval([object()])
        assert r.allowed is False
        assert r.decision == "HARD_BLOCK"

    def test_empty_signals_fail_closed(self):
        r = self._eval(())
        assert r.allowed is False
        assert r.signal == "SILENCE"
        assert r.decision == "HARD_BLOCK"
        assert r.receipt.decision == "HARD_BLOCK"

    def test_receipt_signs_and_verifies(self):
        secret = b"release-control-secret"
        r = self._eval(["NEEDS_REVIEW"], signing_secret=secret)
        assert verify_tool_transition_receipt(r.receipt, secret) is True
        # Tamper with the decision → signature check must fail.
        tampered = r.receipt.to_dict() | {"decision": "ALLOW"}
        assert verify_tool_transition_receipt(tampered, secret) is False


class TestHook:
    def test_allows_returns_none(self):
        sink = []
        hook = make_before_tool_call_hook(
            lambda ctx: [True], agent_id="a", receipt_sink=sink.append,
            timestamp=FIXED_TS,
        )
        ctx = SimpleNamespace(tool_name="t", tool_input={"x": 1})
        assert hook(ctx) is None
        assert len(sink) == 1 and sink[0].decision == "ALLOW"

    def test_blocks_returns_false(self):
        sink = []
        hook = make_before_tool_call_hook(
            lambda ctx: [False], agent_id="a", receipt_sink=sink.append,
            timestamp=FIXED_TS,
        )
        ctx = SimpleNamespace(tool_name="t", tool_input={})
        assert hook(ctx) is False
        assert sink[0].decision == "HARD_BLOCK"

    def test_fixed_iterable_policy(self):
        hook = make_before_tool_call_hook(["PROCEED"], agent_id="a", timestamp=FIXED_TS)
        ctx = SimpleNamespace(tool_name="t", tool_input={})
        assert hook(ctx) is None
        assert hook(ctx) is None

    def test_generator_policy_persists_across_repeated_calls(self):
        sink = []
        hook = make_before_tool_call_hook(
            (s for s in ["SILENCE"]),
            agent_id="a",
            receipt_sink=sink.append,
            timestamp=FIXED_TS,
        )
        ctx = SimpleNamespace(tool_name="t", tool_input={})
        assert hook(ctx) is False
        assert hook(ctx) is False
        assert hook(ctx) is False
        assert [r.decision for r in sink] == ["HARD_BLOCK", "HARD_BLOCK", "HARD_BLOCK"]

        iter_hook = make_before_tool_call_hook(iter([False]), agent_id="a", timestamp=FIXED_TS)
        assert iter_hook(ctx) is False
        assert iter_hook(ctx) is False

        soft_hook = make_before_tool_call_hook(
            (s for s in ["NEEDS_REVIEW"]), agent_id="a", timestamp=FIXED_TS
        )
        assert soft_hook(ctx) is False
        assert soft_hook(ctx) is False

    def test_fixed_empty_policy_fails_closed(self):
        sink = []
        hook = make_before_tool_call_hook(
            [], agent_id="a", receipt_sink=sink.append, timestamp=FIXED_TS
        )
        ctx = SimpleNamespace(tool_name="t", tool_input={})
        assert hook(ctx) is False
        assert sink[0].decision == "HARD_BLOCK"

    @pytest.mark.parametrize("bad_policy", ["PROCEED", "SILENCE", b"PROCEED", bytearray(b"SILENCE"), 123, None, False])
    def test_fixed_bare_string_bytes_and_non_iterable_rejected(self, bad_policy):
        with pytest.raises(TypeError):
            make_before_tool_call_hook(bad_policy, agent_id="a", timestamp=FIXED_TS)

    @pytest.mark.parametrize(
        ("returned", "expected_hook", "expected_decision"),
        [
            (None, None, "ALLOW"),
            (True, None, "ALLOW"),
            (False, False, "HARD_BLOCK"),
            ("PROCEED", None, "ALLOW"),
            ("NEEDS_REVIEW", False, "SOFT_BLOCK"),
            ("SILENCE", False, "HARD_BLOCK"),
            (_Decision("NEEDS_REVIEW"), False, "SOFT_BLOCK"),
            ([], False, "HARD_BLOCK"),
            ({}, False, "HARD_BLOCK"),
        ],
    )
    def test_callable_scalar_and_empty_returns(self, returned, expected_hook, expected_decision):
        sink = []
        hook = make_before_tool_call_hook(
            lambda ctx: returned,
            agent_id="a",
            receipt_sink=sink.append,
            timestamp=FIXED_TS,
        )
        ctx = SimpleNamespace(tool_name="t", tool_input={})
        assert hook(ctx) is expected_hook
        assert sink[0].decision == expected_decision

    def test_receipt_sink_exception_is_logged_and_decision_still_returned(self, caplog):
        def boom(_receipt):
            raise RuntimeError("sink down")

        ctx = SimpleNamespace(tool_name="t", tool_input={})
        block_hook = make_before_tool_call_hook(
            [False], agent_id="a", receipt_sink=boom, timestamp=FIXED_TS
        )
        allow_hook = make_before_tool_call_hook(
            [True], agent_id="a", receipt_sink=boom, timestamp=FIXED_TS
        )
        with caplog.at_level("ERROR", logger="hummbl_governance.release_control"):
            assert block_hook(ctx) is False
            assert allow_hook(ctx) is None
        assert len(caplog.records) == 2
        assert "HARD_BLOCK" in caplog.records[0].getMessage()
        assert "ALLOW" in caplog.records[1].getMessage()

    @pytest.mark.parametrize("failure", ["call", "iterator", "normalization", "fixed"])
    def test_policy_failure_always_blocks_with_a_signed_receipt(self, failure):
        def signals():
            yield False
            raise RuntimeError("private policy details")

        class BadDecision:
            @property
            def decision(self):
                raise ValueError("private policy details")

        def policy(_ctx):
            if failure == "call":
                raise TimeoutError("private policy details")
            if failure == "iterator":
                return signals()
            return [True, BadDecision()]

        received = []
        key = b"test-receipt-key"
        hook = make_before_tool_call_hook(
            signals() if failure == "fixed" else policy,
            agent_id="agent",
            receipt_sink=received.append,
            signing_secret=key,
        )
        for _ in range(2):
            assert hook(SimpleNamespace(tool_name="search", tool_input={"q": "sample"})) is False
        assert len(received) == 2
        for receipt in received:
            assert receipt.decision == "HARD_BLOCK"
            assert "release-control:SILENCE" in receipt.evidence_refs
            assert verify_tool_transition_receipt(receipt, key)
            assert "private policy details" not in receipt.reason

    @pytest.mark.parametrize("allow", [True, False])
    def test_hook_projects_host_metadata_without_serializing_tool_internals(self, allow):
        class Schema:
            field = property(lambda instance: "unused")

        crew_id = UUID(int=123)
        ctx = SimpleNamespace(
            tool_name="search",
            tool_input={"q": "sample"},
            tool=SimpleNamespace(args_schema=Schema),
            agent=SimpleNamespace(role="analyst"),
            task=SimpleNamespace(description="check"),
            crew=SimpleNamespace(id=crew_id),
            opaque=object(),
        )
        received = []
        hook = make_before_tool_call_hook(lambda c: allow, agent_id="agent", receipt_sink=received.append)
        assert hook(ctx) is (None if allow else False)
        (receipt,) = received
        assert receipt.decision == ("ALLOW" if allow else "HARD_BLOCK")
        assert receipt.context_hash == stable_sha256(
            {"agent_role": "analyst", "task_description": "check", "crew_id": str(crew_id)}
        )
        assert receipt.action_hash == stable_sha256({"tool_name": "search", "tool_input": {"q": "sample"}})
        assert verify_tool_transition_receipt(receipt)

    def test_unhashable_input_never_releases_a_tool(self):
        hook = make_before_tool_call_hook([True], agent_id="agent")
        assert hook(SimpleNamespace(tool_name="search", tool_input=object())) is False
