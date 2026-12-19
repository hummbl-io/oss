#!/usr/bin/env python3
"""Check oss package dirs against package-release-scopes.yaml.

Enforces the public-edition contract: every file under a scoped package
dir must be covered by a `surface` glob or a `native` file. Content
equality with the canonical repo is NEVER required (sanitized edition).

Exit 0 = pass (warnings allowed). Exit 1 = surface violation.

Usage: python tools/check_release_scope.py [--scopes package-release-scopes.yaml]
"""

from __future__ import annotations

import fnmatch
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
JUNK_DIRS = {".git", ".github", ".gitea", ".githooks", "_receipts",
             "__pycache__", ".pytest_cache", ".ruff_cache"}


def _tracked_files(pkg_dir: Path) -> list[str] | None:
    """Repo-relative files under pkg_dir via `git ls-files`, or None outside git."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--",
             pkg_dir.relative_to(REPO_ROOT).as_posix()],
            cwd=REPO_ROOT, capture_output=True, check=True,
        ).stdout.decode("utf-8")
    except (subprocess.SubprocessError, OSError):
        return None
    prefix = pkg_dir.relative_to(REPO_ROOT).as_posix() + "/"
    return [rel[len(prefix):] for rel in out.split("\0")
            if rel.startswith(prefix)]


def iter_package_files(pkg_dir: Path):
    """Yield repo-relative files under pkg_dir, tracked files only.

    Uses `git ls-files` so untracked local build residue (egg-info,
    caches) cannot trip the gate; falls back to rglob outside git.
    """
    tracked = _tracked_files(pkg_dir)
    if tracked is not None:
        yield from tracked
        return
    for path in sorted(pkg_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(pkg_dir).as_posix()
        parts = rel.split("/")
        if any(part in JUNK_DIRS for part in parts):
            continue
        if path.name.endswith((".pyc", ".pyo")) or ".egg-info" in parts:
            continue
        yield rel


def covered(rel: str, surface: list[str], native: list[str]) -> bool:
    for entry in native:
        if rel == entry:
            return True
    for entry in surface:
        if entry.endswith("/"):
            if rel.startswith(entry):
                return True
        elif fnmatch.fnmatch(rel, entry):
            return True
    return False


def _resolve_pkg_dir(scope: dict, pkg_root: Path) -> Path | None:
    dist = scope["dist_name"]
    oss_path = scope.get("oss_path") or _default_oss_path(pkg_root, dist)
    if oss_path:
        pkg_dir = REPO_ROOT / oss_path
        if pkg_dir.is_dir():
            return pkg_dir
    candidates = [d for d in pkg_root.iterdir()
                  if d.is_dir() and d.name.replace("_", "-") == dist]
    return candidates[0] if candidates else None


def _never_publish_violations(dist: str, files: list[str],
                              candidates: list[str]) -> list[str]:
    """never_publish: repo paths that must never appear in the public
    edition — enforced as failures (owner ruling 2026-12-15)."""
    out = []
    for cand in candidates or []:
        cand_rel = cand.rstrip("/")
        for rel in files:
            if rel == cand_rel or (
                    cand.endswith("/") and rel.startswith(cand_rel + "/")):
                out.append(f"{dist}: NEVER-PUBLISH repo path in oss: {rel}")
    return out


def _repo_internal_warnings(dist: str, files: list[str],
                            candidates: list[str]) -> list[str]:
    out = []
    for cand in candidates or []:
        cand_rel = cand.split("/", 1)[-1] if "/" in cand else cand
        base = cand_rel.rstrip("/") + "/"
        for rel in files:
            if rel == cand_rel or rel.startswith(base):
                out.append(
                    f"{dist}: repo-internal candidate present in oss: {rel}")
    return out


def _hygiene_warnings(dist: str, files: list[str],
                      candidates: list[str]) -> list[str]:
    out = []
    for cand in candidates or []:
        cand_rel = cand.rstrip("/")
        for rel in files:
            if rel == cand_rel or rel.startswith(cand_rel + "/"):
                out.append(f"{dist}: hygiene violation committed: {rel}")
    return out


def _check_scope(scope: dict, pkg_root: Path,
                 failures: list[str], warnings: list[str]) -> None:
    dist = scope["dist_name"]
    status = scope.get("status")
    if status in ("exempt", "blocked"):
        return
    # oss-canonical entries carry no skip: the oss tree is the source,
    # so surface hygiene is still enforced.
    pkg_dir = _resolve_pkg_dir(scope, pkg_root)
    if pkg_dir is None:
        failures.append(f"{dist}: no oss package dir found for active scope")
        return

    surface = scope.get("surface") or []
    native = scope.get("native") or []
    files = list(iter_package_files(pkg_dir))

    failures += [f"{dist}: {rel} not in declared public surface"
                 for rel in files if not covered(rel, surface, native)]
    failures += _never_publish_violations(
        dist, files, scope.get("never_publish"))
    warnings += _repo_internal_warnings(
        dist, files, scope.get("repo_internal_candidates"))
    warnings += _hygiene_warnings(dist, files, scope.get("hygiene"))


def main() -> int:
    scopes_path = REPO_ROOT / "package-release-scopes.yaml"
    if "--scopes" in sys.argv:
        scopes_path = Path(sys.argv[sys.argv.index("--scopes") + 1])
    data = yaml.safe_load(scopes_path.read_text(encoding="utf-8"))

    failures: list[str] = []
    warnings: list[str] = []
    pkg_root = REPO_ROOT / "packages" / "python"
    for scope in data.get("scopes", []):
        _check_scope(scope, pkg_root, failures, warnings)

    for w in warnings:
        print(f"WARN  {w}")
    for f in failures:
        print(f"FAIL  {f}")
    print(f"\n{len(failures)} failures, {len(warnings)} warnings")
    return 1 if failures else 0


def _default_oss_path(pkg_root: Path, dist: str) -> str | None:
    for d in pkg_root.iterdir():
        if d.is_dir() and d.name.replace("_", "-") == dist:
            return f"packages/python/{d.name}"
    return None


if __name__ == "__main__":
    sys.exit(main())
