#!/usr/bin/env python3
"""Verify the oss mirror of a published package matches its canonical repo.

Run from inside the canonical repo (or pass --src). Fetches the mapped
oss_path from hummbl-io/oss (public repo, anonymous sparse clone) unless
--oss-dir is given, then diffs each code_path between the canonical
checkout and the oss package dir.

Only entries with status "mirrored" are checked; others report SKIP.

Usage:
    python tools/check_package_mirror_drift.py --dist governed-compression
    python tools/check_package_mirror_drift.py --dist governed-compression --oss-dir /path/to/oss
    python tools/check_package_mirror_drift.py --dist governed-compression --map /path/to/package-mirrors.yaml

The script lives in hummbl-io/oss/tools/; canonical repos fetch it via
raw.githubusercontent.com (oss is public) — see the mirror-drift
workflow template in docs/architecture/package-mirror-sync-design.md.

Exit codes: 0 clean, 1 drift, 2 usage.
"""
from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import yaml

MAP_URL = ("https://raw.githubusercontent.com/hummbl-io/oss/main/"
           "package-mirrors.yaml")
OSS_CLONE = "https://github.com/hummbl-io/oss.git"


def excluded(rel: Path, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(part, pat) or fnmatch.fnmatch(str(rel), pat)
               for part in rel.parts for pat in patterns)


def file_map(root: Path, patterns: list[str]):
    out = {}
    if not root.exists():
        return out
    if root.is_file():
        return {} if excluded(Path(root.name), patterns) else {"": root}
    for p in root.rglob("*"):
        if p.is_file() and not excluded(p.relative_to(root), patterns):
            out[str(p.relative_to(root)).replace("\\", "/")] = p
    return out


def fetch_oss_package(oss_path: str, dest: Path):
    """Sparse-clone oss and check out only oss_path into dest."""
    clone = dest / "_oss"
    subprocess.run(
        ["git", "clone", "--depth", "1", "--filter=blob:none",
         "--sparse", OSS_CLONE, str(clone)],
        check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(clone), "sparse-checkout", "set", oss_path],
        check=True, capture_output=True)
    pkg = clone / oss_path
    if not pkg.is_dir():
        raise SystemExit(f"error: {oss_path} not found in oss clone")
    return pkg


def load_map(map_arg: str | None) -> dict:
    if map_arg:
        return yaml.safe_load(Path(map_arg).read_text(encoding="utf-8"))
    if urlparse(MAP_URL).scheme != "https":
        raise SystemExit("error: package-mirrors.yaml must be fetched over https")
    with urllib.request.urlopen(MAP_URL, timeout=30) as r:  # nosec B310
        return yaml.safe_load(r.read().decode("utf-8"))


def diff_code_paths(src_root: Path, oss_pkg: Path, entry: dict,
                    patterns: list[str]) -> list[str]:
    drift = []
    oss_path = entry["oss_path"]
    for rel in entry.get("code_paths", []):
        source, target = src_root / rel, oss_pkg / rel
        if not source.exists():
            drift.append(f"missing-in-canonical: {rel}")
            continue
        if not target.exists():
            drift.append(f"missing-in-oss: {rel}")
            continue
        sfiles = file_map(source, patterns)
        ofiles = file_map(target, patterns)
        for name in sorted(set(sfiles) | set(ofiles)):
            s, o = sfiles.get(name), ofiles.get(name)
            item = f"{rel}/{name}" if name else rel
            if s is None:
                drift.append(f"oss-only: {oss_path}/{item}")
            elif o is None:
                drift.append(f"missing-in-oss: {item}")
            elif s.read_bytes() != o.read_bytes():
                drift.append(f"differs: {item}")
    return drift


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dist", required=True)
    ap.add_argument("--src", type=Path, default=Path.cwd(),
                    help="canonical repo checkout (default: cwd)")
    ap.add_argument("--oss-dir", type=Path,
                    help="local oss checkout; skips the sparse clone")
    ap.add_argument("--map", help="local package-mirrors.yaml path")
    args = ap.parse_args(argv)

    doc = load_map(args.map)
    entry = next((m for m in doc.get("mirrors", [])
                  if m.get("dist_name") == args.dist), None)
    if entry is None:
        print(f"error: no mirror entry for {args.dist}", file=sys.stderr)
        return 2
    status = entry.get("status")
    if status != "mirrored":
        print(f"SKIP {args.dist}: status={status} (only 'mirrored' is gated)")
        return 0

    src_root = args.src.resolve()
    patterns = entry.get("exclude", [])

    with tempfile.TemporaryDirectory() as td:
        if args.oss_dir:
            oss_pkg = args.oss_dir.resolve() / entry["oss_path"]
        else:
            oss_pkg = fetch_oss_package(entry["oss_path"], Path(td))
        drift = diff_code_paths(src_root, oss_pkg, entry, patterns)

    if drift:
        for d in drift[:50]:
            print("DRIFT " + d)
        if len(drift) > 50:
            print(f"... and {len(drift) - 50} more")
        print(f"FAIL {args.dist}: {len(drift)} drifted paths "
              f"(canonical={entry['canonical_repo']}@{entry['canonical_ref']})")
        return 1
    print(f"OK {args.dist}: mirror matches canonical repo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
