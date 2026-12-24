# Copyright 2024-2026 Reuben Bowlby
# SPDX-License-Identifier: MIT OR Apache-2.0

"""P33 Succession — governed authority transfer primitive for continuity."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

from ._validation import require_non_empty_str, require_safe_id


class SuccessionState(str, Enum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    TRANSFERRED = "TRANSFERRED"
    REVOKED = "REVOKED"


@dataclass
class SuccessionRecord:
    transfer_id: str
    role_id: str
    predecessor: str
    successor: str
    predecessor_scopes: tuple[str, ...]
    transferred_scopes: tuple[str, ...]
    state: SuccessionState = SuccessionState.PROPOSED
    operator_approval_receipt: str | None = None
    handover_hash: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    completed_at: str | None = None


class Succession:
    """Enforces scope-attenuated, operator-approved authority transfers (D5)."""

    def __init__(self) -> None:
        self._records: dict[str, SuccessionRecord] = {}

    def propose_transfer(
        self,
        role_id: str,
        predecessor: str,
        successor: str,
        predecessor_scopes: list[str],
        transferred_scopes: list[str],
    ) -> SuccessionRecord:
        role = require_safe_id(role_id, "role_id")
        pred = require_safe_id(predecessor, "predecessor")
        succ = require_safe_id(successor, "successor")
        if pred == succ:
            raise ValueError("predecessor and successor must be distinct")
        pred_set = {require_non_empty_str(s, "predecessor_scope") for s in predecessor_scopes}
        trans_set = {require_non_empty_str(s, "transferred_scope") for s in transferred_scopes}
        if not trans_set:
            raise ValueError("transferred_scopes must be non-empty")
        if not trans_set.issubset(pred_set):
            extra = sorted(trans_set - pred_set)
            raise PermissionError(f"Scope escalation blocked: successor requested unheld scopes {extra}")
        rec = SuccessionRecord(
            transfer_id=f"succ-{uuid.uuid4().hex[:12]}",
            role_id=role,
            predecessor=pred,
            successor=succ,
            predecessor_scopes=tuple(sorted(pred_set)),
            transferred_scopes=tuple(sorted(trans_set)),
        )
        self._records[rec.transfer_id] = rec
        return rec

    def approve_transfer(self, transfer_id: str, operator_receipt: str) -> SuccessionRecord:
        rec = self._get(transfer_id)
        if rec.state != SuccessionState.PROPOSED:
            raise ValueError(f"Transfer {transfer_id} is not in PROPOSED state")
        rec.operator_approval_receipt = require_non_empty_str(operator_receipt, "operator_receipt")
        rec.state = SuccessionState.APPROVED
        return rec

    def execute_transfer(self, transfer_id: str) -> SuccessionRecord:
        rec = self._get(transfer_id)
        if rec.state != SuccessionState.APPROVED or not rec.operator_approval_receipt:
            raise PermissionError("D5 violation: operator approval required before executing authority succession")
        rec.state = SuccessionState.TRANSFERRED
        rec.completed_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        payload = json.dumps(
            {
                "transfer_id": rec.transfer_id,
                "role_id": rec.role_id,
                "predecessor": rec.predecessor,
                "successor": rec.successor,
                "transferred_scopes": list(rec.transferred_scopes),
                "operator_approval_receipt": rec.operator_approval_receipt,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        rec.handover_hash = hashlib.sha256(payload).hexdigest()
        return rec

    def revoke_transfer(self, transfer_id: str) -> SuccessionRecord:
        rec = self._get(transfer_id)
        if rec.state == SuccessionState.TRANSFERRED:
            raise ValueError(f"Transfer {transfer_id} already completed")
        rec.state = SuccessionState.REVOKED
        return rec

    def _get(self, transfer_id: str) -> SuccessionRecord:
        if transfer_id not in self._records:
            raise KeyError(f"Unknown transfer_id: {transfer_id}")
        return self._records[transfer_id]
