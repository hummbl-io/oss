# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Shared input validation primitives for governance kernel modules (FW-OSS-KERNEL16-01)."""

from __future__ import annotations

import math
import re
from typing import Any

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def require_non_empty_str(value: Any, name: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def require_safe_id(value: Any, name: str = "agent_id") -> str:
    """Validate an identifier safe for filesystem paths (blocks traversal/separators)."""
    s = require_non_empty_str(value, name)
    if ".." in s or "/" in s or "\\" in s or not _SAFE_ID_RE.fullmatch(s):
        raise ValueError(f"{name} contains unsafe characters: {s!r}")
    return s


def require_exact_int(value: Any, name: str, *, minimum: int | None = None, maximum: int | None = None) -> int:
    if type(value) is bool or not isinstance(value, int):
        raise TypeError(f"{name} must be an exact int (not bool)")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be <= {maximum}")
    return value


def require_finite_float(
    value: Any,
    name: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    if type(value) is bool or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a finite number (not bool)")
    f = float(value)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite (got {value!r})")
    if minimum is not None and f < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    if maximum is not None and f > maximum:
        raise ValueError(f"{name} must be <= {maximum}")
    return f
