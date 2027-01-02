# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Cost Governor -- Budget tracking with soft/hard caps.

SQLite-backed persistent storage for API usage costs with budget
governance decisions (ALLOW, WARN, DENY).

Usage:
    from hummbl_governance import CostGovernor

    gov = CostGovernor(":memory:")  # or path to SQLite file
    gov.record_usage(provider="anthropic", model="claude-4", tokens_in=1000, tokens_out=500, cost=0.015)
    status = gov.check_budget_status()
    # status.decision in ("ALLOW", "WARN", "DENY")

    # Ask before the money moves. A denied request is falsy and records nothing.
    decision = gov.try_spend(40.00, "room booking")
    if decision:
        ...  # make the payment; if it fails, gov.release_spend(decision.record_id)

Stdlib-only. Zero third-party dependencies.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from hummbl_governance._types import BudgetStatus, SpendDecision, UsageRecord

logger = logging.getLogger(__name__)


def _validate_nonneg_finite(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite non-negative number, got {value!r}")
    # Convert first, then check what was converted. A subclass of int or float can
    # compare as positive and still convert to a negative number.
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError(
            f"{name} must be a finite non-negative number, got {value!r}"
        ) from exc
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{name} must be a finite non-negative number, got {value!r}")
    return result


def _validate_nonneg_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a finite non-negative integer, got {value!r}")
    result = int(value)
    if result < 0:
        raise ValueError(f"{name} must be a finite non-negative integer, got {value!r}")
    return result


def _to_utc(ts: datetime) -> datetime:
    """Return ts in UTC. A timestamp without a timezone is taken to be UTC."""
    if ts.tzinfo is None or ts.utcoffset() is None:
        ts = ts.replace(tzinfo=timezone.utc)
    ts = ts.astimezone(timezone.utc)
    # A plain datetime, because a subclass can give one day and print another.
    return datetime(
        ts.year, ts.month, ts.day, ts.hour, ts.minute, ts.second, ts.microsecond,
        tzinfo=timezone.utc,
    )


def _utc_iso(ts: datetime) -> str:
    return _to_utc(ts).isoformat().replace("+00:00", "Z")


def _instant(text: str) -> str | None:
    """Return a stored timestamp in a form that sorts in time order.

    The stored text does not: "12:00:00.5Z" sorts before "12:00:00Z", and rows
    written by earlier versions keep the offset they were given. A timestamp
    that cannot be read returns None, so it matches no range and is never
    deleted by ``cleanup``.
    """
    try:
        ts = _to_utc(datetime.fromisoformat(text.replace("Z", "+00:00")))
    except (AttributeError, OverflowError, TypeError, ValueError):
        return None
    return ts.isoformat(timespec="microseconds")


def _connect(path: str, **options: Any) -> sqlite3.Connection:
    conn = sqlite3.connect(path, **options)
    conn.row_factory = sqlite3.Row
    conn.create_function("instant", 1, _instant, deterministic=True)
    return conn


def _day_total(conn: sqlite3.Connection, day: str) -> float:
    """Return what was spent on a UTC day, given as YYYY-MM-DD.

    The ``date`` column alone is not enough: earlier versions filed a row under
    its local date. An offset moves a row by at most one day, so the column
    narrows the search and the timestamp decides. A row whose timestamp cannot
    be read stays on its filed date, so it still counts against the cap.
    """
    # Worked out here because SQLite gives NULL for the day after 9999-12-31,
    # and a NULL limit matches no rows, which would read as nothing spent.
    target = date.fromisoformat(day)
    first = target - timedelta(days=1) if target > date.min else target
    last = target + timedelta(days=1) if target < date.max else target
    row = conn.execute(
        """SELECT COALESCE(SUM(cost), 0) as total FROM usage
        WHERE date BETWEEN :first AND :last
            AND COALESCE(substr(instant(timestamp), 1, 10), date) = :day""",
        {"day": day, "first": first.isoformat(), "last": last.isoformat()},
    ).fetchone()
    return float(row["total"])


_SPEND_PREFIX = "spend-"

# On Windows a backup or virus scan can hold the file so that SQLite can only
# open it for reading. That usually passes, so a write tries again for this long.
_READ_ONLY_RETRY_SECONDS = 5.0


def _is_read_only(exc: sqlite3.OperationalError) -> bool:
    code = getattr(exc, "sqlite_errorcode", None)
    return code is not None and code & 0xFF == sqlite3.SQLITE_READONLY


class CostGovernor:
    """SQLite-backed API cost tracker with budget governance.

    Args:
        db_path: Path to SQLite database file, or ":memory:" for in-memory.
        soft_cap: Daily soft cap in currency units (default 50.0).
        hard_cap: Daily hard cap (default 100.0). None for no hard cap.
        currency: Currency code (default "USD").
        retention_days: Days to retain usage records (default 90).
        on_budget_alert: Optional callback(BudgetStatus) called on WARN/DENY.
    """

    DEFAULT_SOFT_CAP = 50.0
    DEFAULT_HARD_CAP = 100.0
    DEFAULT_CURRENCY = "USD"

    def __init__(
        self,
        db_path: str | Path,
        soft_cap: float = DEFAULT_SOFT_CAP,
        hard_cap: float | None = DEFAULT_HARD_CAP,
        currency: str = DEFAULT_CURRENCY,
        retention_days: int = 90,
        on_budget_alert: Callable[[BudgetStatus], None] | None = None,
    ):
        raw = str(db_path)
        if ".." in raw and raw != ":memory:":
            raise ValueError(f"Unsafe database path rejected: {raw!r}")
        self.db_path = Path(db_path) if raw != ":memory:" else raw
        self.soft_cap = _validate_nonneg_finite("soft_cap", soft_cap)
        self.hard_cap = (
            _validate_nonneg_finite("hard_cap", hard_cap)
            if hard_cap is not None
            else None
        )
        retention_days = _validate_nonneg_int("retention_days", retention_days)
        self.currency = currency
        self.retention_days = retention_days
        self._on_budget_alert = on_budget_alert
        self._is_memory = (raw == ":memory:")
        self._shared_conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._init_db()

    def _init_db(self) -> None:
        """Initialize database schema."""
        if isinstance(self.db_path, Path):
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

        deadline = time.monotonic() + _READ_ONLY_RETRY_SECONDS
        while True:
            try:
                self._create_schema()
                return
            except sqlite3.OperationalError as exc:
                # Every step is "IF NOT EXISTS", so starting over is safe.
                if not _is_read_only(exc) or time.monotonic() >= deadline:
                    raise
            time.sleep(0.05)

    def _create_schema(self) -> None:
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS usage (
                    record_id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    date TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    tokens_in INTEGER NOT NULL,
                    tokens_out INTEGER NOT NULL,
                    cost REAL NOT NULL,
                    meta TEXT DEFAULT '{}',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_date ON usage(date)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_timestamp ON usage(timestamp)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_provider ON usage(provider)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_model ON usage(model)")
            conn.commit()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        """Context manager for database connections.

        For :memory: databases, reuses a single persistent connection
        since each new connection gets a fresh empty database.
        Serialized via RLock for multi-thread safety.
        """
        with self._lock:
            if self._is_memory:
                if self._shared_conn is None:
                    self._shared_conn = _connect(":memory:", check_same_thread=False)
                try:
                    yield self._shared_conn
                except BaseException:
                    # This connection is reused, so a failed write must not
                    # leave its transaction open for the next caller.
                    self._shared_conn.rollback()
                    raise
                return

            db_str = str(self.db_path) if isinstance(self.db_path, Path) else self.db_path
            conn = _connect(db_str, timeout=30.0)
            try:
                yield conn
            finally:
                conn.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """Run one write transaction: all of it is saved, or none of it.

        Takes the write lock before the caller reads, or two processes could
        both see room for the same money.
        """
        deadline = time.monotonic() + _READ_ONLY_RETRY_SECONDS
        while True:
            with self._conn() as conn:
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    # BEGIN succeeds on a read-only file. This deletes nothing,
                    # but it needs write access, so it fails here if that is missing.
                    conn.execute("DELETE FROM usage WHERE 0")
                except sqlite3.OperationalError as exc:
                    # Nothing has been written yet, so trying again is safe.
                    conn.rollback()
                    if not _is_read_only(exc) or time.monotonic() >= deadline:
                        raise
                else:
                    try:
                        yield conn
                        conn.commit()
                    except BaseException:
                        conn.rollback()
                        raise
                    return
            time.sleep(0.05)

    def record_usage(
        self,
        provider: str,
        model: str,
        tokens_in: int,
        tokens_out: int,
        cost: float,
        timestamp: datetime | None = None,
        meta: dict[str, Any] | None = None,
    ) -> UsageRecord:
        """Record an API usage event and check budget.

        The budget day is the UTC day. A timestamp with a timezone is converted
        to UTC; a timestamp without one is taken to be UTC.

        If ``on_budget_alert`` fails, the failure is logged and the record is
        still returned, so a retry does not count the same cost twice.

        Raises:
            ValueError: If cost is negative, NaN, or infinite, or if tokens
                are negative, NaN, or infinite.
            sqlite3.OperationalError: If the file could not be written. Nothing
                was recorded.
        """
        cost = _validate_nonneg_finite("cost", cost)
        tokens_in = _validate_nonneg_int("tokens_in", tokens_in)
        tokens_out = _validate_nonneg_int("tokens_out", tokens_out)
        ts = _to_utc(timestamp) if timestamp else datetime.now(timezone.utc)
        record = UsageRecord.create(
            provider=provider,
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost=cost,
            timestamp=ts,
            meta=meta,
        )
        date_str = ts.date().isoformat()

        meta_json = json.dumps(record.meta)

        with self._write() as conn:
            conn.execute(
                """INSERT INTO usage
                (record_id, timestamp, date, provider, model, tokens_in, tokens_out, cost, meta)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.record_id, record.timestamp, date_str,
                    record.provider, record.model,
                    record.tokens_in, record.tokens_out, record.cost,
                    meta_json,
                ),
            )

        try:
            self._check_and_alert()
        except Exception:
            logger.exception("Budget alert failed; usage %s is recorded", record.record_id)
        return record

    def try_spend(
        self,
        amount: float,
        purpose: str,
        meta: dict[str, Any] | None = None,
    ) -> SpendDecision:
        """Ask to spend an amount, before spending it.

        Allowed only if the amount fits under today's (UTC) hard cap. The check
        and the record are one database transaction, so threads or processes
        sharing a database file cannot both take the last of the budget. An
        allowed amount counts against the budget straight away; if the payment
        then fails, return it with ``release_spend(decision.record_id)``. A
        denied amount is not recorded.

        If ``on_budget_alert`` fails, the failure is logged and the decision is
        still returned, so the caller never loses the ``record_id`` of money
        that is already reserved. If the alert is interrupted, for example with
        Ctrl+C, the amount goes back to the budget and the interrupt continues.
        If it cannot go back, the ``record_id`` is logged.

        This does not move money, and it cannot stop code that pays without
        asking. With ``hard_cap=None`` there is no limit to enforce.

        Args:
            amount: Amount in the governor's currency. Must be above zero.
            purpose: What the money is for, such as "room booking".
            meta: Optional JSON-serializable details to keep with the record.

        Raises:
            ValueError: If amount is not a finite number above zero, or purpose
                is empty.
            sqlite3.OperationalError: If the file stayed locked for 30 seconds
                or could not be written. Nothing was approved, so do not pay.
        """
        amount = _validate_nonneg_finite("amount", amount)
        if amount == 0:
            raise ValueError("amount must be above zero")
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("purpose must be a non-empty string")
        meta_json = json.dumps(meta or {})
        record_id: str | None = None

        with self._write() as conn:
            now = datetime.now(timezone.utc)
            date_str = now.date().isoformat()
            current_spend = _day_total(conn, date_str)
            total = current_spend + amount
            # Rounding keeps float noise from refusing an exact fit, such
            # as three spends of 0.10 under a 0.30 cap.
            allowed = self.hard_cap is None or round(total, 9) <= round(
                self.hard_cap, 9
            )
            if allowed:
                record_id = f"{_SPEND_PREFIX}{uuid.uuid4().hex}"
                conn.execute(
                    """INSERT INTO usage
                    (record_id, timestamp, date, provider, model, tokens_in, tokens_out, cost, meta)
                    VALUES (?, ?, ?, 'spend', ?, 0, 0, ?, ?)""",
                    (
                        record_id,
                        now.isoformat().replace("+00:00", "Z"),
                        date_str,
                        purpose,
                        amount,
                        meta_json,
                    ),
                )

        if self.hard_cap is None:
            rationale = "No hard cap is set"
        else:
            rationale = (
                f"{self.currency} {amount:.2f} would bring today's spend to "
                f"{total:.2f}, {'within' if allowed else 'over'} the daily hard "
                f"cap of {self.hard_cap:.2f}"
            )
        if allowed:
            try:
                self._check_and_alert()
            except Exception:
                logger.exception(
                    "Budget alert failed; spend %s stays reserved", record_id
                )
            except BaseException:
                # Interrupted, for example with Ctrl+C. The caller never gets the
                # approval or its record_id, so give the money back.
                try:
                    self.release_spend(record_id)
                except Exception:
                    logger.exception(
                        "Could not give back spend %s; it stays reserved", record_id
                    )
                raise
        return SpendDecision(
            allowed=allowed,
            amount=amount,
            current_spend=current_spend,
            hard_cap=self.hard_cap,
            currency=self.currency,
            rationale=rationale,
            record_id=record_id,
        )

    def release_spend(self, record_id: str) -> bool:
        """Return an allowed spend to the budget because it never happened.

        Call this only when the payment failed. It deletes the record made by
        ``try_spend``; records made by ``record_usage`` are never touched.
        Returns True if a record was removed.
        """
        if not isinstance(record_id, str) or not record_id.startswith(_SPEND_PREFIX):
            return False
        with self._write() as conn:
            cursor = conn.execute("DELETE FROM usage WHERE record_id = ?", (record_id,))
            return cursor.rowcount > 0

    def get_daily_spend(self, target_date: date | None = None) -> float:
        """Get total spend for a specific UTC day."""
        if target_date is None:
            target_date = datetime.now(timezone.utc).date()
        elif isinstance(target_date, datetime):
            target_date = _to_utc(target_date).date()
        with self._conn() as conn:
            return _day_total(conn, target_date.isoformat())

    def get_spend_by_provider(
        self, provider: str, start: datetime, end: datetime
    ) -> dict[str, Any]:
        """Get spend breakdown for a specific provider."""
        start_iso = _utc_iso(start)
        end_iso = _utc_iso(end)
        with self._conn() as conn:
            result = conn.execute(
                """SELECT COALESCE(SUM(cost), 0) as total_cost,
                    TOTAL(tokens_in) as total_tokens_in,
                    TOTAL(tokens_out) as total_tokens_out,
                    COUNT(*) as request_count
                FROM usage WHERE provider = ? AND instant(timestamp) >= instant(?)
                    AND instant(timestamp) <= instant(?)""",
                (provider, start_iso, end_iso),
            ).fetchone()
        return {
            "provider": provider,
            "total_cost": float(result["total_cost"]),
            "total_tokens_in": int(result["total_tokens_in"]),
            "total_tokens_out": int(result["total_tokens_out"]),
            "request_count": int(result["request_count"]),
            "start": start_iso,
            "end": end_iso,
        }

    def get_spend_by_model(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Get spend breakdown by model."""
        start_iso = _utc_iso(start)
        end_iso = _utc_iso(end)
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT provider, model,
                    COALESCE(SUM(cost), 0) as total_cost,
                    TOTAL(tokens_in) as total_tokens_in,
                    TOTAL(tokens_out) as total_tokens_out,
                    COUNT(*) as request_count
                FROM usage WHERE instant(timestamp) >= instant(?)
                    AND instant(timestamp) <= instant(?)
                GROUP BY provider, model ORDER BY total_cost DESC""",
                (start_iso, end_iso),
            ).fetchall()
        return [
            {
                "provider": row["provider"],
                "model": row["model"],
                "total_cost": float(row["total_cost"]),
                "total_tokens_in": int(row["total_tokens_in"]),
                "total_tokens_out": int(row["total_tokens_out"]),
                "request_count": int(row["request_count"]),
            }
            for row in rows
        ]

    def check_budget_status(self) -> BudgetStatus:
        """Compare current spend against soft/hard caps."""
        current_spend = self.get_daily_spend()
        threshold_percent = 0.0 if self.soft_cap <= 0 else current_spend / self.soft_cap * 100
        # Rounding, as in try_spend, keeps float noise from missing a limit that
        # was reached exactly: 4.52 of 5.65 is 80%, but divides to 79.99999999999999.
        spend = round(current_spend, 9)

        if self.hard_cap is not None and spend >= round(self.hard_cap, 9):
            decision = "DENY"
            rationale = f"Daily hard cap ({self.currency} {self.hard_cap:.2f}) exceeded"
        elif spend >= round(self.soft_cap, 9):
            decision = "WARN"
            rationale = f"Daily soft cap ({self.currency} {self.soft_cap:.2f}) exceeded"
        elif round(threshold_percent, 9) >= 80:
            decision = "WARN"
            rationale = f"Approaching soft cap ({threshold_percent:.1f}% used)"
        else:
            decision = "ALLOW"
            rationale = f"Within budget ({threshold_percent:.1f}% of soft cap)"

        return BudgetStatus(
            current_spend=current_spend,
            soft_cap=self.soft_cap,
            hard_cap=self.hard_cap,
            currency=self.currency,
            threshold_percent=threshold_percent,
            decision=decision,
            rationale=rationale,
        )

    def _check_and_alert(self) -> None:
        """Check budget and invoke alert callback if needed."""
        if self._on_budget_alert is None:
            return
        status = self.check_budget_status()
        if status.decision != "ALLOW":
            self._on_budget_alert(status)

    def cleanup(self, before: datetime | None = None) -> int:
        """Remove old usage records. Returns count deleted.

        Today's and yesterday's records (UTC) always stay, whatever ``before``
        or ``retention_days`` say. Deleting today's would hand out the daily
        budget again, and so would deleting yesterday's if the clock is then
        set back across midnight.
        """
        today = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        try:
            yesterday = today - timedelta(days=1)
            if before is None:
                before = today - timedelta(days=self.retention_days)
        except OverflowError:
            # The limit is before the first date there is, so nothing is older.
            return 0
        before_iso = _utc_iso(min(_to_utc(before), yesterday))
        with self._write() as conn:
            cursor = conn.execute(
                "DELETE FROM usage WHERE instant(timestamp) < instant(?)", (before_iso,)
            )
            return cursor.rowcount

    def count(self, start: datetime | None = None, end: datetime | None = None) -> int:
        """Count usage records in time range."""
        query = "SELECT COUNT(*) FROM usage"
        params: list[str] = []
        if start or end:
            conditions = []
            if start:
                conditions.append("instant(timestamp) >= instant(?)")
                params.append(_utc_iso(start))
            if end:
                conditions.append("instant(timestamp) <= instant(?)")
                params.append(_utc_iso(end))
            query += " WHERE " + " AND ".join(conditions)
        with self._conn() as conn:
            result = conn.execute(query, params).fetchone()
            return result[0] if result else 0
