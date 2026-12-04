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


def check_stale_branches(
    repo_path: Path,
    host: str = "unknown",
) -> list[StaleBranch]:
    """Find all branches behind origin/main and check if they can rebase cleanly."""
    repo_path = Path(repo_path).resolve()

    # Ensure we have latest origin/main (best-effort; do not crash on timeout)
    try:
        subprocess.run(
            ["git", "fetch", "origin"],
            cwd=repo_path,
            capture_output=True,
            timeout=30,
        )
    except (subprocess.TimeoutExpired, OSError):
        pass

    # List all local branches except main
    try:
        branches_result = subprocess.run(
            ["git", "for-each-ref", "--format=%(refname:short)", "refs/heads/"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []

    stale = []
    if branches_result.returncode != 0:
        return stale

    for branch in branches_result.stdout.strip().split("\n"):
        if branch == "main" or not _is_valid_branch_name(branch):
            continue

        # Check behind/ahead counts
        try:
            counts_result = subprocess.run(
                ["git", "rev-list", "--left-right", "--count", f"{branch}...origin/main"],
                cwd=repo_path,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except (subprocess.TimeoutExpired, OSError):
            continue
        if counts_result.returncode != 0:
            continue

        parts = counts_result.stdout.strip().split()
        if len(parts) != 2:
            continue
        try:
            ahead, behind = int(parts[0]), int(parts[1])
        except ValueError:
            continue

        if behind == 0:
            continue  # Not stale

        # Check if rebase would be clean using merge-tree
        try:
            base_result = subprocess.run(
                ["git", "merge-base", "--", branch, "origin/main"],
                cwd=repo_path,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except (subprocess.TimeoutExpired, OSError):
            stale.append(StaleBranch(branch=branch, behind=behind, ahead=ahead, can_rebase=False))
            continue
        if base_result.returncode != 0:
            stale.append(StaleBranch(branch=branch, behind=behind, ahead=ahead, can_rebase=False))
            continue

        base = base_result.stdout.strip()
        try:
            tree_result = subprocess.run(
                ["git", "merge-tree", base, branch, "origin/main"],
                cwd=repo_path,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except (subprocess.TimeoutExpired, OSError):
            stale.append(StaleBranch(branch=branch, behind=behind, ahead=ahead, can_rebase=False))
            continue

        # merge-tree outputs conflict info if there are conflicts; non-zero exit also fails closed
        has_conflicts = (
            tree_result.returncode != 0
            or "conflict" in tree_result.stdout.lower()
            or "<<<<<<" in tree_result.stdout
        )

        stale.append(StaleBranch(
            branch=branch,
            behind=behind,
            ahead=ahead,
            can_rebase=not has_conflicts,
        ))

    return stale


def rebase_branch(repo_path: Path, branch: str) -> bool:
    """Rebase a branch onto origin/main. Returns True on success.

    This is a destructive operation (force-push required after).
    The caller must have explicit approval before calling this.
    """
    if not _is_valid_branch_name(branch):
        return False
    repo_path = Path(repo_path).resolve()

    # Checkout the branch
    try:
        checkout = subprocess.run(
            ["git", "checkout", branch],
            cwd=repo_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    if checkout.returncode != 0:
        return False

    # Rebase onto origin/main
    try:
        rebase = subprocess.run(
            ["git", "rebase", "origin/main"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (subprocess.TimeoutExpired, OSError):
        subprocess.run(
            ["git", "rebase", "--abort"],
            cwd=repo_path,
            capture_output=True,
            timeout=30,
        )
        return False

    if rebase.returncode != 0:
        # Abort the failed rebase
        subprocess.run(
            ["git", "rebase", "--abort"],
            cwd=repo_path,
            capture_output=True,
            timeout=30,
        )
        return False

    return True
