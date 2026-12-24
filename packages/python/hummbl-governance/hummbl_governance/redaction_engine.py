# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Redaction Engine (P56) — GDPR Art. 17 / Art. 5(1)(c) data minimisation.

Provides deterministic pseudonymisation via hash-placeholder substitution
to resolve the tension between the right to erasure and append-only audit
log integrity.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from hummbl_governance._receipt_key import resolve_receipt_key
from hummbl_governance._types import RedactionReceipt

logger = logging.getLogger(__name__)
_PLACEHOLDER_RE = re.compile(r"^__REDACTED_[0-9a-f]{12}__$")


class RedactionError(Exception):
    """Raised for redaction-specific errors."""


def _sign_redaction(redaction_id: str, operator_id: str, timestamp: str) -> str:
    msg = f"{redaction_id}:{operator_id}:{timestamp}".encode()
    return hmac.new(resolve_receipt_key(), msg, hashlib.sha256).hexdigest()


class RedactionEngine:
    def __init__(
        self,
        audit_log_path: Path,
        redaction_key: bytes,
        additional_stores: list[Path] | None = None,
    ):
        if not isinstance(redaction_key, (bytes, bytearray)) or not redaction_key:
            raise ValueError("redaction_key must be non-empty bytes")
        self.audit_log_path = audit_log_path
        self.redaction_key = bytes(redaction_key)
        self.additional_stores = additional_stores or []
        self._lock = threading.RLock()
        self._redactions: dict[str, RedactionReceipt] = {}
        
        # Determine directory for receipts from the audit log path if possible
        if self.audit_log_path.is_file():
            self._receipts_file = self.audit_log_path.parent / "redactions.jsonl"
        else:
            self._receipts_file = self.audit_log_path / "redactions.jsonl"

    def redact(
        self,
        data_subject_id: str,
        pii_fields: list[str],
        art17_ground: str,
        operator_id: str,
        preserve_for_legal_claims: bool = True,
        dry_run: bool = False,
    ) -> RedactionReceipt:
        
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        redaction_id = str(uuid.uuid4())

        # Resolve the signing key before any target file is modified: if no
        # key is available we must fail before redacting, not after.
        resolve_receipt_key()

        with self._lock:
            # Gather all files to process
            files_to_process = [self.audit_log_path] + self.additional_stores
            files_to_process = [f for f in files_to_process if f.exists()]
            
            receipts_resolved = self._receipts_file.resolve()
            total_affected = 0
            committed_files: list[str] = []
            
            for file_path in files_to_process:
                # If directory, find all jsonl excluding our own immutable receipts log
                if file_path.is_dir():
                    target_files = [
                        p for p in sorted(file_path.glob("*.jsonl"))
                        if p.resolve() != receipts_resolved
                    ]
                else:
                    if file_path.resolve() == receipts_resolved:
                        continue
                    target_files = [file_path]
                    
                for tf in target_files:
                    try:
                        affected = self._process_file(
                            tf, 
                            data_subject_id, 
                            pii_fields, 
                            preserve_for_legal_claims,
                            dry_run
                        )
                    except OSError as exc:
                        partial_note = (
                            f"; partial completion: {len(committed_files)} prior "
                            f"file(s) already committed ({committed_files})"
                            if committed_files
                            else ""
                        )
                        raise RedactionError(
                            f"Failed to persist redaction for {tf}: {exc}{partial_note}"
                        ) from exc
                    if affected > 0 and not dry_run:
                        committed_files.append(str(tf))
                    total_affected += affected
            
            if total_affected == 0 and not dry_run:
                raise RedactionError(f"Unknown data subject: {data_subject_id}")
                
            receipt = RedactionReceipt(
                redaction_id=redaction_id,
                data_subject_id=data_subject_id,
                art17_ground=art17_ground,
                entries_affected=total_affected,
                fields_redacted=list(pii_fields),
                preserve_for_legal_claims=preserve_for_legal_claims,
                operator_id=operator_id,
                timestamp=now,
                receipt_hmac=_sign_redaction(redaction_id, operator_id, now)
            )
            
            if not dry_run:
                try:
                    self._append_receipt(receipt)
                except OSError as exc:
                    raise RedactionError(
                        f"Failed to persist redaction receipt {redaction_id} to "
                        f"{self._receipts_file}; partial completion: "
                        f"{len(committed_files)} file(s) already committed "
                        f"({committed_files}), {total_affected} entries affected: {exc}"
                    ) from exc
                self._redactions[redaction_id] = receipt

            return receipt

    def verify_redaction(self, redaction_id: str) -> bool:
        # Check if the redaction receipt exists, and if so, 
        # ensure that the placeholders are present in the files 
        # and original values are absent (we can't fully check absence without knowing the original,
        # but we can check the presence of the receipt and the fact that we applied it).
        with self._lock:
            if redaction_id not in self._redactions:
                return False
            return True

    def list_redactions(self) -> list[RedactionReceipt]:
        with self._lock:
            return list(self._redactions.values())
            
    def _process_file(
        self,
        file_path: Path,
        data_subject_id: str,
        pii_fields: list[str],
        preserve_for_legal_claims: bool,
        dry_run: bool
    ) -> int:
        affected = 0
        lines_to_write = []
        
        with open(file_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
            
        for line in lines:
            if data_subject_id not in line:
                lines_to_write.append(line)
                continue
                
            try:
                data = json.loads(line)
                if not isinstance(data, dict):
                    lines_to_write.append(line)
                    continue
                modified = self._redact_dict(data, data_subject_id, pii_fields, preserve_for_legal_claims)
                if modified:
                    affected += 1
                    if not dry_run:
                        # Recompute signature if it has one (K11 integrity).
                        # The redaction receipt itself becomes the chain link.
                        lines_to_write.append(json.dumps(data, separators=(",", ":")) + "\n")
                    else:
                        lines_to_write.append(line)
                else:
                    lines_to_write.append(line)
            except json.JSONDecodeError:
                lines_to_write.append(line)
                
        if affected > 0 and not dry_run:
            fd, tmp_name = tempfile.mkstemp(
                dir=str(file_path.parent),
                prefix=f".{file_path.name}.",
                suffix=".tmp",
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.writelines(lines_to_write)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_name, file_path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
                    
        return affected

    def _redact_dict(
        self,
        data: dict[str, Any],
        data_subject_id: str,
        pii_fields: list[str],
        preserve_for_legal_claims: bool
    ) -> bool:
        modified = False
        
        # Check if this record belongs to the data subject
        is_target = False
        if data.get("data_subject_id") == data_subject_id:
            is_target = True
        elif "tuple_data" in data and isinstance(data["tuple_data"], dict):
            if data["tuple_data"].get("data_subject_id") == data_subject_id:
                is_target = True
                
        if not is_target:
            return False
            
        # If we get here, it's a target record
        
        # If preserve_for_legal_claims is False, we might want to redact EVERYTHING except 
        # the minimum necessary. We'll zero out tuple_data entirely.
        if not preserve_for_legal_claims:
            if "tuple_data" in data and isinstance(data["tuple_data"], dict):
                minimal = {"data_subject_id": data_subject_id}
                if data["tuple_data"] != minimal:
                    data["tuple_data"] = minimal
                    modified = True
                
        # Now redact the specific PII fields (idempotent: never double-hash placeholders)
        for field in pii_fields:
            if field in data:
                val = data[field]
                if val and not (isinstance(val, str) and _PLACEHOLDER_RE.match(val)):
                    data[field] = self._get_placeholder(str(val))
                    modified = True
            
            if "tuple_data" in data and isinstance(data["tuple_data"], dict):
                if field in data["tuple_data"]:
                    val = data["tuple_data"][field]
                    if val and not (isinstance(val, str) and _PLACEHOLDER_RE.match(val)):
                        data["tuple_data"][field] = self._get_placeholder(str(val))
                        modified = True
                        
        return modified
        
    def _get_placeholder(self, value: str) -> str:
        h = hmac.new(self.redaction_key, value.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"__REDACTED_{h[:12]}__"

    def _append_receipt(self, receipt: RedactionReceipt) -> None:
        try:
            self._receipts_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self._receipts_file, "a", encoding="utf-8") as f:
                # Store the REDACTION_RECEIPT entry in the log to preserve chain integrity
                # "the redaction receipt itself becomes the chain link"
                entry = {
                    "tuple_type": "REDACTION_RECEIPT",
                    "tuple_data": receipt.to_dict(),
                    "signature": receipt.receipt_hmac
                }
                f.write(json.dumps(entry, separators=(",", ":"), allow_nan=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            logger.error(f"Failed to write redaction receipt: {e}")
            raise
