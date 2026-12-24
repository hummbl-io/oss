# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""P32 DisputeResolution — inter-agent conflict resolution primitive."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from ._validation import require_non_empty_str, require_safe_id


class DisputeStatus(str, Enum):
    OPEN = "OPEN"
    EVIDENCE_GATHERING = "EVIDENCE_GATHERING"
    MEDIATION = "MEDIATION"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


@dataclass
class DisputeCase:
    dispute_id: str
    claimant: str
    respondent: str
    subject: str
    status: DisputeStatus = DisputeStatus.OPEN
    evidence: list[dict[str, Any]] = field(default_factory=list)
    arbiter: str | None = None
    outcome: str | None = None
    rationale: str | None = None
    resolution_hash: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    resolved_at: str | None = None


class DisputeResolution:
    """Manages inter-agent disputes with mandatory independent adjudication."""

    def __init__(self) -> None:
        self._cases: dict[str, DisputeCase] = {}

    def open_dispute(self, claimant: str, respondent: str, subject: str) -> DisputeCase:
        c = require_safe_id(claimant, "claimant")
        r = require_safe_id(respondent, "respondent")
        if c == r:
            raise ValueError("claimant and respondent must be distinct agents")
        subj = require_non_empty_str(subject, "subject")
        case = DisputeCase(dispute_id=f"disp-{uuid.uuid4().hex[:12]}", claimant=c, respondent=r, subject=subj)
        self._cases[case.dispute_id] = case
        return case

    def submit_evidence(self, dispute_id: str, submitter: str, summary: str, ref: str) -> DisputeCase:
        case = self._get(dispute_id)
        if case.status in (DisputeStatus.RESOLVED, DisputeStatus.ESCALATED):
            raise ValueError(f"Cannot submit evidence to terminal dispute {dispute_id}")
        sub = require_safe_id(submitter, "submitter")
        summary_s = require_non_empty_str(summary, "summary")
        ref_s = require_non_empty_str(ref, "ref")
        case.evidence.append({
            "submitter": sub,
            "summary": summary_s,
            "ref": ref_s,
            "submitted_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        })
        if case.status == DisputeStatus.OPEN:
            case.status = DisputeStatus.EVIDENCE_GATHERING
        return case

    def resolve(self, dispute_id: str, arbiter: str, outcome: str, rationale: str) -> DisputeCase:
        case = self._get(dispute_id)
        if case.status in (DisputeStatus.RESOLVED, DisputeStatus.ESCALATED):
            raise ValueError(f"Dispute {dispute_id} is already terminal ({case.status.value})")
        arb = require_safe_id(arbiter, "arbiter")
        if arb in (case.claimant, case.respondent):
            raise PermissionError("Independent arbiter required: disputants cannot adjudicate their own dispute")
        if not case.evidence:
            raise ValueError("Cannot resolve dispute without submitted evidence")
        case.arbiter = arb
        case.outcome = require_non_empty_str(outcome, "outcome")
        case.rationale = require_non_empty_str(rationale, "rationale")
        case.status = DisputeStatus.RESOLVED
        case.resolved_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        payload = json.dumps(
            {
                "dispute_id": case.dispute_id,
                "claimant": case.claimant,
                "respondent": case.respondent,
                "arbiter": case.arbiter,
                "outcome": case.outcome,
                "evidence_count": len(case.evidence),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        case.resolution_hash = hashlib.sha256(payload).hexdigest()
        return case

    def escalate(self, dispute_id: str, reason: str) -> DisputeCase:
        case = self._get(dispute_id)
        if case.status == DisputeStatus.RESOLVED:
            raise ValueError(f"Cannot escalate resolved dispute {dispute_id}")
        case.status = DisputeStatus.ESCALATED
        case.rationale = require_non_empty_str(reason, "reason")
        case.resolved_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        return case

    def get(self, dispute_id: str) -> DisputeCase:
        return self._get(dispute_id)

    def _get(self, dispute_id: str) -> DisputeCase:
        if dispute_id not in self._cases:
            raise KeyError(f"Unknown dispute_id: {dispute_id}")
        return self._cases[dispute_id]
