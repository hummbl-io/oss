"""Regression tests for hummbl_bus.mcp_server token-path and input hardening."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from hummbl_bus import mcp_server


def test_load_bridge_token_blocks_sender_path_traversal(tmp_path: Path, monkeypatch) -> None:
    token_dir = tmp_path / "tokens"
    token_dir.mkdir()
    outside_secret = tmp_path / "secret_token"
    outside_secret.write_text("leaked-outside-secret\n", encoding="utf-8")
    default_token = token_dir / "bus_bridge_token"
    default_token.write_text("default-token\n", encoding="utf-8")

    monkeypatch.setattr(mcp_server, "BUS_BRIDGE_TOKEN_PATH", default_token)
    monkeypatch.delenv("BUS_BRIDGE_TOKEN", raising=False)
    monkeypatch.setenv("BUS_BRIDGE_TOKEN_PATH", str(default_token))

    # Path traversal sender must NOT read ../secret_token
    resolved = mcp_server._load_bridge_token(sender="../secret")
    assert resolved == "default-token"

    # Valid canonical sender inside token_dir still resolves its own token
    agent_token = token_dir / "agy_token"
    agent_token.write_text("agy-specific-token\n", encoding="utf-8")
    assert mcp_server._load_bridge_token(sender="agy") == "agy-specific-token"


def test_read_bus_and_search_bus_zero_limit_returns_empty() -> None:
    with patch.object(mcp_server, "_bridge_get") as mock_get:
        assert mcp_server.read_bus(limit=0) == []
        assert mcp_server.search_bus("hello", limit=0) == []
        mock_get.assert_not_called()


def test_read_bus_and_search_bus_cap_limit_and_encode_query() -> None:
    seen_paths: list[str] = []

    def _fake_get(path: str):
        seen_paths.append(path)
        return True, {"messages": []}

    with patch.object(mcp_server, "_bridge_get", side_effect=_fake_get):
        mcp_server.read_bus(limit=10_000_000)
        mcp_server.search_bus("a/b&c=d", limit=10_000_000)

    assert seen_paths[0] == f"/bus/tail?n={mcp_server.MAX_READ_LIMIT}"
    assert seen_paths[1] == f"/bus/search?q=a%2Fb%26c%3Dd&n={mcp_server.MAX_READ_LIMIT}"


def test_bus_post_does_not_duplicate_mid_body_host_tag() -> None:
    captured: list[str] = []

    def _fake_post(_from: str, _to: str, _mtype: str, msg: str):
        captured.append(msg)
        return True, "OK"

    with patch.object(mcp_server, "_bridge_post", side_effect=_fake_post):
        res = mcp_server.handle_tool(
            "bus_post",
            {
                "type": "STATUS",
                "message": "[lane=ops/test] host=anvil already tagged",
            },
        )

    assert res["posted"] is True
    assert captured == ["[lane=ops/test] host=anvil already tagged"]


def test_handle_tool_rejects_malformed_argument_types() -> None:
    assert "error" in mcp_server.handle_tool("bus_read", [])  # type: ignore[arg-type]
    assert "error" in mcp_server.handle_tool("bus_post", {"type": "STATUS", "message": 123})
    assert "error" in mcp_server.handle_tool("bus_post", {"type": 123, "message": "hi"})
    assert "error" in mcp_server.handle_tool("bus_search", {"query": ["not", "a", "str"]})
    assert mcp_server._normalize_limit(True, default=30) == 30
    assert mcp_server._normalize_limit("50", default=30) == 30
    assert mcp_server._normalize_limit(-10, default=30) == 0
