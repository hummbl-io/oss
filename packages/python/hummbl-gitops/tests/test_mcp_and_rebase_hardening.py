"""Regression tests for hummbl_gitops MCP validation and auto_rebase guards."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from hummbl_gitops.mcp_server import handle_tool_call
from hummbl_gitops.return_.auto_rebase import check_stale_branches, rebase_branch


def test_rebase_branch_blocks_flag_like_and_whitespace_names(tmp_path: Path) -> None:
    with patch("hummbl_gitops.return_.auto_rebase.subprocess.run") as mock_run:
        for bad in ("", "--force", "-b", "feat/bad name", "feat/\nnewline", "feat/\x00nul"):
            assert rebase_branch(tmp_path, bad) is False
        mock_run.assert_not_called()


def test_check_stale_branches_handles_fetch_timeout_and_merge_tree_failure(
    tmp_path: Path,
) -> None:
    def _fake_run(cmd: list[str], **_kwargs):
        if cmd[:2] == ["git", "fetch"]:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=30)
        if cmd[:2] == ["git", "for-each-ref"]:
            return MagicMock(returncode=0, stdout="feat/a\n-flag-branch\nmain\n")
        if cmd[:2] == ["git", "rev-list"]:
            return MagicMock(returncode=0, stdout="2\t3\n")
        if cmd[:2] == ["git", "merge-base"]:
            return MagicMock(returncode=0, stdout="abc123\n")
        if cmd[:2] == ["git", "merge-tree"]:
            # Non-zero exit code with empty stdout must still fail closed (can_rebase=False)
            return MagicMock(returncode=1, stdout="")
        return MagicMock(returncode=0, stdout="")

    with patch("hummbl_gitops.return_.auto_rebase.subprocess.run", side_effect=_fake_run):
        stale = check_stale_branches(tmp_path)

    assert len(stale) == 1
    assert stale[0].branch == "feat/a"
    assert stale[0].ahead == 2
    assert stale[0].behind == 3
    assert stale[0].can_rebase is False


def test_mcp_handle_tool_call_rejects_malformed_arguments() -> None:
    assert handle_tool_call("review_coverage", [])["isError"] is True  # type: ignore[arg-type]
    assert handle_tool_call("review_coverage", {})["isError"] is True
    assert handle_tool_call("review_coverage", {"pr": True})["isError"] is True
    assert handle_tool_call("review_coverage", {"pr": 0})["isError"] is True

    assert handle_tool_call("claim_review", {"aspect": "security"})["isError"] is True
    assert handle_tool_call("claim_review", {"pr": -1, "aspect": "security"})["isError"] is True
    assert handle_tool_call("claim_review", {"pr": 1, "aspect": "security", "agent": 123})["isError"] is True

    assert handle_tool_call("watch_ci", {"interval": 1})["isError"] is True
    assert handle_tool_call("watch_ci", {"max_polls": 1000})["isError"] is True
    assert handle_tool_call("watch_ci", {"pr": True})["isError"] is True

    assert handle_tool_call("pre_push_check", {"full_contract": "yes"})["isError"] is True
    assert handle_tool_call("sync_receipts", {"tight": "yes"})["isError"] is True
    assert handle_tool_call("sync_receipts", {"pr": 0})["isError"] is True
