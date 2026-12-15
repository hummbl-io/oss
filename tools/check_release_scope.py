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
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
JUNK_DIRS = {".git", ".github", ".gitea", ".githooks", "_receipts",
             "__pycache__", ".pytest_cache", ".ruff_cache"}


def iter_package_files(pkg_dir: Path):
    """Yield repo-relative files under pkg_dir, tracked files only.

    Uses `git ls-files` so untracked local build residue (egg-info,
    caches) cannot trip the gate; falls back to rglob outside git.
    """
    try:
        import subprocess
        out = subprocess.run(
            ["git", "ls-files", "-z", "--",
             pkg_dir.relative_to(REPO_ROOT).as_posix()],
            cwd=REPO_ROOT, capture_output=True, check=True,
        ).stdout.decode("utf-8")
        prefix = pkg_dir.relative_to(REPO_ROOT).as_posix() + "/"
        for rel_repo in out.split("\0"):
            if rel_repo.startswith(prefix):
                yield rel_repo[len(prefix):]
        return
    except Exception:
        pass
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


def main() -> int:
    scopes_path = REPO_ROOT / "package-release-scopes.yaml"
    if "--scopes" in sys.argv:
        scopes_path = Path(sys.argv[sys.argv.index("--scopes") + 1])
    data = yaml.safe_load(scopes_path.read_text(encoding="utf-8"))

    failures: list[str] = []
    warnings: list[str] = []

    pkg_root = REPO_ROOT / "packages" / "python"
    for scope in data.get("scopes", []):
        dist = scope["dist_name"]
        status = scope.get("status")
        if status in ("exempt", "blocked", "oss-canonical"):
            if status == "oss-canonical":
                # oss tree is the source; still enforce surface hygiene
                pass
            else:
                continue
        oss_path = scope.get("oss_path") or _default_oss_path(pkg_root, dist)
        pkg_dir = REPO_ROOT / oss_path if oss_path else None
        if pkg_dir is None or not pkg_dir.is_dir():
            # oss-canonical entries may not carry oss_path; derive
            candidates = [d for d in pkg_root.iterdir()
                          if d.is_dir() and d.name.replace("_", "-") == dist]
            if not candidates:
                warnings.append(f"{dist}: no oss package dir found, skipped")
                continue
            pkg_dir = candidates[0]

        surface = scope.get("surface") or []
        native = scope.get("native") or []

        for rel in iter_package_files(pkg_dir):
            if not covered(rel, surface, native):
                failures.append(
                    f"{dist}: {rel} not in declared public surface")

        # never_publish: repo paths that must never appear in the public
        # edition — enforced as failures (owner ruling 2026-12-15)
        files = list(iter_package_files(pkg_dir))
        for cand in scope.get("never_publish") or []:
            cand_rel = cand.rstrip("/")
            for rel in files:
                if rel == cand_rel or (
                        cand.endswith("/") and rel.startswith(cand_rel + "/")):
                    failures.append(
                        f"{dist}: NEVER-PUBLISH repo path in oss: {rel}")

        # internal candidates warn only
        for cand in scope.get("repo_internal_candidates") or []:
            cand_rel = cand.split("/", 1)[-1] if "/" in cand else cand
            for rel in iter_package_files(pkg_dir):
                if rel == cand_rel or rel.startswith(cand_rel.rstrip("/") + "/"):
                    warnings.append(
                        f"{dist}: repo-internal candidate present in oss: {rel}")

        for hyg in scope.get("hygiene") or []:
            hyg_rel = hyg.rstrip("/")
            for rel in iter_package_files(pkg_dir):
                if rel == hyg_rel or rel.startswith(hyg_rel + "/"):
                    warnings.append(f"{dist}: hygiene violation committed: {rel}")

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
