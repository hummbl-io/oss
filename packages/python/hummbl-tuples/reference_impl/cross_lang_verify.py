#!/usr/bin/env python3
"""Cross-language RFC 8785 (JCS) & transitive hash-chain verification.

Verifies byte-identical canonical JSON, transitive ``hash``, and
chain-independent ``content_hash`` across Python, TypeScript (Node), Go,
and Rust against ``reference_impl/conformance_vectors.jsonl``.

Usage:
    python reference_impl/cross_lang_verify.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REF_DIR = Path(__file__).resolve().parent
PKG_ROOT = REF_DIR.parent
VECTORS_PATH = REF_DIR / "conformance_vectors.jsonl"

if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from hummbl_tuples.canonical import (
    canonical_content_hash,
    canonical_hash,
    canonical_json,
)


def verify_python() -> bool:
    lines = [l for l in VECTORS_PATH.read_text(encoding="utf-8").split("\n") if l.strip()]
    if len(lines) < 20:
        print(f"  Python: FAIL — expected >=20 vectors, got {len(lines)}")
        return False
    for line in lines:
        vec = json.loads(line)
        t = vec["tuple"]
        if canonical_json(t) != vec["canonical_json"]:
            print(f"  Python: FAIL canonical_json on {vec['name']}")
            return False
        if canonical_hash(t) != vec["hash"]:
            print(f"  Python: FAIL hash on {vec['name']}")
            return False
        if canonical_content_hash(t) != vec["content_hash"]:
            print(f"  Python: FAIL content_hash on {vec['name']}")
            return False
    print(f"  Python: PASS ({len(lines)}/{len(lines)} vectors)")
    return True


def _run_suite(label: str, cmd: list[str], cwd: Path, timeout: int = 60) -> bool:
    try:
        res = subprocess.run(cmd, check=False, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        print(f"  {label}: SKIP (toolchain not installed)")
        return True
    except subprocess.TimeoutExpired:
        print(f"  {label}: FAIL (timed out after {timeout}s)")
        return False
    if res.returncode == 0:
        summary = (res.stdout.strip().splitlines() or ["PASS"])[-1]
        print(f"  {label}: PASS — {summary}")
        return True
    print(f"  {label}: FAIL (exit {res.returncode})")
    if res.stdout:
        print(res.stdout[-500:])
    if res.stderr:
        print(res.stderr[-500:])
    return False


def main() -> int:
    print("Cross-Language RFC 8785 (JCS) & Transitive Hash Verification")
    ok = True
    ok &= verify_python()
    ok &= _run_suite(
        "TypeScript",
        ["node", "--experimental-strip-types", str(REF_DIR / "typescript" / "conformance_test.ts")],
        cwd=REF_DIR / "typescript",
    )
    ok &= _run_suite(
        "Go",
        ["go", "test", "-v", "./..."],
        cwd=REF_DIR / "go",
    )
    ok &= _run_suite(
        "Rust",
        ["cargo", "test", "--lib", "--", "--nocapture"],
        cwd=REF_DIR / "rust",
        timeout=120,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
