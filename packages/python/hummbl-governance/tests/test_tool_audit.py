"""Tests for hummbl_governance.tool_audit."""

import tempfile
import threading

from hummbl_governance import (
    AuditLog,
    build_tool_transition_receipt,
    normalize_tool_input,
)
from hummbl_governance.capability_fence import CapabilityDenied, CapabilityFence
from hummbl_governance.tool_audit import ToolCallAuditor


class TestToolCallAuditor:
    """Test end-to-end tool-call audit behavior."""

    def test_wrap_success_logs_system_event(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-1",
                task_id="task-1",
                capability_fence=CapabilityFence(allowed=["tool:search"]),
            )

            try:

                def search_tool(query: str) -> dict[str, str]:
                    return {"q": query}

                audited_search = auditor.wrap("search", search_tool)
                result = audited_search("runtime governance")
                assert result == {"q": "runtime governance"}

                entries = list(log.query_by_intent("intent-1", tuple_type="SYSTEM"))
                assert len(entries) == 2
                pre = entries[0]
                post = entries[1]
                assert pre.tuple_data["event"] == "tool_transition"
                assert pre.tuple_data["phase"] == "authorization"
                assert pre.tuple_data["tool_name"] == "search"
                assert pre.tuple_data["outcome"] == "ok"
                assert pre.tuple_data["status"] == "authorization_granted"
                assert pre.tuple_data["decision"] == "allow"
                assert pre.tuple_data["terminal_outcome"] is None
                assert pre.tuple_data["action_hash"].startswith("sha256:")
                assert pre.tuple_data["context_hash"].startswith("sha256:")
                assert pre.tuple_data["transition_id"] == post.tuple_data["transition_id"]

                assert post.tuple_data["event"] == "tool_call"
                assert post.tuple_data["phase"] == "execution"
                assert post.tuple_data["tool_name"] == "search"
                assert post.tuple_data["outcome"] == "ok"
                assert post.tuple_data["status"] == "success"
                assert post.tuple_data["terminal_outcome"] == "executed"
                assert post.tuple_data["error_type"] is None
                assert post.tuple_data["capability"] == "tool:search"
                assert post.tuple_data["duration_ms"] >= 0
            finally:
                log.close()

    def test_wrap_denied_tool_is_blocked_and_logged(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-1",
                task_id="task-1",
                capability_fence=CapabilityFence(allowed=["tool:search"]),
            )
            called = False

            def blocked_tool():
                nonlocal called
                called = True
                return "should not run"

            try:
                audited = auditor.wrap("secret", blocked_tool, capability="tool:secret")
                try:
                    audited()
                    assert False, "Expected CapabilityDenied"
                except CapabilityDenied:
                    pass

                assert called is False
                entries = list(log.query_by_intent("intent-1", tuple_type="SYSTEM"))
                assert len(entries) == 2
                pre = entries[0]
                post = entries[1]
                assert pre.tuple_data["event"] == "tool_transition"
                assert pre.tuple_data["outcome"] == "denied"
                assert pre.tuple_data["status"] == "blocked_by_capability"
                assert pre.tuple_data["decision"] == "deny"
                assert pre.tuple_data["terminal_outcome"] == "blocked"
                assert pre.tuple_data["transition_id"] == post.tuple_data["transition_id"]
                assert post.tuple_data["event"] == "tool_call"
                assert post.tuple_data["phase"] == "execution"
                assert post.tuple_data["outcome"] == "denied"
                assert post.tuple_data["status"] == "blocked_by_capability"
                assert post.tuple_data["error_type"] == "CapabilityDenied"
                assert post.tuple_data["terminal_outcome"] == "blocked"
            finally:
                log.close()

    def test_wrap_error_is_logged_and_rethrown(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-1",
                task_id="task-1",
            )

            try:

                def failing_tool():
                    raise ValueError("tool failure")

                audited = auditor.wrap("failing", failing_tool)
                try:
                    audited()
                    assert False, "Expected ValueError"
                except ValueError:
                    pass

                entries = list(log.query_by_intent("intent-1", tuple_type="SYSTEM"))
                assert len(entries) == 2
                pre = entries[0]
                post = entries[1]
                assert pre.tuple_data["event"] == "tool_transition"
                assert pre.tuple_data["outcome"] == "ok"
                assert pre.tuple_data["status"] == "authorization_granted"
                assert pre.tuple_data["transition_id"] == post.tuple_data["transition_id"]
                assert post.tuple_data["event"] == "tool_call"
                assert post.tuple_data["outcome"] == "error"
                assert post.tuple_data["status"] == "failed"
                assert post.tuple_data["error_type"] == "ValueError"
                assert post.tuple_data["terminal_outcome"] == "failed_after_execution"
            finally:
                log.close()

    def test_threaded_tool_calls_log_all_events(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-1",
                task_id="task-1",
            )
            counter = 0
            lock = threading.Lock()

            try:

                def count_tool():
                    nonlocal counter
                    with lock:
                        counter += 1
                    return counter

                audited = auditor.wrap("count", count_tool)
                errors: list[Exception] = []

                def worker():
                    try:
                        for _ in range(20):
                            audited()
                    except Exception as exc:
                        errors.append(exc)

                threads = [threading.Thread(target=worker) for _ in range(4)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()

                assert errors == []
                assert counter == 80
                entries = list(log.query_by_intent("intent-1", tuple_type="SYSTEM"))
                assert len(entries) == 160
            finally:
                log.close()


class TestActionHashParity:
    """Verify ToolCallAuditor emits the same action_hash schema as transition_receipt."""

    def test_action_hash_and_context_hash_match_transition_receipt_for_kwargs_and_single_dict(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-parity-1",
                task_id="task-parity-1",
                capability_fence=CapabilityFence(allowed=["tool:search"]),
            )
            try:
                ctx = {"task": "research"}
                receipt = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="search",
                    tool_input={"q": "sample"},
                    context=ctx,
                )

                audited_kw = auditor.wrap("search", lambda *, q: {"q": q}, context=ctx)
                audited_kw(q="sample")

                audited_dict = auditor.wrap("search", lambda payload: payload, context=ctx)
                audited_dict({"q": "sample"})

                entries = list(log.query_by_intent("intent-parity-1", tuple_type="SYSTEM"))
                assert len(entries) == 4
                for entry in entries:
                    assert entry.tuple_data["action_hash"] == receipt.action_hash
                    assert entry.tuple_data["context_hash"] == receipt.context_hash
            finally:
                log.close()

    def test_action_hash_matches_transition_receipt_for_scalar_and_zero_args(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-parity-2",
                task_id="task-parity-2",
            )
            try:
                scalar_receipt = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="search",
                    tool_input="runtime governance",
                )
                zero_receipt = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="ping",
                    tool_input={},
                )

                audited_search = auditor.wrap("search", lambda query: query)
                audited_search("runtime governance")

                audited_ping = auditor.wrap("ping", lambda: "pong")
                audited_ping()

                entries = list(log.query_by_intent("intent-parity-2", tuple_type="SYSTEM"))
                assert len(entries) == 4
                assert entries[0].tuple_data["action_hash"] == scalar_receipt.action_hash
                assert entries[1].tuple_data["action_hash"] == scalar_receipt.action_hash
                assert entries[0].tuple_data["context_hash"] == scalar_receipt.context_hash
                assert entries[2].tuple_data["action_hash"] == zero_receipt.action_hash
                assert entries[3].tuple_data["action_hash"] == zero_receipt.action_hash
                assert entries[2].tuple_data["context_hash"] == zero_receipt.context_hash
            finally:
                log.close()

    def test_action_hash_matches_transition_receipt_for_multi_and_mixed_args(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-parity-3",
                task_id="task-parity-3",
            )
            try:
                multi_receipt = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="add",
                    tool_input=normalize_tool_input((1, 2)),
                )
                mixed_receipt = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="add",
                    tool_input=normalize_tool_input((1,), {"b": 2}),
                )

                audited_add = auditor.wrap("add", lambda a, b=0: a + b)
                assert audited_add(1, 2) == 3
                assert audited_add(1, b=2) == 3

                entries = list(log.query_by_intent("intent-parity-3", tuple_type="SYSTEM"))
                assert len(entries) == 4
                assert entries[0].tuple_data["action_hash"] == multi_receipt.action_hash
                assert entries[1].tuple_data["action_hash"] == multi_receipt.action_hash
                assert entries[2].tuple_data["action_hash"] == mixed_receipt.action_hash
                assert entries[3].tuple_data["action_hash"] == mixed_receipt.action_hash
            finally:
                log.close()

    def test_action_hash_matches_on_denied_and_failing_calls(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-parity-4",
                task_id="task-parity-4",
                capability_fence=CapabilityFence(allowed=["tool:failing"]),
            )
            try:
                denied_receipt = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="blocked_tool",
                    tool_input={"target": "prod"},
                )
                audited_denied = auditor.wrap(
                    "blocked_tool",
                    lambda *, target: target,
                    capability="tool:blocked_tool",
                )
                try:
                    audited_denied(target="prod")
                    assert False, "Expected CapabilityDenied"
                except CapabilityDenied:
                    pass

                failing_receipt = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="failing",
                    tool_input={"target": "staging"},
                )

                def boom(*, target: str) -> None:
                    raise ValueError(f"boom:{target}")

                audited_failing = auditor.wrap("failing", boom)
                try:
                    audited_failing(target="staging")
                    assert False, "Expected ValueError"
                except ValueError:
                    pass

                entries = list(log.query_by_intent("intent-parity-4", tuple_type="SYSTEM"))
                assert len(entries) == 4
                assert entries[0].tuple_data["action_hash"] == denied_receipt.action_hash
                assert entries[1].tuple_data["action_hash"] == denied_receipt.action_hash
                assert entries[2].tuple_data["action_hash"] == failing_receipt.action_hash
                assert entries[3].tuple_data["action_hash"] == failing_receipt.action_hash
            finally:
                log.close()

    def test_action_hash_detects_tampered_arguments(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-tamper",
                task_id="task-tamper",
            )
            try:
                authorized = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="search",
                    tool_input={"q": "sample"},
                )
                audited = auditor.wrap("search", lambda *, q: q)
                audited(q="tampered")

                entries = list(log.query_by_intent("intent-tamper", tuple_type="SYSTEM"))
                assert len(entries) == 2
                assert entries[0].tuple_data["action_hash"] != authorized.action_hash
                assert entries[1].tuple_data["action_hash"] == entries[0].tuple_data["action_hash"]
            finally:
                log.close()

    def test_custom_input_extractor_and_signature_error_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-extractor",
                task_id="task-extractor",
            )
            try:
                receipt = build_tool_transition_receipt(
                    agent_id="researcher",
                    tool_name="read_file",
                    tool_input={"path": "/tmp/a.txt"},
                )
                audited = auditor.wrap(
                    "read_file",
                    lambda path, mode="r": f"{path}:{mode}",
                    input_extractor=lambda path, mode="r": {"path": path},
                )
                assert audited("/tmp/a.txt", mode="rb") == "/tmp/a.txt:rb"

                bad_extractor = auditor.wrap(
                    "read_file",
                    lambda path: path,
                    input_extractor=lambda only_one, missing_second: {"path": only_one},
                )
                assert bad_extractor("/tmp/b.txt") == "/tmp/b.txt"

                entries = list(log.query_by_intent("intent-extractor", tuple_type="SYSTEM"))
                assert len(entries) == 4
                assert entries[0].tuple_data["action_hash"] == receipt.action_hash
                assert entries[1].tuple_data["action_hash"] == receipt.action_hash
                assert entries[2].tuple_data["action_hash"].startswith("sha256:")
                assert entries[2].tuple_data["action_hash"] != receipt.action_hash
            finally:
                log.close()

    def test_unhashable_argument_falls_back_with_hash_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-unhashable",
                task_id="task-unhashable",
            )
            try:
                marker = object()
                audited = auditor.wrap("opaque", lambda obj: obj is marker)
                assert audited(marker) is True

                entries = list(log.query_by_intent("intent-unhashable", tuple_type="SYSTEM"))
                assert len(entries) == 2
                assert entries[0].tuple_data["action_hash"].startswith("sha256:")
                assert "hash_error" in entries[0].tuple_data
                assert "Unsupported receipt preimage type" in entries[0].tuple_data["hash_error"]
                assert entries[1].tuple_data["outcome"] == "ok"
            finally:
                log.close()
