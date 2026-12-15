"""Canonical serialization helpers shared across Python tuple implementations.

Re-exports the single canonical RFC 8785 (JCS) + Git-commit transitive hashing
implementation from ``hummbl_tuples.canonical``.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PKG_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from hummbl_tuples.canonical import (
    CONTENT_HASH_EXCLUDE,
    SIGNATURE_ONLY_EXCLUDE,
    canonical_content_hash,
    canonical_hash,
    canonical_json,
    format_jcs_number,
    sha256_hex,
)

__all__ = [
    "CONTENT_HASH_EXCLUDE",
    "SIGNATURE_ONLY_EXCLUDE",
    "canonical_content_hash",
    "canonical_hash",
    "canonical_json",
    "format_jcs_number",
    "sha256_hex",
]
