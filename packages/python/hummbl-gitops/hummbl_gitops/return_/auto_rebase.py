"""B4: Auto-rebase stale branches.

Detects branches behind origin/main and either:
- Reports they can be cleanly rebased (REBASE_AVAILABLE)
- Reports they have conflicts (REBASE_CONFLICTS)
- Executes the rebase if --execute is passed (REBASE_DONE)

Day 1 posture: detect + report + execute-on-approval.
The default is dry-run. Execution requires explicit --execute flag.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class StaleBranch:
    """A branch that is behind origin/main."""

    branch: str
    behind: int  # commits behind origin/main
    ahead: int  # commits ahead of origin/main (unique work)
    can_rebase: bool  # True if rebase would be clean


def _is_valid_branch_name(branch: str) -> bool:
    """Reject empty, flag-like, whitespace, or control-character branch names."""
    if not isinstance(branch, str) or not branch or branch.startswith("-"):
        return False
    return not any(ch.isspace() or ord(ch) < 32 or ch == "\x7f" for ch in branch)


def _run_git(
    repo_path: Path, args: list[str], *, timeout: int = 30
) -> subprocess.CompletedProcess[str] | None:
    """Execute a git command with explicit timeout and UTF-8 decoding."""
    try:
        return subprocess.run(
            ["git", *args],
            cwd=repo_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None


def _inspect_stale_branch(repo_path: Path, branch: str) -> StaleBranch | None:
    """Return StaleBranch info if *branch* is behind origin/main, else None."""
    counts_result = _run_git(
        repo_path, ["rev-list", "--left-right", "--count", f"{branch}...origin/main"]
    )
    if counts_result is None or counts_result.returncode != 0:
        return None
    parts = counts_result.stdout.strip().split()
    if len(parts) != 2:
        return None
    try:
        ahead, behind = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if behind == 0:
        return None

    base_result = _run_git(repo_path, ["merge-base", "--", branch, "origin/main"])
    if base_result is None or base_result.returncode != 0:
        return StaleBranch(branch=branch, behind=behind, ahead=ahead, can_rebase=False)

    base = base_result.stdout.strip()
    tree_result = _run_git(repo_path, ["merge-tree", base, branch, "origin/main"])
    if tree_result is None:
        return StaleBranch(branch=branch, behind=behind, ahead=ahead, can_rebase=False)

    has_conflicts = (
        tree_result.returncode != 0
        or "conflict" in tree_result.stdout.lower()
        or "<<<<<<" in tree_result.stdout
    )
    return StaleBranch(
        branch=branch,
        behind=behind,
        ahead=ahead,
        can_rebase=not has_conflicts,
    )


def check_stale_branches(
    repo_path: Path,
    host: str = "unknown",
) -> list[StaleBranch]:
    """Find all branches behind origin/main and check if they can rebase cleanly."""
    repo_path = Path(repo_path).resolve()
    _run_git(repo_path, ["fetch", "origin"])

    branches_result = _run_git(
        repo_path, ["for-each-ref", "--format=%(refname:short)", "refs/heads/"]
    )
    if branches_result is None or branches_result.returncode != 0:
        return []

    stale: list[StaleBranch] = []
    for branch in branches_result.stdout.strip().split("\n"):
        if branch == "main" or not _is_valid_branch_name(branch):
            continue
        info = _inspect_stale_branch(repo_path, branch)
        if info is not None:
            stale.append(info)
    return stale


def rebase_branch(repo_path: Path, branch: str) -> bool:
    """Rebase a branch onto origin/main. Returns True on success.

    This is a destructive operation (force-push required after).
    The caller must have explicit approval before calling this.
    """
    if not _is_valid_branch_name(branch):
        return False
    repo_path = Path(repo_path).resolve()

    checkout = _run_git(repo_path, ["checkout", branch])
    if checkout is None or checkout.returncode != 0:
        return False

    rebase = _run_git(repo_path, ["rebase", "origin/main"], timeout=120)
    if rebase is None or rebase.returncode != 0:
        _run_git(repo_path, ["rebase", "--abort"])
        return False
    return True
