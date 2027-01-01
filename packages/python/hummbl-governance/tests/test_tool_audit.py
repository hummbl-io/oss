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

    def test_custom_input_extractor_and_arity_mismatch_vs_callback_exceptions(self):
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

                # 1. Arity / signature mismatch (binding fails before callback body runs)
                arity_extractor = auditor.wrap(
                    "read_file",
                    lambda path: path,
                    input_extractor=lambda only_one, missing_second: {"path": only_one},
                )
                assert arity_extractor("/tmp/b.txt") == "/tmp/b.txt"

                # 2. Properly bound extractor raising TypeError inside its body
                def body_type_error(path: str) -> dict[str, str]:
                    raise TypeError("internal body type failure")

                type_err_wrapped = auditor.wrap(
                    "read_file",
                    lambda path: path,
                    input_extractor=body_type_error,
                )
                assert type_err_wrapped("/tmp/c.txt") == "/tmp/c.txt"

                # 3. Properly bound extractor raising ValueError inside its body
                def body_value_error(path: str) -> dict[str, str]:
                    raise ValueError("internal body value failure")

                val_err_wrapped = auditor.wrap(
                    "read_file",
                    lambda path: path,
                    input_extractor=body_value_error,
                )
                assert val_err_wrapped("/tmp/d.txt") == "/tmp/d.txt"

                # 4. Properly bound extractor raising KeyError inside its body
                def body_key_error(payload: dict[str, str]) -> dict[str, str]:
                    return {"path": payload["missing"]}

                key_err_wrapped = auditor.wrap(
                    "read_file",
                    lambda payload: payload,
                    input_extractor=body_key_error,
                )
                assert key_err_wrapped({"other": "x"}) == {"other": "x"}

                entries = list(log.query_by_intent("intent-extractor", tuple_type="SYSTEM"))
                assert len(entries) == 10

                # Valid extractor: matches transition receipt, no error fields
                assert entries[0].tuple_data["action_hash"] == receipt.action_hash
                assert entries[1].tuple_data["action_hash"] == receipt.action_hash
                assert "hash_error" not in entries[0].tuple_data
                assert "input_extractor_error" not in entries[0].tuple_data
                assert "input_extractor_error" not in entries[1].tuple_data

                # Arity mismatch: classified as signature_error (redacted, no raw exception text)
                arity_pre, arity_post = entries[2].tuple_data, entries[3].tuple_data
                assert arity_pre["action_hash"].startswith("sha256:")
                assert arity_pre["action_hash"] != receipt.action_hash
                assert arity_pre["hash_error"] == "input_extractor_signature_error: TypeError"
                assert arity_pre["input_extractor_error"] == "input_extractor_signature_error: TypeError"
                assert arity_post["input_extractor_error"] == "input_extractor_signature_error: TypeError"
                assert arity_post["outcome"] == "ok"

                # Body TypeError: classified as callback_error (distinct from arity mismatch, no raw text)
                type_pre, type_post = entries[4].tuple_data, entries[5].tuple_data
                assert type_pre["action_hash"] != arity_pre["action_hash"]
                assert type_pre["hash_error"] == "input_extractor_callback_error: TypeError"
                assert type_pre["input_extractor_error"] == "input_extractor_callback_error: TypeError"
                assert type_post["input_extractor_error"] == "input_extractor_callback_error: TypeError"
                assert "internal body type failure" not in str(type_pre)
                assert "internal body type failure" not in str(type_post)
                assert type_post["outcome"] == "ok"

                # Body ValueError: consistent non-blocking fallback + redacted class only
                val_pre, val_post = entries[6].tuple_data, entries[7].tuple_data
                assert val_pre["hash_error"] == "input_extractor_callback_error: ValueError"
                assert val_pre["input_extractor_error"] == "input_extractor_callback_error: ValueError"
                assert val_post["input_extractor_error"] == "input_extractor_callback_error: ValueError"
                assert "internal body value failure" not in str(val_pre)
                assert "internal body value failure" not in str(val_post)
                assert val_post["outcome"] == "ok"

                # Body KeyError: consistent non-blocking fallback + redacted class only
                key_pre, key_post = entries[8].tuple_data, entries[9].tuple_data
                assert key_pre["hash_error"] == "input_extractor_callback_error: KeyError"
                assert key_pre["input_extractor_error"] == "input_extractor_callback_error: KeyError"
                assert key_post["input_extractor_error"] == "input_extractor_callback_error: KeyError"
                assert "missing" not in str(key_pre)
                assert "missing" not in str(key_post)
                assert key_post["outcome"] == "ok"
            finally:
                log.close()

    def test_input_extractor_failure_omits_raw_input_marker_for_permitted_and_denied_calls(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-extractor-redact",
                task_id="task-extractor-redact",
                capability_fence=CapabilityFence(allowed=["tool:allowed_num"]),
            )
            marker = "SENSITIVE_MARKER_98765"
            try:
                # 1. Permitted call: ValueError from int(raw) embeds marker in exception text
                permitted_tool = auditor.wrap(
                    "allowed_num",
                    lambda raw: f"ok:{len(raw)}",
                    input_extractor=lambda raw: {"n": int(raw)},
                )
                assert permitted_tool(marker) == f"ok:{len(marker)}"

                # 2. Permitted call: arity mismatch with unexpected kwarg name carrying marker
                arity_tool = auditor.wrap(
                    "allowed_num",
                    lambda **kw: len(kw),
                    input_extractor=lambda only_one: {"only_one": only_one},
                )
                assert arity_tool(**{marker: "val"}) == 1

                # 3. Denied call: CapabilityFence blocks execution, extractor still fails with marker
                ran = False

                def denied_fn(raw: str) -> str:
                    nonlocal ran
                    ran = True
                    return raw

                denied_tool = auditor.wrap(
                    "blocked_num",
                    denied_fn,
                    capability="tool:blocked_num",
                    input_extractor=lambda raw: {"n": int(raw)},
                )
                try:
                    denied_tool(marker)
                    assert False, "Expected CapabilityDenied"
                except CapabilityDenied:
                    pass
                assert ran is False

                entries = list(log.query_by_intent("intent-extractor-redact", tuple_type="SYSTEM"))
                assert len(entries) == 6
                for entry in entries:
                    for field_val in entry.tuple_data.values():
                        assert marker not in str(field_val)
                assert entries[0].tuple_data["hash_error"] == "input_extractor_callback_error: ValueError"
                assert entries[2].tuple_data["hash_error"] == "input_extractor_signature_error: TypeError"
                assert entries[4].tuple_data["outcome"] == "denied"
                assert entries[4].tuple_data["hash_error"] == "input_extractor_callback_error: ValueError"
                assert entries[5].tuple_data["outcome"] == "denied"
                assert entries[5].tuple_data["input_extractor_error"] == "input_extractor_callback_error: ValueError"
            finally:
                log.close()

    def test_input_extractor_failure_still_enforces_capability_fence_and_rejects_non_callable(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log = AuditLog(tmpdir, require_signature=False)
            auditor = ToolCallAuditor(
                audit_log=log,
                intent_id="intent-extractor-fence",
                task_id="task-extractor-fence",
                capability_fence=CapabilityFence(allowed=["tool:other"]),
            )
            try:
                try:
                    auditor.wrap("read_file", lambda x: x, input_extractor="not-callable")  # type: ignore[arg-type]
                    assert False, "Expected TypeError for non-callable input_extractor"
                except TypeError as exc:
                    assert "callable" in str(exc)

                ran = False

                def guarded(path: str) -> str:
                    nonlocal ran
                    ran = True
                    return path

                def failing_extractor(path: str) -> dict[str, str]:
                    raise ValueError("extractor failed")

                wrapped = auditor.wrap(
                    "read_file",
                    guarded,
                    capability="tool:read_file",
                    input_extractor=failing_extractor,
                )
                try:
                    wrapped("/tmp/secret.txt")
                    assert False, "Expected CapabilityDenied"
                except CapabilityDenied:
                    pass

                assert ran is False
                entries = list(log.query_by_intent("intent-extractor-fence", tuple_type="SYSTEM"))
                assert len(entries) == 2
                assert entries[0].tuple_data["outcome"] == "denied"
                assert entries[0].tuple_data["hash_error"] == "input_extractor_callback_error: ValueError"
                assert entries[0].tuple_data["input_extractor_error"] == "input_extractor_callback_error: ValueError"
                assert entries[1].tuple_data["outcome"] == "denied"
                assert entries[1].tuple_data["input_extractor_error"] == "input_extractor_callback_error: ValueError"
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
