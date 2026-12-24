# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""P40 DraftSweeper — tracks draft age and flags stale drafts for mandatory review."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ._validation import require_exact_int, require_non_empty_str


@dataclass(frozen=True)
class DraftRecord:
    draft_id: str
    owner: str
    created_at: str
    status: str = "draft"


class DraftSweeper:
    """Identifies drafts exceeding configurable maximum age without auto-promoting (D5)."""

    def __init__(self, max_age_days: int = 14) -> None:
        self.max_age_days = require_exact_int(max_age_days, "max_age_days", minimum=1)
        self._drafts: dict[str, DraftRecord] = {}

    def register_draft(self, draft_id: str, owner: str, created_at: str, status: str = "draft") -> DraftRecord:
        did = require_non_empty_str(draft_id, "draft_id")
        own = require_non_empty_str(owner, "owner")
        cat = require_non_empty_str(created_at, "created_at")
        # Validate ISO timestamp eagerly
        self._parse_iso(cat)
        rec = DraftRecord(draft_id=did, owner=own, created_at=cat, status=require_non_empty_str(status, "status"))
        self._drafts[did] = rec
        return rec

    def sweep(self, *, now: datetime | None = None) -> dict[str, Any]:
        ref = now.astimezone(timezone.utc) if now is not None else datetime.now(timezone.utc)
        cutoff = ref - timedelta(days=self.max_age_days)
        overdue: list[dict[str, Any]] = []
        active: list[str] = []
        for rec in self._drafts.values():
            if rec.status != "draft":
                continue
            created = self._parse_iso(rec.created_at)
            age_days = round((ref - created).total_seconds() / 86400.0, 2)
            if created < cutoff:
                overdue.append({
                    "draft_id": rec.draft_id,
                    "owner": rec.owner,
                    "created_at": rec.created_at,
                    "age_days": age_days,
                    "action": "MANDATORY_REVIEW",
                })
            else:
                active.append(rec.draft_id)
        overdue.sort(key=lambda item: (-item["age_days"], item["draft_id"]))
        return {
            "checked_at": ref.isoformat().replace("+00:00", "Z"),
            "max_age_days": self.max_age_days,
            "overdue_count": len(overdue),
            "overdue": overdue,
            "active_draft_ids": sorted(active),
        }

    @staticmethod
    def _parse_iso(ts: str) -> datetime:
        cleaned = ts.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
