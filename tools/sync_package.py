#!/usr/bin/env python3
"""Mirror a canonical repo's code_paths into this repo's package dir.

Reads package-mirrors.yaml (repo root by default), finds the entry for
--dist, copies each listed code_path from a canonical checkout (--src)
into the entry's oss_path, and mirrors directory contents (files absent
from the source are removed inside mirrored dirs). oss_native files and
excluded names are never touched.

Usage:
    python tools/sync_package.py --dist governed-compression --src /path/to/clone
    python tools/sync_package.py --dist governed-compression --src /path/to/clone --dry-run
    python tools/sync_package.py --dist governed-compression --src /path/to/clone --ref <sha> --update-map

--src must be a checkout of canonical_repo at canonical_ref (or newer).
--update-map writes last_synced_commit back into package-mirrors.yaml.
Exit codes: 0 ok, 1 drift/error, 2 usage.
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAP = REPO_ROOT / "package-mirrors.yaml"


def excluded(rel: Path, patterns: list[str]) -> bool:
    parts = rel.parts
    return any(fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(str(rel), pat)
               for p in parts for pat in patterns)


def iter_files(root: Path, patterns: list[str]):
    for p in sorted(root.rglob("*")):
        if p.is_file() and not excluded(p.relative_to(root), patterns):
            yield p


def _copy_if_changed(src: Path, dst: Path, dry: bool) -> str | None:
    if dst.exists() and src.read_bytes() == dst.read_bytes():
        return None
    if not dry:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return str(dst.relative_to(REPO_ROOT))


def mirror_file(src: Path, dst: Path, dry: bool) -> list[str]:
    changed = _copy_if_changed(src, dst, dry)
    return [changed] if changed else []


def _delete_stale(dst: Path, src_files: set, patterns: list[str],
                  dry: bool, deletions: list[str]) -> None:
    if not dst.exists():
        return
    for p in iter_files(dst, patterns):
        if p.relative_to(dst) not in src_files:
            deletions.append(str(p.relative_to(REPO_ROOT)))
            if not dry:
                p.unlink()


def _prune_empty_dirs(dst: Path) -> None:
    if not dst.exists():
        return
    for p in sorted(dst.rglob("*"), reverse=True):
        if p.is_dir() and not any(p.iterdir()):
            p.rmdir()


def mirror_dir(src: Path, dst: Path, patterns: list[str], dry: bool,
               deletions: list[str]) -> list[str]:
    changed = []
    src_files = {p.relative_to(src) for p in iter_files(src, patterns)}
    _delete_stale(dst, src_files, patterns, dry, deletions)
    for rel in src_files:
        rel_changed = _copy_if_changed(src / rel, dst / rel, dry)
        if rel_changed:
            changed.append(rel_changed)
    if not dry:
        _prune_empty_dirs(dst)
    return changed


def mirror_path(src: Path, dst: Path, patterns: list[str], dry: bool,
                deletions: list[str]):
    """Mirror src file/dir into dst. Returns list of changed relpaths."""
    if src.is_file():
        return mirror_file(src, dst, dry)
    return mirror_dir(src, dst, patterns, dry, deletions)


def _find_entry(doc: dict, dist: str) -> dict | None:
    return next((m for m in doc.get("mirrors", [])
                 if m.get("dist_name") == dist), None)


def _resolve_src_root(src: Path) -> Path | None:
    src_root = src.resolve()
    if src_root.is_dir():
        return src_root
    print(f"error: --src {src_root} is not a directory", file=sys.stderr)
    return None


def _plan(entry: dict, src_root: Path, oss_path: Path,
          patterns: list[str]) -> tuple[list[str], list[str]] | None:
    changed, deletions = [], []
    for rel in entry.get("code_paths", []):
        s = src_root / rel
        if not s.exists():
            print(f"error: code_path {rel} missing in {src_root}",
                  file=sys.stderr)
            return None
        changed += mirror_path(s, oss_path / rel, patterns, True, deletions)
    return changed, deletions


def _canonical_sha(src_root: Path, ref: str | None, code_paths: list[str]) -> str:
    def git(*args):
        return subprocess.run(["git", "-C", str(src_root), *args],
                              capture_output=True, text=True, check=True).stdout.strip()
    if Path(git("rev-parse", "--show-toplevel")).resolve() != src_root:
        raise ValueError("--src must be the canonical repository root")
    head = git("rev-parse", "--verify", "HEAD^{commit}")
    if ref and git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}") != head:
        raise ValueError("--ref must identify the checked-out canonical commit")
    if git("status", "--porcelain", "--untracked-files=all", "--ignored", "--", *code_paths):
        raise ValueError("canonical code_paths contain uncommitted changes")
    for rel in code_paths:
        relative = Path(rel)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("code_paths must stay within the canonical repository")
        path = src_root
        for part in relative.parts:
            path = path / part
            if path.is_symlink():
                raise ValueError("canonical code_paths contain symbolic links")
        if path.is_dir() and any(p.is_symlink() for p in path.rglob("*")):
            raise ValueError("canonical code_paths contain symbolic links")
    return head


def _updated_map_text(text: str, dist: str, sha: str) -> str:
    entries = list(re.finditer(r"(?m)^  - dist_name:[ \t]*(.*)$", text))
    found = [i for i, item in enumerate(entries) if yaml.safe_load(item.group(1)) == dist]
    if len(found) != 1:
        raise ValueError("map entry must occur exactly once")
    index = found[0]
    start = entries[index].start()
    end = entries[index + 1].start() if index + 1 < len(entries) else len(text)
    block = text[start:end]
    pattern = r'(?m)^([ \t]*last_synced_commit:[ \t]*)(?:"[^"]*"|\'[^\']*\'|[^\s#]*)([ \t]*(?:#.*)?)$'
    block, count = re.subn(pattern, lambda m: f'{m.group(1)}"{sha}"{m.group(2)}', block)
    if count != 1:
        raise ValueError("map entry must contain exactly one last_synced_commit")
    return text[:start] + block + text[end:]


def _deletions_blocked(deletions: list[str], allow_deletions: bool) -> bool:
    if not deletions or allow_deletions:
        return False
    for dname in deletions:
        print("DEL? " + dname)
    print("error: mirror would delete files; rerun with "
          "--allow-deletions after review", file=sys.stderr)
    return True


def _print_dry_plan(changed: list[str], deletions: list[str]) -> None:
    for c in changed:
        print("DRY " + c)
    for dname in deletions:
        print("DRY-DEL " + dname)


def _print_sync_plan(changed: list[str], deletions: list[str]) -> None:
    for c in changed:
        print("SYNC " + c)
    for dname in deletions:
        print("DEL  " + dname)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dist", required=True)
    ap.add_argument("--src", required=True, type=Path,
                    help="checkout of the canonical repo")
    ap.add_argument("--map", type=Path, default=DEFAULT_MAP)
    ap.add_argument("--ref", help="canonical commit sha to record")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--allow-deletions", action="store_true")
    ap.add_argument("--update-map", action="store_true")
    args = ap.parse_args(argv)

    doc = yaml.safe_load(args.map.read_text(encoding="utf-8"))
    entry = _find_entry(doc, args.dist)
    if entry is None:
        print(f"error: no mirror entry for {args.dist}", file=sys.stderr)
        return 2
    if entry.get("status") != "mirrored" and not args.dry_run:
        print(f"error: {args.dist} is not approved for mirroring (status={entry.get('status')})",
              file=sys.stderr)
        return 2
    src_root = _resolve_src_root(args.src)
    if src_root is None:
        return 2

    oss_path = REPO_ROOT / entry["oss_path"]
    patterns = entry.get("exclude", [])

    updated_map = None
    if args.update_map or not args.dry_run:
        try:
            sha = _canonical_sha(src_root, args.ref, entry.get("code_paths", []))
            approved = entry.get("approved_source_commit", "")
            if not args.dry_run and (not re.fullmatch(r"[0-9a-f]{40}", str(approved)) or sha != approved):
                raise ValueError("source commit has not been approved for this mirror")
            if args.update_map:
                updated_map = _updated_map_text(args.map.read_text(encoding="utf-8"), args.dist, sha)
        except (ValueError, OSError, subprocess.CalledProcessError, yaml.YAMLError) as exc:
            print(f"error: sync preflight failed: {exc}", file=sys.stderr)
            return 2

    plan = _plan(entry, src_root, oss_path, patterns)
    if plan is None:
        return 1
    changed, deletions = plan
    if _deletions_blocked(deletions, args.allow_deletions):
        return 1
    if args.dry_run:
        _print_dry_plan(changed, deletions)
        return 0

    all_changed, all_deletions = [], []
    for rel in entry.get("code_paths", []):
        all_changed += mirror_path(src_root / rel, oss_path / rel,
                                   patterns, False, all_deletions)
    _print_sync_plan(all_changed, all_deletions)
    if updated_map is not None:
        args.map.write_text(updated_map, encoding="utf-8")
        print(f"map: last_synced_commit={sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
