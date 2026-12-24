"""Canonical JSON serialization (RFC 8785 / JCS) and SHA-256 hashing.

Implements JSON Canonicalization Scheme (RFC 8785) using Python stdlib only,
plus HUMMBL's envelope null-omission convention and Git-commit-style transitive
hash chaining:

- ``canonical_json(obj)``: RFC 8785 JCS (compact, UTF-16 code-unit sorted keys,
  ES6 shortest round-trip numbers, raw UTF-8 strings, recursive None omission).
  Raises ``ValueError`` on ``NaN`` or ``Infinity`` (forbidden by RFC 8259/8785).
- ``canonical_hash(obj)``: Transitive SHA-256 over ``canonical_json`` excluding
  only ``signature`` (includes ``previous_hash`` so every chained hash commits
  transitively to the full ancestry).
- ``canonical_content_hash(obj)``: Chain-independent SHA-256 excluding
  ``previous_hash``, ``args_hash``, and ``signature``.
- ``canonical_hash_v1(record)`` and ``verify_sequence_v1(records)``: check records
  written before 0.3.0, which used a different hash.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from itertools import pairwise
from typing import Any

SIGNATURE_ONLY_EXCLUDE: frozenset[str] = frozenset({"signature"})
CONTENT_HASH_EXCLUDE: frozenset[str] = frozenset(
    {"previous_hash", "previous_hashes", "args_hash", "signature"}
)
CONTENT_HASH_V1_EXCLUDE: frozenset[str] = frozenset({"previous_hash", "args_hash", "signature"})


def _reject_lone_surrogates(value: str) -> None:
    """Reject unpaired UTF-16 surrogates before UTF-8 encoding."""
    for ch in value:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            raise ValueError(f"RFC 8785 forbids lone UTF-16 surrogate U+{code:04X}")


def _utf16_sort_key(key: str) -> bytes:
    """Sort key matching RFC 8785 §3.2.3 (UTF-16BE code-unit order)."""
    return key.encode("utf-16-be")


def format_jcs_number(value: int | float) -> str:
    """Format a finite number per RFC 8785 §3.2.2.3 (ECMAScript Number::toString).

    Integers use the same IEEE-754 binary64 representation as ECMAScript.
    Integers outside the binary64 exact-integer range are rejected rather than
    silently rounded.

    Raises ValueError for NaN, +/-Infinity, or out-of-range integers.
    """
    if isinstance(value, bool):
        raise TypeError("bool is not a JSON number")
    if isinstance(value, int):
        converted = float(value)
        if converted.is_integer() and int(converted) != value:
            raise ValueError(
                f"RFC 8785 integer is not exactly representable as binary64: {value!r}"
            )
        value = converted
    if not isinstance(value, float):
        raise TypeError(f"Expected int or float, got {type(value).__name__}")
    if math.isnan(value) or math.isinf(value):
        raise ValueError(f"RFC 8785 forbids non-finite JSON numbers: {value!r}")
    if value == 0.0:
        return "0"

    sign = "-" if value < 0 else ""
    ax = abs(value)
    raw = repr(ax)

    if "e" in raw or "E" in raw:
        mant, exp_str = raw.lower().split("e", 1)
        exp = int(exp_str)
    else:
        mant = raw
        exp = 0

    if "." in mant:
        int_part, frac_part = mant.split(".", 1)
        raw_digits = int_part + frac_part
        dot_pos = len(int_part)
    else:
        raw_digits = mant
        dot_pos = len(mant)

    # Count leading zeros to locate the first significant digit.
    lead_zeros = len(raw_digits) - len(raw_digits.lstrip("0"))
    digits = raw_digits.lstrip("0").rstrip("0")
    k = len(digits)
    # n is the decimal exponent such that ax = 0.<digits> * 10^n
    n = dot_pos - lead_zeros + exp

    if k <= n <= 21:
        return sign + digits + ("0" * (n - k))
    if 0 < n <= 21:
        return sign + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return sign + "0." + ("0" * (-n)) + digits

    e = n - 1
    exp_part = f"e+{e}" if e >= 0 else f"e{e}"
    if k == 1:
        return sign + digits + exp_part
    return sign + digits[0] + "." + digits[1:] + exp_part


def _encode_jcs(value: Any) -> str:
    """Recursively encode a Python value to RFC 8785 JCS JSON text."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return format_jcs_number(value)
    if isinstance(value, str):
        _reject_lone_surrogates(value)
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, Mapping):
        for k in value:
            if not isinstance(k, str):
                raise TypeError(f"JSON object keys must be str, got {type(k).__name__}")
            _reject_lone_surrogates(k)
        items: list[str] = []
        for k in sorted(value, key=_utf16_sort_key):
            v = value[k]
            if v is None:
                continue  # HUMMBL convention: omit null/absent object properties
            items.append(f"{json.dumps(k, ensure_ascii=False)}:{_encode_jcs(v)}")
        return "{" + ",".join(items) + "}"
    # Raw bytes are sequences of ints, so they would silently become a list of numbers.
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray, memoryview)):
        return "[" + ",".join(_encode_jcs(item) for item in value) + "]"
    raise TypeError(f"Unsupported type for JCS canonicalization: {type(value).__name__}")


