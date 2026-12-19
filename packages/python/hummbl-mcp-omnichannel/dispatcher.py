import json
import os
import subprocess
import time

from state import GovernanceState


def _is_mcp_tool_error(response: dict) -> bool:
    """Return True if a JSON-RPC MCP tool response signals an error."""
    if "error" in response:
        return True
    result = response.get("result")
    if not isinstance(result, dict):
        return True
    if result.get("isError") is True:
        return True
    content = result.get("content")
    if isinstance(content, list) and content and isinstance(content[0], dict):
        text = content[0].get("text")
        if isinstance(text, str):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict) and "error" in parsed:
                    return True
            except json.JSONDecodeError:
                pass
    return False


def dispatch_to_signal(target: str, content: str) -> bool:
    # Delegate to the standalone S2 hummbl-mcp-signal server via stdio
    cmd = [
        "uv",
        "run",
        "--directory",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "signal"),
        "hummbl-mcp-signal",
    ]
    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        req_id = "1"
        payload = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {
                "name": "signal_send_message",
                "arguments": {"target": target, "content": content},
            },
        }

        try:
            stdout_data, stderr_data = proc.communicate(
                input=json.dumps(payload) + "\n", timeout=30
            )
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            print("[Dispatcher] Signal MCP server timed out after 30s")
            return False

        if proc.returncode != 0:
            print(f"[Dispatcher] Signal MCP server crashed: {stderr_data}")
            return False

        for line in stdout_data.strip().split("\n"):
            try:
                response = json.loads(line)
                if isinstance(response, dict) and response.get("id") == req_id:
                    if _is_mcp_tool_error(response):
                        print(f"[Dispatcher] Signal dispatch failed: {response}")
                        return False
                    return True
            except json.JSONDecodeError:
                continue

        return False
    except Exception as e:  # noqa: BLE001 - dispatch boundary: report failure cleanly
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        print(f"[Dispatcher] Signal MCP dispatch failed: {e}")
        return False


def run_dispatch_loop():
    gov = GovernanceState()
    print("Omnichannel Governance Dispatcher started.")
    print("Watching for 'approved' drafts...")

    while True:
        try:
            # Note: We'd normally have a method list_approved_drafts, but since this is an MVP
            # we can query directly or add the method. Let's add it to state.py in a real pass.
            import sqlite3

            with sqlite3.connect(gov.db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    "SELECT * FROM messages WHERE status = 'approved' AND platform IS NULL"
                ).fetchall()

                for row in rows:
                    msg_id = row["id"]
                    target = row["target"]
                    urgency = row["urgency"]
                    content = row["content"]

                    print(
                        f"Dispatching approved message {msg_id} (Urgency: {urgency}) to {target}"
                    )

                    # Routing Logic
                    if urgency in ["high", "critical"]:
                        # High urgency routes to Signal for secure/direct delivery
                        success = dispatch_to_signal(target, content)
                        if success:
                            gov.update_status(msg_id, "dispatched", platform="signal")
                        else:
                            gov.update_status(
                                msg_id,
                                "failed",
                                error_msg="Signal CLI execution failed",
                            )
                    else:
                        # Normal/Low routes to Discord or Email (mocked for now)
                        print(f"Mock dispatching to Discord: {target}")
                        gov.update_status(msg_id, "dispatched", platform="discord")

        except Exception as e:  # noqa: BLE001 - dispatch loop boundary: log and continue
            print(f"Dispatcher error: {e}")

        time.sleep(5)


if __name__ == "__main__":
    run_dispatch_loop()
