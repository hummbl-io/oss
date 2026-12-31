# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Krineia-aligned append-only audit ledger.

Persists OperatorTuple entries as JSONL. Implements exactly three operators:

  append(t)            — write one entry
  project(n)           — read the last n entries (all if n is None)
  cut(max_drift)       — return entries where drift > max_drift

Krineia invariants enforced:
  - Append-only: the file is only opened in 'a' mode; no delete or modify.
  - No self-reference: the Engine never reads its own ledger.
  - Minimal operators: exactly three public methods (append / project / cut).
  - External analysis: project() and cut() are the read surface for external
    tools; they are not called by the Engine or Operator code paths.

Zero third-party dependencies. Stdlib only.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

from base120.models import OperatorTuple

_DEFAULT_PATH = Path.home() / ".base120" / "ledger.jsonl"


class Ledger:
    """Append-only audit log for Base120 operator applications.

    Each entry is a JSONL line with the 4 Krineia fields:
      {"id": "P6", "time": "...", "state": "...", "drift": 0.15}

    Usage::

        ledger = Ledger()                    # defaults to ~/.base120/ledger.jsonl
        ledger.append(result.to_tuple())     # write one entry

        entries = ledger.project()           # read all entries
        high    = ledger.cut(max_drift=0.5)  # entries with drift > 0.5
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path is not None else _DEFAULT_PATH

    @property
    def path(self) -> Path:
        """Resolved path to the backing JSONL file."""
        return self._path

    def append(self, t: OperatorTuple) -> None:
        """Write one OperatorTuple as a JSONL line.

        Creates the file (and any parent directories) if they do not exist.
        The file is opened in append mode — existing entries are never
        modified or deleted.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(
            {"id": t.id, "time": t.time, "state": t.state, "drift": t.drift},
            allow_nan=False,
        )
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def project(self, n: int | None = None) -> list[OperatorTuple]:
        """Read entries from the ledger.

        Args:
            n: If given, return the last n entries. If None, return all.
               n=0 returns an empty list. Negative n returns an empty list.

        Returns:
            Entries in insertion order (oldest first).

        Raises:
            ValueError: If n is invalid (negative, bool, or non-int) or if a
                ledger line is valid JSON but missing required Krineia fields
                (id, time, state, drift).
        """
        if n is not None and (isinstance(n, bool) or not isinstance(n, int) or n < 0):
            raise ValueError(f"n must be a non-negative integer, got {n!r}")
        if not self._path.exists():
            return []
        entries: list[OperatorTuple] = []
        with self._path.open(encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Corrupted ledger line {lineno} in {self._path}: {exc}"
                    ) from exc
                if not isinstance(obj, dict):
                    raise ValueError(
                        f"Ledger line {lineno} in {self._path} must be a JSON object, "
                        f"got {type(obj).__name__}"
                    )
                missing = {"id", "time", "state", "drift"} - obj.keys()
                if missing:
                    raise ValueError(
                        f"Ledger line {lineno} missing fields {missing} in {self._path}"
                    )
                entries.append(
                    OperatorTuple(
                        id=obj["id"],
                        time=obj["time"],
                        state=obj["state"],
                        drift=obj["drift"],
                    )
                )
        if n is None:
            return entries
        return entries[-n:] if n > 0 else []

    def cut(self, max_drift: float) -> list[OperatorTuple]:
        """Return entries where drift strictly exceeds max_drift.

        This is Krineia's cut() operator: surfaces decisions with deviation
        above the threshold so external analysis can inspect them.

        Args:
            max_drift: Threshold. Entries with drift > max_drift are returned.
                       Entries with drift == max_drift are NOT included.

        Returns:
            Matching entries in insertion order.
        """
        if isinstance(max_drift, bool) or not isinstance(max_drift, (int, float)):
            raise ValueError(f"max_drift must be a finite number, got {max_drift!r}")
        try:
            threshold = float(max_drift)
        except OverflowError as exc:
            raise ValueError(f"max_drift overflows float range: {max_drift!r}") from exc
        if not math.isfinite(threshold):
            raise ValueError(f"max_drift must be a finite number, got {max_drift!r}")
        return [e for e in self.project() if e.drift > threshold]
