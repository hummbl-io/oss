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


def mirror_path(src: Path, dst: Path, patterns: list[str], dry: bool,
                deletions: list[str]):
    """Mirror src file/dir into dst. Returns list of changed relpaths."""
    changed = []
    if src.is_file():
        if not dst.exists() or src.read_bytes() != dst.read_bytes():
            changed.append(str(dst.relative_to(REPO_ROOT)))
            if not dry:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        return changed
    # directory: mirror contents
    src_files = {p.relative_to(src) for p in iter_files(src, patterns)}
    if dst.exists():
        for p in iter_files(dst, patterns):
            rel = p.relative_to(dst)
            if rel not in src_files:
                deletions.append(str(p.relative_to(REPO_ROOT)))
                if not dry:
                    p.unlink()
    for rel in src_files:
        s = src / rel
        d = dst / rel
        if not d.exists() or s.read_bytes() != d.read_bytes():
            changed.append(str(d.relative_to(REPO_ROOT)))
            if not dry:
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s, d)
    # prune now-empty dirs
    if not dry and dst.exists():
        for p in sorted(dst.rglob("*"), reverse=True):
            if p.is_dir() and not any(p.iterdir()):
                p.rmdir()
    return changed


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
    entry = next((m for m in doc.get("mirrors", [])
                  if m.get("dist_name") == args.dist), None)
    if entry is None:
        print(f"error: no mirror entry for {args.dist}", file=sys.stderr)
        return 2
    if entry.get("status") == "exempt":
        print(f"error: {args.dist} is exempt ({entry.get('notes', '')[:80]})",
              file=sys.stderr)
        return 2
    src_root = args.src.resolve()
    if not src_root.is_dir():
        print(f"error: --src {src_root} is not a directory", file=sys.stderr)
        return 2

    oss_path = REPO_ROOT / entry["oss_path"]
    patterns = entry.get("exclude", [])

    def planned():
        changed, deletions = [], []
        for rel in entry.get("code_paths", []):
            s = src_root / rel
            d = oss_path / rel
            if not s.exists():
                print(f"error: code_path {rel} missing in {src_root}",
                      file=sys.stderr)
                return None
            changed += mirror_path(s, d, patterns, True, deletions)
        return changed, deletions

    plan = planned()
    if plan is None:
        return 1
    changed, deletions = plan
    if deletions and not args.allow_deletions:
        for dname in deletions:
            print("DEL? " + dname)
        print("error: mirror would delete files; rerun with "
              "--allow-deletions after review", file=sys.stderr)
        return 1
    if args.dry_run:
        for c in changed:
            print("DRY " + c)
        for dname in deletions:
            print("DRY-DEL " + dname)
        return 0

    all_changed, all_deletions = [], []
    for rel in entry.get("code_paths", []):
        all_changed += mirror_path(src_root / rel, oss_path / rel,
                                   patterns, False, all_deletions)
    for c in all_changed:
        print("SYNC " + c)
    for dname in all_deletions:
        print("DEL  " + dname)
    if args.update_map and not args.dry_run:
        text = args.map.read_text(encoding="utf-8")
        sha = args.ref or subprocess.run(
            ["git", "-C", str(src_root), "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip()
        # update last_synced_commit for this entry block only
        marker = f"dist_name: {args.dist}"
        idx = text.index(marker)
        end = text.find("\n  - dist_name:", idx + 1)
        end = len(text) if end == -1 else end
        block = text[idx:end]
        import re
        block = re.sub(r'last_synced_commit: "[^"]*"',
                       f'last_synced_commit: "{sha}"', block, count=1)
        text = text[:idx] + block + text[end:]
        args.map.write_text(text, encoding="utf-8")
        print(f"map: last_synced_commit={sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