def canonical_json(obj: Any) -> str:
    """Serialize ``obj`` to RFC 8785 (JCS) canonical JSON with null-key omission."""
    return _encode_jcs(obj)


def _strip_fields(obj: Any, exclude: set[str] | frozenset[str]) -> Any:
    """Return a copy of ``obj`` with excluded keys and None values removed."""
    if isinstance(obj, Mapping):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            if k in exclude or v is None:
                continue
            if k == "tuple_data" and isinstance(v, Mapping):
                cleaned[k] = {
                    dk: dv
                    for dk, dv in v.items()
                    if dk not in exclude and dv is not None
                }
            else:
                cleaned[k] = v
        return cleaned
    return obj


def sha256_hex(payload: str) -> str:
    """SHA-256 lowercase hex digest of a UTF-8 string."""
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def canonical_hash(
    obj: Mapping[str, Any],
    exclude_fields: set[str] | frozenset[str] | None = None,
) -> str:
    """Compute transitive SHA-256 hash over RFC 8785 canonical JSON.

    By default excludes only ``signature`` so that ``previous_hash`` is
    included in the digest (Git-commit-style transitive hash chaining).
    """
    exclude = SIGNATURE_ONLY_EXCLUDE if exclude_fields is None else exclude_fields
    cleaned = _strip_fields(obj, exclude)
    return sha256_hex(canonical_json(cleaned))


def canonical_content_hash(
    obj: Mapping[str, Any],
    exclude_fields: set[str] | frozenset[str] | None = None,
) -> str:
    """Compute chain-independent SHA-256 content hash over RFC 8785 JSON.

    Excludes ``previous_hash``, ``args_hash``, and ``signature`` by default.
    """
    exclude = CONTENT_HASH_EXCLUDE if exclude_fields is None else exclude_fields
    cleaned = _strip_fields(obj, exclude)
    return sha256_hex(canonical_json(cleaned))


def canonical_hash_v1(record: Mapping[str, Any]) -> str:
    """Hash a saved record the way releases before 0.3.0 did. Only for checking old records.

    Pass the record as it was loaded from JSON, not a rebuilt tuple: the old
    rule hashed Python's own JSON text, where ``0.0`` and ``0`` differ.
    """
    kept = {k: v for k, v in record.items() if k not in CONTENT_HASH_V1_EXCLUDE}
    return sha256_hex(
        json.dumps(kept, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    )


def verify_sequence_v1(
    records: Sequence[Mapping[str, Any]],
    *,
    require_genesis: bool = True,
    last_hash: str | None = None,
) -> bool:
    """Check a chain of saved records written by a release before 0.3.0.

    Each ``previous_hash`` must match the record before it. The old hash left
    ``previous_hash`` out, so this proves less than ``verify_sequence``: a
    changed link is caught only by its own neighbour.

    Nothing in the chain points at the last record, so a change to it goes
    unnoticed unless you pass ``last_hash``, its hash as recorded elsewhere.
    """
    if not records:
        return last_hash is None
    if last_hash is not None and canonical_hash_v1(records[-1]) != last_hash:
        return False
    if require_genesis and records[0].get("previous_hash") is not None:
        return False
    return all(
        curr.get("previous_hash") == canonical_hash_v1(prev)
        for prev, curr in pairwise(records)
    )
