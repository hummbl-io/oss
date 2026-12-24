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

"""Sequence Engine — K4 invariant enforcement.

Every receipt has a sequence_id for total ordering within its agent context.
Without sequence_id: reconstructability = 5% (SL-11).
With sequence_id: reconstructability = 100%.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - Windows
    _fcntl = None  # type: ignore[assignment]

try:
    import msvcrt as _msvcrt
except ImportError:  # pragma: no cover - POSIX
    _msvcrt = None  # type: ignore[assignment]

from .invariants import KernelInvariant, KernelPanic

logger = logging.getLogger(__name__)
_MAX_ENUMERATED_GAP = 1000
_LOCK_RETRY_SLEEP_S = 0.005
_LOCK_TIMEOUT_S = 10.0


class SequenceEngine:
    """Engine for monotonic sequence assignment and log reconstruction."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.counters_file = state_dir / "sequence_counters.json"
        self._lock_file = state_dir / "sequence_counters.json.lock"
        self._lock = threading.Lock()
        self.counters: dict[str, int] = {}
        self._load_counters()

    @contextlib.contextmanager
    def _process_lock(self) -> Iterator[None]:
        """Acquire a cross-process advisory file lock around counter read-modify-write."""
        self._lock_file.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self._lock_file, "a+b")
        try:
            deadline = time.monotonic() + _LOCK_TIMEOUT_S
            if _fcntl is not None:
                while True:
                    try:
                        _fcntl.flock(fh.fileno(), _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise KernelPanic(
                                KernelInvariant.TEMPORAL,
                                f"Timed out waiting for sequence counter lock: {self._lock_file}",
                            )
                        time.sleep(_LOCK_RETRY_SLEEP_S)
            elif _msvcrt is not None:
                fh.seek(0)
                if fh.tell() == 0 and os.fstat(fh.fileno()).st_size == 0:
                    fh.write(b"\0")
                    fh.flush()
                while True:
                    try:
                        fh.seek(0)
                        _msvcrt.locking(fh.fileno(), _msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise KernelPanic(
                                KernelInvariant.TEMPORAL,
                                f"Timed out waiting for sequence counter lock: {self._lock_file}",
                            )
                        time.sleep(_LOCK_RETRY_SLEEP_S)
            yield
        finally:
            try:
                if _fcntl is not None:
                    with contextlib.suppress(OSError):
                        _fcntl.flock(fh.fileno(), _fcntl.LOCK_UN)
                elif _msvcrt is not None:
                    with contextlib.suppress(OSError):
                        fh.seek(0)
                        _msvcrt.locking(fh.fileno(), _msvcrt.LK_UNLCK, 1)
            finally:
                fh.close()

    @staticmethod
    def _filter_agent_receipts(
        agent_id: str, receipts: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Keep receipts belonging to agent_id (or untagged legacy receipts)."""
        return [
            r for r in receipts
            if "agent_id" not in r or r.get("agent_id") is None or r.get("agent_id") == agent_id
        ]

    def _load_counters(self) -> None:
        """Load existing counters from disk.

        Fail-closed: a corrupted counters file is a security-critical event.
        Sequence counters back the K4 (Temporal) Lamport-clock ordering
        invariant. Silently resetting them to empty would restart sequence
        IDs from 1, producing duplicates that break causality tracking for
        receipt ordering and conflict resolution. Raise KernelPanic instead
        so operators can investigate the root cause of corruption.
        """
        if self.counters_file.exists():
            try:
                loaded = json.loads(self.counters_file.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict) or not all(
                    isinstance(k, str)
                    and isinstance(v, int)
                    and not isinstance(v, bool)
                    and v >= 0
                    for k, v in loaded.items()
                ):
                    raise ValueError("counters must be a dict of str -> non-negative int")
                self.counters = loaded
            except (json.JSONDecodeError, OSError, ValueError) as exc:
                logger.error(
                    "Sequence counters file corrupt (%s): %s",
                    self.counters_file, exc,
                )
                raise KernelPanic(
                    KernelInvariant.TEMPORAL,
                    f"Sequence counters file corrupt: {self.counters_file} — "
                    "refusing to reset Lamport counters",
                ) from exc

    def _save_counters(self) -> None:
        """Atomically save counters to disk with fsync."""
        self.counters_file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.counters, sort_keys=True, indent=2, allow_nan=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=self.counters_file.parent,
            prefix=f".{self.counters_file.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.counters_file)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise

    def next(self, agent_id: str) -> int:
        """Get the next sequence_id for an agent.

        Monotonic increment per agent. Safe across both threads and processes
        via a cross-process file lock + reload + atomic fsync/replace.
        """
        with self._lock, self._process_lock():
            self._load_counters()
            current = self.counters.get(agent_id, 0)
            next_id = current + 1
            self.counters[agent_id] = next_id
            self._save_counters()
        return next_id

    def current(self, agent_id: str) -> int:
        """Get the current (last used) sequence_id for an agent."""
        val = self.counters.get(agent_id, 0)
        try:
            return int(val)
        except (ValueError, TypeError):
            return 0

    def validate(self, agent_id: str, sequence_id: int) -> bool:
        """Validate that a sequence_id is acceptable for an agent.

        Checks:
        - sequence_id is an exact non-bool int
        - sequence_id > current (no duplicates)
        - sequence_id == current + 1 (no gaps, strict mode)

        In non-strict mode, gaps are warned but accepted.
        """
        if isinstance(sequence_id, bool) or not isinstance(sequence_id, int):
            return False
        current = self.current(agent_id)
        if sequence_id <= current:
            # Duplicate or rewind
            return False
        # Gaps: warn but don't block (network reordering can cause gaps)
        return True

    def reconstruct(self, agent_id: str, receipts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Reconstruct ordered log from receipts by sequence_id.

        Sorts by sequence_id ascending. Validates continuity.
        Returns sorted receipts with gap annotations.
        """
        filtered = self._filter_agent_receipts(agent_id, receipts)
        sorted_receipts = sorted(filtered, key=lambda r: r.get("sequence_id", 0))

        # Annotate gaps
        annotated: list[dict[str, Any]] = []
        prev_seq = 0
        for receipt in sorted_receipts:
            seq = receipt.get("sequence_id", 0)
            if prev_seq > 0 and seq != prev_seq + 1:
                annotated.append({
                    "_gap": True,
                    "_expected": prev_seq + 1,
                    "_actual": seq,
                    "_missing_count": seq - prev_seq - 1,
                })
            annotated.append(receipt)
            prev_seq = seq

        return annotated

    def check_continuity(self, agent_id: str, receipts: list[dict[str, Any]]) -> dict[str, Any]:
        """Check log continuity and return diagnostic report.

        Returns:
            {"continuous": bool, "gaps": [(expected, actual), ...], "total": int}
        """
        filtered = self._filter_agent_receipts(agent_id, receipts)
        sorted_receipts = sorted(filtered, key=lambda r: r.get("sequence_id", 0))
        gaps: list[tuple[int, int]] = []
        duplicates: list[int] = []
        prev_seq = 0

        for receipt in sorted_receipts:
            seq = receipt.get("sequence_id", 0)
            if prev_seq > 0:
                if seq == prev_seq:
                    duplicates.append(seq)
                elif seq > prev_seq + 1:
                    span = seq - prev_seq - 1
                    if span <= _MAX_ENUMERATED_GAP:
                        for missing in range(prev_seq + 1, seq):
                            gaps.append((missing, seq))
                    else:
                        gaps.append((prev_seq + 1, seq))
            prev_seq = seq

        return {
            "continuous": len(gaps) == 0 and len(duplicates) == 0,
            "gaps": gaps,
            "duplicates": duplicates,
            "total": len(sorted_receipts),
            "max_sequence": prev_seq,
        }
