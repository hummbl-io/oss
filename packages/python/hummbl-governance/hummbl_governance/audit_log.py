# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Audit Log -- Append-only JSONL governance audit log.

Implements an append-only audit log with daily file rotation,
configurable retention, HMAC integrity, and query capabilities.

Usage:
    from hummbl_governance import AuditLog

    log = AuditLog(base_dir="/tmp/audit")
    log.append(
        intent_id="intent-1",
        task_id="task-1",
        tuple_type="CONTRACT",
        tuple_data={"name": "test-contract"},
        signature="hmac-hex-here",
    )

    for entry in log.query_by_intent("intent-1"):
        print(entry.entry_id, entry.tuple_type)

Stdlib-only. Zero third-party dependencies.
"""

from __future__ import annotations

import copy
import gzip
import hmac
import json
import logging
import os
import re
import shutil
import threading
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable, Literal

from hummbl_governance._types import AuditEntry

logger = logging.getLogger(__name__)

DEFAULT_RETENTION_DAYS = 180
ROTATION_SIZE_BYTES = 10 * 1024 * 1024  # 10MB
_SAFE_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_UTC_Z_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$"
)
_ISO_FRAC_TIMESTAMP_RE = re.compile(
    r"^(?P<head>\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2})"
    r"(?:[.,](?P<frac>\d+))?"
    r"(?P<tz>Z|z|[+-]\d{2}:?\d{2}(?::?\d{2})?)?$"
)


def _parse_utc_instant(raw: str) -> tuple[datetime, str] | None:
    """Parse an ISO-8601 timestamp into a comparable ``(utc_second, frac)`` key.

    ``utc_second`` is a UTC-aware ``datetime`` at whole-second granularity and
    ``frac`` is the fractional digit string with trailing zeros stripped, which
    compares lexicographically in exact numeric order over ``[0, 1)`` for any
    fractional precision (including sub-microsecond digits).

    Naive ISO-8601 dates/datetimes are interpreted as UTC for backward
    compatibility with prefix-style ``since`` filters. Returns ``None`` if
    ``raw`` cannot be parsed as an ISO-8601 timestamp.
    """
    if not isinstance(raw, str) or not raw:
        return None
    match = _ISO_FRAC_TIMESTAMP_RE.fullmatch(raw)
    if match is not None:
        head = match.group("head")
        frac = (match.group("frac") or "").rstrip("0")
        tz = match.group("tz") or "+00:00"
        if tz in ("Z", "z"):
            tz = "+00:00"
        try:
            dt = datetime.fromisoformat(f"{head}{tz}").astimezone(timezone.utc)
        except (ValueError, OverflowError):
            return None
        return (dt.replace(microsecond=0), frac)
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    try:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
    except OverflowError:
        return None
    frac = f"{dt.microsecond:06d}".rstrip("0")
    return (dt.replace(microsecond=0), frac)

# Error codes
E_AUDIT_INCOMPLETE = "E_AUDIT_INCOMPLETE"
E_AUDIT_IMMUTABLE = "E_AUDIT_IMMUTABLE"
E_AMENDMENT_TARGET_MISSING = "E_AMENDMENT_TARGET_MISSING"
E_VERIFICATION_REF_INVALID = "E_VERIFICATION_REF_INVALID"
E_EVIDENCE_REQUIRED = "E_EVIDENCE_REQUIRED"
E_AUDIT_SIGNATURE_INVALID = "E_AUDIT_SIGNATURE_INVALID"

# Supported tuple types
TUPLE_TYPES = ("DCTX", "CONTRACT", "EVIDENCE", "ATTEST", "DCT", "SYSTEM")
TupleType = Literal["DCTX", "CONTRACT", "EVIDENCE", "ATTEST", "DCT", "SYSTEM"]


class AuditLog:
    """Append-only governance audit log.

    Features:
        - Atomic append-only writes
        - Daily file rotation
        - Configurable retention (default 180 days)
        - Query by intent, task, entry ID, contract
        - Amendment chain tracking
        - Optional async buffering
        - Thread-safe

    Args:
        base_dir: Directory for audit log files.
        retention_days: Days to retain logs (default 180).
        enable_async: Enable async write buffering (default False).
        require_signature: If True (default), rejects unsigned entries.
        file_prefix: Prefix for log filenames (default "governance").
        hmac_key: Optional HMAC-SHA256 key (bytes). When set, append()
            cryptographically verifies caller-supplied signature against
            HMAC-SHA256 over a canonical entry form, and verify_entry()
            re-verifies any entry. When None (default, backward-compatible),
            signature presence is checked but contents are not verified.
            Callers should compute the signature as:
                hmac.new(key, AuditLog.canonical_bytes(entry), sha256).hexdigest()
    """

    def __init__(
        self,
        base_dir: Path | str,
        retention_days: int = DEFAULT_RETENTION_DAYS,
        enable_async: bool = False,
        require_signature: bool = True,
        file_prefix: str = "governance",
        hmac_key: bytes | None = None,
    ):
        if (
            not isinstance(file_prefix, str)
            or not _SAFE_PREFIX_RE.fullmatch(file_prefix)
            or ".." in file_prefix
        ):
            raise ValueError(f"Invalid file_prefix: {file_prefix!r}")
        self._base_dir = Path(base_dir)
        self._retention_days = retention_days
        self._enable_async = enable_async
        self._require_signature = require_signature
        self._file_prefix = file_prefix
        self._hmac_key = hmac_key

        self._base_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._base_dir, 0o700)
        except OSError as exc:
            logger.warning(
                "Could not enforce 0o700 permissions on audit base dir %s: %s",
                self._base_dir,
                exc,
            )

        self._lock = threading.RLock()
        self._buffer: list[AuditEntry] = []
        self._buffer_lock = threading.RLock()
        self._current_file: Path | None = None
        self._file_handle: Any = None
        # In-memory index for O(1) query_by_entry_id. Built lazily on first
        # query and invalidated on append. Maps entry_id -> AuditEntry.
        # Without this index, query_by_entry_id does a full file scan on
        # every call — O(n) per query, O(n²) for chain tracing (explain()).
        self._entry_index: dict[str, AuditEntry] | None = None
        self._index_lock = threading.RLock()

    @property
    def has_hmac_key(self) -> bool:
        """Return True when an HMAC key is configured for signing/verification."""
        return self._hmac_key is not None

    def _get_current_file(self) -> Path:
        """Get current log file path (daily rotation)."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return self._base_dir / f"{self._file_prefix}-{today}.jsonl"

    def _rotate_if_needed(self) -> None:
        """Check and perform file rotation if needed."""
        current = self._get_current_file()
        if self._current_file != current:
            if self._file_handle:
                self._file_handle.close()
                self._file_handle = None
            self._current_file = current

        if current.exists() and current.stat().st_size > ROTATION_SIZE_BYTES:
            if self._file_handle:
                self._file_handle.close()
                self._file_handle = None
            compressed = current.with_suffix(".jsonl.gz")
            with open(current, "rb") as f_in, gzip.open(compressed, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
            current.unlink()

    def _open_file(self) -> Any:
        """Open current log file for appending."""
        if self._file_handle is None or self._file_handle.closed:
            self._current_file = self._get_current_file()
            self._file_handle = open(self._current_file, "a", encoding="utf-8")
        return self._file_handle

    def _validate_append(
        self,
        tuple_type: TupleType,
        signature: str | None,
        require_signature: bool | None,
        verification_id: str | None,
        amendment_of: str | None,
    ) -> str | None:
        """Validate preconditions for append. Returns error code or None."""
        sig_required = require_signature if require_signature is not None else self._require_signature
        if sig_required and not signature:
            return E_AUDIT_IMMUTABLE

        if tuple_type == "ATTEST":
            if verification_id is None:
                return E_EVIDENCE_REQUIRED
            ref_entry = self.query_by_entry_id(verification_id)
            if ref_entry is None or ref_entry.tuple_type != "EVIDENCE":
                return E_VERIFICATION_REF_INVALID

        if amendment_of is not None:
            if self.query_by_entry_id(amendment_of) is None:
                return E_AMENDMENT_TARGET_MISSING

        return None

    def append(
        self,
        intent_id: str,
        task_id: str,
        tuple_type: TupleType,
        tuple_data: dict[str, Any],
        signature: str | None = None,
        require_signature: bool | None = None,
        contract_id: str | None = None,
        capability_token_id: str | None = None,
        verification_id: str | None = None,
        amendment_of: str | None = None,
        *,
        auto_sign: bool = False,
        entry_id: str | None = None,
        timestamp: str | None = None,
    ) -> tuple[bool, str | None]:
        """Append entry to audit log.

        Args:
            intent_id: Root intent identifier.
            task_id: Task identifier.
            tuple_type: Type of tuple (DCTX, CONTRACT, EVIDENCE, ATTEST, DCT, SYSTEM).
            tuple_data: The tuple data.
            signature: HMAC signature.
            require_signature: Override instance-level signature requirement.
            contract_id: Cross-link to governing CONTRACT entry.
            capability_token_id: Cross-link to authorizing DCT entry.
            verification_id: Cross-link from ATTEST to EVIDENCE entry.
            amendment_of: entry_id of the entry being amended.
            auto_sign: If True and hmac_key is configured and signature is None,
                compute and attach the canonical HMAC-SHA256 signature on the
                constructed AuditEntry before writing.
            entry_id: Optional caller-supplied entry_id (enables pre-signing
                AuditLog.canonical_bytes(entry) before calling append()).
            timestamp: Optional caller-supplied ISO-8601 UTC timestamp (enables
                pre-signing AuditLog.canonical_bytes(entry) before append()).

        Returns:
            Tuple of (success, error_code).
        """
        if auto_sign and self._hmac_key is None:
            return False, E_AUDIT_IMMUTABLE

        if timestamp is not None:
            if (
                not isinstance(timestamp, str)
                or not _UTC_Z_TIMESTAMP_RE.fullmatch(timestamp)
            ):
                return False, E_AUDIT_INCOMPLETE
            try:
                datetime.fromisoformat(timestamp[:-1] + "+00:00")
            except ValueError:
                return False, E_AUDIT_INCOMPLETE
            resolved_timestamp = timestamp
        else:
            resolved_timestamp = (
                datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            )

        if entry_id is not None:
            if not isinstance(entry_id, str) or not entry_id.strip():
                return False, E_AUDIT_INCOMPLETE
            resolved_entry_id = entry_id
        else:
            resolved_entry_id = str(uuid.uuid4())

        will_auto_sign = (
            auto_sign and signature is None and self._hmac_key is not None
        )
        error = self._validate_append(
            tuple_type,
            signature,
            False if will_auto_sign else require_signature,
            verification_id,
            amendment_of,
        )
        if error:
            return False, error

        snapshot_data = copy.deepcopy(tuple_data)

        with self._lock, self._buffer_lock:
            if entry_id is not None:
                if (
                    any(e.entry_id == resolved_entry_id for e in self._buffer)
                    or self.query_by_entry_id(resolved_entry_id) is not None
                ):
                    return False, E_AUDIT_IMMUTABLE

            entry = AuditEntry(
                timestamp=resolved_timestamp,
                entry_id=resolved_entry_id,
                intent_id=intent_id,
                task_id=task_id,
                tuple_type=tuple_type,
                tuple_data=snapshot_data,
                signature=signature,
                contract_id=contract_id,
                capability_token_id=capability_token_id,
                verification_id=verification_id,
                amendment_of=amendment_of,
            )

            if will_auto_sign:
                entry = replace(entry, signature=self._compute_signature(entry))
            elif self._hmac_key is not None and signature is not None:
                if not isinstance(signature, str):
                    return False, E_AUDIT_SIGNATURE_INVALID
                expected = self._compute_signature(entry)
                if not hmac.compare_digest(
                    expected.encode("utf-8", errors="surrogateescape"),
                    signature.encode("utf-8", errors="surrogateescape"),
                ):
                    return False, E_AUDIT_SIGNATURE_INVALID

            if self._enable_async:
                return self._append_async(entry)
            else:
                return self._append_sync(entry)

    def _append_sync(self, entry: AuditEntry) -> tuple[bool, str | None]:
        """Synchronous append with atomic write."""
        with self._lock:
            try:
                self._rotate_if_needed()
                f = self._open_file()
                f.write(entry.to_jsonl() + "\n")
                f.flush()
                os.fsync(f.fileno())
                if self._current_file:
                    try:
                        self._current_file.chmod(0o600)
                    except OSError:
                        pass
                # Update the entry index incrementally.
                with self._index_lock:
                    if self._entry_index is not None:
                        self._entry_index[entry.entry_id] = entry
                return True, None
            except (IOError, OSError):
                return False, E_AUDIT_INCOMPLETE

    def _append_async(self, entry: AuditEntry) -> tuple[bool, str | None]:
        """Async append to buffer."""
        with self._buffer_lock:
            self._buffer.append(entry)
            if len(self._buffer) >= 100:
                return self._flush_buffer()
            return True, None

    def _flush_buffer(self) -> tuple[bool, str | None]:
        """Flush async buffer to disk."""
        with self._lock, self._buffer_lock:
            if not self._buffer:
                return True, None
            try:
                self._rotate_if_needed()
                f = self._open_file()
                for entry in self._buffer:
                    f.write(entry.to_jsonl() + "\n")
                f.flush()
                os.fsync(f.fileno())
                if self._current_file:
                    try:
                        self._current_file.chmod(0o600)
                    except OSError:
                        pass
                with self._index_lock:
                    if self._entry_index is not None:
                        for entry in self._buffer:
                            self._entry_index[entry.entry_id] = entry
                self._buffer.clear()
                return True, None
            except (IOError, OSError):
                return False, E_AUDIT_INCOMPLETE

    def query_by_intent(
        self, intent_id: str, tuple_type: TupleType | None = None, since: str | None = None
    ) -> Iterator[AuditEntry]:
        """Query entries by intent_id."""
        yield from self._query(
            lambda e: e.intent_id == intent_id, tuple_type=tuple_type, since=since
        )

    def query_by_task(
        self, task_id: str, tuple_type: TupleType | None = None
    ) -> Iterator[AuditEntry]:
        """Query entries by task_id."""
        yield from self._query(lambda e: e.task_id == task_id, tuple_type=tuple_type)

    def _build_entry_index(self) -> dict[str, AuditEntry]:
        """Build the in-memory entry_id -> AuditEntry index.

        Scans all log files (current + rotated .gz) once and builds a
        dictionary mapping entry_id to the AuditEntry. Called lazily on
        the first query_by_entry_id call. Subsequent appends update the
        index incrementally (no full rebuild needed).
        """
        index: dict[str, AuditEntry] = {}
        files = sorted(self._base_dir.glob(f"{self._file_prefix}-*.jsonl*"))
        for filepath in files:
            opener = (
                partial(gzip.open, filepath, "rt", encoding="utf-8")
                if filepath.suffix == ".gz"
                else partial(open, filepath, "r", encoding="utf-8")
            )
            try:
                with opener() as f:
                    for entry in self._parse_entries(f):
                        index[entry.entry_id] = entry
            except (IOError, OSError):
                continue
        return index

    def _get_entry_index(self) -> dict[str, AuditEntry]:
        """Get the entry index, building it lazily if needed."""
        with self._index_lock:
            if self._entry_index is None:
                self._entry_index = self._build_entry_index()
            return self._entry_index

    def query_by_entry_id(self, entry_id: str) -> AuditEntry | None:
        """Query a single entry by its entry_id.

        Uses an in-memory index for O(1) lookup. The index is built lazily
        on the first call and maintained incrementally on append. This
        avoids O(n) full-file scans on every query, which is critical for
        chain tracing (explain() calls query_by_entry_id recursively).
        """
        index = self._get_entry_index()
        return index.get(entry_id)

    def query_by_contract(
        self, contract_id: str, tuple_type: TupleType | None = None
    ) -> Iterator[AuditEntry]:
        """Query entries by contract_id cross-link."""
        yield from self._query(
            lambda e: e.contract_id == contract_id, tuple_type=tuple_type
        )

    def query_amendments(self, entry_id: str) -> Iterator[AuditEntry]:
        """Query all amendments to a given entry."""
        yield from self._query(lambda e: e.amendment_of == entry_id)

    @staticmethod
    def _parse_entries(fileobj: Any) -> Iterator[AuditEntry]:
        """Parse JSONL lines into AuditEntry objects, skipping malformed lines."""
        for line in fileobj:
            line = line.strip()
            if not line:
                continue
            try:
                yield AuditEntry.from_dict(json.loads(line))
            except (json.JSONDecodeError, KeyError, TypeError):
                continue

    def _query(
        self,
        predicate: Callable[[AuditEntry], bool],
        tuple_type: TupleType | None = None,
        since: str | None = None,
    ) -> Iterator[AuditEntry]:
        """Internal query implementation."""
        since_instant = _parse_utc_instant(since) if since else None
        files = sorted(
            self._base_dir.glob(f"{self._file_prefix}-*.jsonl*"), reverse=True
        )

        for filepath in files:
            opener = (
                partial(gzip.open, filepath, "rt", encoding="utf-8")
                if filepath.suffix == ".gz"
                else partial(open, filepath, "r", encoding="utf-8")
            )
            try:
                with opener() as f:
                    for entry in self._parse_entries(f):
                        if not predicate(entry):
                            continue
                        if tuple_type and entry.tuple_type != tuple_type:
                            continue
                        if since:
                            if since_instant is not None:
                                entry_instant = _parse_utc_instant(entry.timestamp)
                                if entry_instant is not None:
                                    if entry_instant < since_instant:
                                        continue
                                elif entry.timestamp < since:
                                    continue
                            elif entry.timestamp < since:
                                continue
                        yield entry
            except (IOError, OSError):
                continue

    def _extract_file_date(self, filepath: Path) -> datetime | None:
        """Parse UTC date from ``<prefix>-YYYY-MM-DD.jsonl[.gz]`` filenames."""
        name = filepath.name
        prefix = f"{self._file_prefix}-"
        if not name.startswith(prefix):
            return None
        rest = name[len(prefix) :]
        for suffix in (".jsonl.gz", ".jsonl"):
            if rest.endswith(suffix):
                date_part = rest[: -len(suffix)]
                try:
                    return datetime.strptime(date_part, "%Y-%m-%d").replace(
                        tzinfo=timezone.utc
                    )
                except ValueError:
                    return None
        return None

    def enforce_retention(self) -> int:
        """Enforce retention policy. Returns number of files deleted."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=self._retention_days)
        deleted = 0
        for filepath in self._base_dir.glob(f"{self._file_prefix}-*.jsonl*"):
            file_date = self._extract_file_date(filepath)
            if file_date is None:
                continue
            if file_date < cutoff:
                try:
                    filepath.unlink()
                    deleted += 1
                except OSError:
                    continue
        if deleted > 0:
            with self._index_lock:
                self._entry_index = None
        return deleted

    def explain(self, entry_id: str) -> list[AuditEntry]:
        """Trace the full audit chain for an action, answering "why did this happen?"

        Follows cross-links (contract_id, capability_token_id, amendment_of,
        verification_id) to reconstruct the governance chain that authorized
        an action. Returns entries in causal order: authorization first,
        action last.

        Implements the explicability principle from Floridi et al. (2018)
        AI4People framework: intelligibility (how?) + accountability (who?).

        Args:
            entry_id: The entry_id to explain.

        Returns:
            List of AuditEntry objects forming the explanation chain,
            ordered from root authorization to the target entry.
            Empty list if entry_id is not found.
        """
        target = self.query_by_entry_id(entry_id)
        if target is None:
            return []

        chain: list[AuditEntry] = []
        visited: set[str] = set()
        self._trace_chain(target, chain, visited)

        # Reverse to get causal order (root first, target last)
        chain.reverse()
        return chain

    def _trace_chain(
        self,
        entry: AuditEntry,
        chain: list[AuditEntry],
        visited: set[str],
    ) -> None:
        """Recursively trace cross-links to build the explanation chain."""
        if entry.entry_id in visited:
            return
        visited.add(entry.entry_id)
        chain.append(entry)

        # Follow amendment_of (this entry amends another)
        if entry.amendment_of:
            parent = self.query_by_entry_id(entry.amendment_of)
            if parent:
                self._trace_chain(parent, chain, visited)

        # Follow capability_token_id (authorized by this DCT)
        if entry.capability_token_id:
            dct = self.query_by_entry_id(entry.capability_token_id)
            if dct:
                self._trace_chain(dct, chain, visited)

        # Follow contract_id (governed by this contract)
        if entry.contract_id:
            contract = self.query_by_entry_id(entry.contract_id)
            if contract:
                self._trace_chain(contract, chain, visited)

        # Follow verification_id (attests to this evidence)
        if entry.verification_id:
            evidence = self.query_by_entry_id(entry.verification_id)
            if evidence:
                self._trace_chain(evidence, chain, visited)

    @staticmethod
    def canonical_bytes(entry: AuditEntry) -> bytes:
        """Return the canonical byte form of an entry for HMAC signing.

        Canonical form = entry.to_jsonl() with signature replaced by None.
        Same sort_keys + compact separators as on-disk JSONL. Encoded UTF-8.

        Callers that opt into HMAC verification compute their signature as::

            import hmac
            from hashlib import sha256
            sig = hmac.new(key, AuditLog.canonical_bytes(entry), sha256).hexdigest()

        Signature is excluded from canonicalization so the same canonical
        bytes are reproducible at verify time after the signature lands on
        the entry.
        """
        from dataclasses import replace

        canonical_entry = replace(entry, signature=None)
        return canonical_entry.to_jsonl().encode("utf-8")

    def _compute_signature(self, entry: AuditEntry) -> str:
        """Compute expected HMAC-SHA256 hex digest for an entry.

        Requires self._hmac_key to be set; callers gate on this.
        """
        if self._hmac_key is None:
            raise RuntimeError("HMAC key not configured")
        return hmac.new(
            self._hmac_key, self.canonical_bytes(entry), sha256
        ).hexdigest()

    def verify_entry(self, entry: AuditEntry) -> bool:
        """Verify an entry's HMAC signature against the configured key.

        Returns False if no HMAC key is configured, if the entry has no
        signature, or if the signature does not match. Returns True only
        on cryptographic match.

        Useful for log replay verification:

            for entry in log.query_by_intent("intent-1"):
                assert log.verify_entry(entry), f"tampered: {entry.entry_id}"
        """
        if self._hmac_key is None or not isinstance(entry.signature, str):
            return False
        expected = self._compute_signature(entry)
        return hmac.compare_digest(
            expected.encode("utf-8", errors="surrogateescape"),
            entry.signature.encode("utf-8", errors="surrogateescape"),
        )

    def close(self) -> None:
        """Close file handles and flush buffers."""
        if self._enable_async:
            self._flush_buffer()
        with self._lock:
            if self._file_handle and not self._file_handle.closed:
                self._file_handle.close()
                self._file_handle = None

    def __enter__(self) -> AuditLog:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
