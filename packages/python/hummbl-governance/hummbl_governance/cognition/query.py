# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Query engine for the Cognitive Ledger.

stdlib-only.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = ["filter_entries"]


def filter_entries(
    entries: list[dict],
    *,
    entry_type: str | None = None,
    scope: str | None = None,
    agent: str | None = None,
    since: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Filter *entries* by type, scope, agent, and a ``YYYY-MM-DD`` *since* date.

    Results are returned newest-first (reverse file order).  ``since`` compares
    against the entry timestamp's date prefix (UTC).
    """
    out: list[dict] = []
    for entry in reversed(entries):
        if entry_type and entry.get("type") != entry_type:
            continue
        if scope and entry.get("scope") != scope:
            continue
        if agent and entry.get("agent") != agent:
            continue
        if since:
            ts = str(entry.get("timestamp", ""))
            if ts[:10] < since:
                continue
        out.append(entry)
        if limit is not None and len(out) >= limit:
            break
    return out


def render(entry: dict, content_width: int = 120) -> str:
    """Render one entry as a compact JSON line for CLI output."""
    slim: dict[str, Any] = {
        "id": entry.get("id"),
        "timestamp": entry.get("timestamp"),
        "type": entry.get("type"),
        "agent": entry.get("agent"),
        "confidence": entry.get("confidence"),
        "content": str(entry.get("content", ""))[:content_width],
    }
    return json.dumps(slim, ensure_ascii=False)
