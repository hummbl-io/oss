"""Cross-process WAL SQLite runtime state: circuit breakers, quotas, single-flight cache, and miss ledger."""

from __future__ import annotations

import hashlib
import json
import os
import random
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from hummbl_bib.models import RetrievalMissReceipt, utc_now_iso
from hummbl_bib.security import sanitize_external_text

_STATE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS provider_circuits (
    provider TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    failure_count INTEGER NOT NULL,
    opened_until REAL NOT NULL,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS provider_quotas (
    provider TEXT NOT NULL,
    utc_day TEXT NOT NULL,
    requests_used INTEGER NOT NULL,
    credits_used REAL NOT NULL,
    PRIMARY KEY (provider, utc_day)
);

CREATE TABLE IF NOT EXISTS http_cache (
    cache_key TEXT PRIMARY KEY,
    status INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    expires_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS inflight_leases (
    cache_key TEXT PRIMARY KEY,
    owner_pid INTEGER NOT NULL,
    started_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS retrieval_misses (
    normalized_key TEXT PRIMARY KEY,
    doi TEXT,
    title TEXT,
    venue TEXT,
    year INTEGER,
    origin TEXT NOT NULL,
    hit_count INTEGER NOT NULL,
    sessions_json TEXT NOT NULL,
    distinct_sessions INTEGER NOT NULL,
    research_brief_gap INTEGER NOT NULL,
    operator_tag TEXT,
    last_corpus_digest TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_misses_last_seen ON retrieval_misses(last_seen_at);
"""


def _utc_day_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _hash_session(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]


class RuntimeStateStore:
    """Shared cross-process WAL SQLite store for swarm-safe L2 execution and miss staging."""

    def __init__(self, db_path: str | Path, max_miss_rows: int = 50_000) -> None:
        self.db_path = Path(db_path)
        self.max_miss_rows = max_miss_rows
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(_STATE_SCHEMA_SQL)
        finally:
            conn.close()

    # ── Shared Cross-Process Circuit Breakers ────────────────────────────────

    def is_circuit_open(self, provider: str, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT state, opened_until FROM provider_circuits WHERE provider = ?;",
                (provider,),
            ).fetchone()
            if row is None:
                return False
            return row["state"] == "OPEN" and ts < float(row["opened_until"])
        finally:
            conn.close()

    def record_provider_success(self, provider: str) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                INSERT INTO provider_circuits(provider, state, failure_count, opened_until, last_error)
                VALUES (?, 'CLOSED', 0, 0.0, NULL)
                ON CONFLICT(provider) DO UPDATE SET
                    state = 'CLOSED',
                    failure_count = 0,
                    opened_until = 0.0,
                    last_error = NULL;
                """,
                (provider,),
            )
            conn.execute("COMMIT;")
        finally:
            conn.close()

    def record_provider_failure(
        self,
        provider: str,
        error: str,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        now: float | None = None,
    ) -> str:
        ts = time.time() if now is None else now
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                "SELECT failure_count FROM provider_circuits WHERE provider = ?;",
                (provider,),
            ).fetchone()
            failures = (int(row["failure_count"]) if row is not None else 0) + 1
            state = "OPEN" if failures >= failure_threshold else "CLOSED"
            opened_until = ts + cooldown_seconds if state == "OPEN" else 0.0
            conn.execute(
                """
                INSERT INTO provider_circuits(provider, state, failure_count, opened_until, last_error)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(provider) DO UPDATE SET
                    state = excluded.state,
                    failure_count = excluded.failure_count,
                    opened_until = excluded.opened_until,
                    last_error = excluded.last_error;
                """,
                (provider, state, failures, opened_until, error[:300]),
            )
            conn.execute("COMMIT;")
            return state
        finally:
            conn.close()

    # ── Shared Daily Free-Tier Quota Governor ────────────────────────────────

    def check_and_consume_quota(
        self,
        provider: str,
        daily_request_limit: int | None = None,
        daily_credit_limit: float | None = None,
        credits: float = 0.0,
        utc_day: str | None = None,
    ) -> bool:
        """Atomically check and consume daily free-tier quota. Returns False if exceeded."""
        day = utc_day or _utc_day_str()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                """
                SELECT requests_used, credits_used
                FROM provider_quotas
                WHERE provider = ? AND utc_day = ?;
                """,
                (provider, day),
            ).fetchone()
            req_used = int(row["requests_used"]) if row is not None else 0
            cred_used = float(row["credits_used"]) if row is not None else 0.0

            if daily_request_limit is not None and (req_used + 1) > daily_request_limit:
                conn.execute("ROLLBACK;")
                return False
            if daily_credit_limit is not None and (cred_used + credits) > daily_credit_limit:
                conn.execute("ROLLBACK;")
                return False

            conn.execute(
                """
                INSERT INTO provider_quotas(provider, utc_day, requests_used, credits_used)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(provider, utc_day) DO UPDATE SET
                    requests_used = excluded.requests_used,
                    credits_used = excluded.credits_used;
                """,
                (provider, day, req_used + 1, cred_used + credits),
            )
            conn.execute("COMMIT;")
            return True
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    # ── Crash-Safe Single-Flight WAL TTL Cache ───────────────────────────────

    def _get_cached(self, cache_key: str, now: float) -> tuple[int, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT status, payload_json, expires_at FROM http_cache WHERE cache_key = ?;",
                (cache_key,),
            ).fetchone()
            if row is None or float(row["expires_at"]) <= now:
                return None
            return (int(row["status"]), json.loads(row["payload_json"]))
        finally:
            conn.close()

    def _try_acquire_lease(self, cache_key: str, lease_ttl: float, now: float) -> bool:
        pid = os.getpid()
        expires_at = now + lease_ttl
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO inflight_leases(cache_key, owner_pid, started_at, expires_at)
                VALUES (?, ?, ?, ?);
                """,
                (cache_key, pid, now, expires_at),
            )
            if cur.rowcount == 1:
                conn.execute("COMMIT;")
                return True
            # Attempt atomic stale-lease takeover if prior owner crashed / timed out
            cur2 = conn.execute(
                """
                UPDATE inflight_leases
                SET owner_pid = ?, started_at = ?, expires_at = ?
                WHERE cache_key = ? AND expires_at < ?;
                """,
                (pid, now, expires_at, cache_key, now),
            )
            conn.execute("COMMIT;")
            return cur2.rowcount == 1
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def _release_lease(self, cache_key: str) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                "DELETE FROM inflight_leases WHERE cache_key = ? AND owner_pid = ?;",
                (cache_key, os.getpid()),
            )
            conn.execute("COMMIT;")
        finally:
            conn.close()

    def _put_cache(self, cache_key: str, status: int, payload: Any, ttl: float, now: float) -> None:
        # Never cache transient 429/5xx errors or negative-poison responses
        if status not in (200, 404):
            return
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                DELETE FROM http_cache
                WHERE cache_key IN (
                    SELECT cache_key FROM http_cache WHERE expires_at <= ? LIMIT 100
                );
                """,
                (now,),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO http_cache(cache_key, status, payload_json, expires_at, updated_at)
                VALUES (?, ?, ?, ?, ?);
                """,
                (cache_key, status, json.dumps(payload, separators=(",", ":")), now + ttl, now),
            )
            conn.execute("COMMIT;")
        finally:
            conn.close()

    def single_flight_fetch(
        self,
        cache_key: str,
        fetch_fn: Callable[[], tuple[int, Any]],
        ok_ttl: float = 14 * 86400.0,
        not_found_ttl: float = 3600.0,
        lease_ttl: float = 30.0,
        max_wait: float = 5.0,
    ) -> tuple[int, Any, bool]:
        """Return (status, payload, from_cache) coalescing concurrent swarm requests."""
        now = time.time()
        cached = self._get_cached(cache_key, now)
        if cached is not None:
            return (cached[0], cached[1], True)

        deadline = now + max_wait
        backoff = 0.05

        while True:
            cur_time = time.time()
            if self._try_acquire_lease(cache_key, lease_ttl, cur_time):
                try:
                    # Double-check cache right after acquiring lease
                    cached_after = self._get_cached(cache_key, time.time())
                    if cached_after is not None:
                        return (cached_after[0], cached_after[1], True)
                    status, payload = fetch_fn()
                    if status == 200:
                        self._put_cache(cache_key, status, payload, ok_ttl, time.time())
                    elif status == 404:
                        self._put_cache(cache_key, status, payload, not_found_ttl, time.time())
                    return (status, payload, False)
                finally:
                    self._release_lease(cache_key)

            if cur_time >= deadline:
                return (503, {"error": "single_flight_wait_timeout"}, False)

            sleep_for = min(backoff * (0.75 + 0.5 * random.random()), max(0.01, deadline - cur_time))
            time.sleep(sleep_for)
            backoff = min(backoff * 2.0, 0.4)

            cached_peer = self._get_cached(cache_key, time.time())
            if cached_peer is not None:
                return (cached_peer[0], cached_peer[1], True)

    # ── Bounded Abstract-Free Retrieval Miss Staging Ledger ──────────────────

    def record_miss(
        self,
        normalized_key: str,
        doi: str | None,
        title: str | None,
        venue: str | None,
        year: int | None,
        origin: str,
        session_id: str = "default",
        research_brief_gap: bool = False,
        operator_tag: str | None = None,
        corpus_digest: str | None = None,
    ) -> None:
        """Record an abstract-free contract-valid L1 miss (copyright-safe & bounded)."""
        now_iso = utc_now_iso()
        sess_hash = _hash_session(session_id)
        safe_title = sanitize_external_text(title, "title")
        safe_venue = sanitize_external_text(venue, "venue")

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                """
                SELECT hit_count, sessions_json, research_brief_gap, operator_tag, first_seen_at
                FROM retrieval_misses
                WHERE normalized_key = ?;
                """,
                (normalized_key,),
            ).fetchone()

            if row is None:
                sessions = [sess_hash]
                hit_count = 1
                gap_flag = 1 if research_brief_gap else 0
                first_seen = now_iso
                op_tag = operator_tag
            else:
                sessions = json.loads(row["sessions_json"])
                if sess_hash not in sessions and len(sessions) < 1000:
                    sessions.append(sess_hash)
                hit_count = int(row["hit_count"]) + 1
                gap_flag = 1 if (row["research_brief_gap"] or research_brief_gap) else 0
                first_seen = row["first_seen_at"]
                op_tag = operator_tag or row["operator_tag"]

            conn.execute(
                """
                INSERT OR REPLACE INTO retrieval_misses(
                    normalized_key, doi, title, venue, year, origin, hit_count,
                    sessions_json, distinct_sessions, research_brief_gap, operator_tag,
                    last_corpus_digest, first_seen_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    normalized_key,
                    doi,
                    safe_title,
                    safe_venue,
                    year,
                    origin,
                    hit_count,
                    json.dumps(sessions, separators=(",", ":")),
                    len(sessions),
                    gap_flag,
                    op_tag,
                    corpus_digest,
                    first_seen,
                    now_iso,
                ),
            )

            # Enforce bounded size via LRU eviction of oldest non-gap rows
            total = int(conn.execute("SELECT COUNT(*) FROM retrieval_misses;").fetchone()[0])
            if total > self.max_miss_rows:
                overflow = total - self.max_miss_rows
                cur = conn.execute(
                    """
                    DELETE FROM retrieval_misses
                    WHERE normalized_key IN (
                        SELECT normalized_key FROM retrieval_misses
                        WHERE research_brief_gap = 0
                        ORDER BY last_seen_at ASC
                        LIMIT ?
                    );
                    """,
                    (overflow,),
                )
                still_over = overflow - cur.rowcount
                if still_over > 0:
                    conn.execute(
                        """
                        DELETE FROM retrieval_misses
                        WHERE normalized_key IN (
                            SELECT normalized_key FROM retrieval_misses
                            ORDER BY last_seen_at ASC
                            LIMIT ?
                        );
                        """,
                        (still_over,),
                    )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def export_misses(
        self,
        min_sessions: int = 2,
        include_brief_gaps: bool = True,
        limit: int = 500,
    ) -> list[RetrievalMissReceipt]:
        """Export promotion-eligible misses meeting threshold or research_brief_gap flag."""
        conn = self._connect()
        try:
            if include_brief_gaps:
                sql = """
                    SELECT * FROM retrieval_misses
                    WHERE distinct_sessions >= ? OR research_brief_gap = 1
                    ORDER BY research_brief_gap DESC, distinct_sessions DESC, hit_count DESC, last_seen_at DESC
                    LIMIT ?;
                """
            else:
                sql = """
                    SELECT * FROM retrieval_misses
                    WHERE distinct_sessions >= ?
                    ORDER BY distinct_sessions DESC, hit_count DESC, last_seen_at DESC
                    LIMIT ?;
                """
            rows = conn.execute(sql, (max(1, min_sessions), max(1, limit))).fetchall()
            return [
                RetrievalMissReceipt(
                    normalized_key=r["normalized_key"],
                    doi=r["doi"],
                    title=r["title"],
                    venue=r["venue"],
                    year=r["year"],
                    origin=r["origin"],
                    hit_count=int(r["hit_count"]),
                    distinct_sessions=int(r["distinct_sessions"]),
                    research_brief_gap=bool(r["research_brief_gap"]),
                    operator_tag=r["operator_tag"],
                    last_corpus_digest=r["last_corpus_digest"],
                    first_seen_at=r["first_seen_at"],
                    last_seen_at=r["last_seen_at"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    def summary(self) -> dict[str, Any]:
        conn = self._connect()
        try:
            circuits = [dict(r) for r in conn.execute("SELECT * FROM provider_circuits;").fetchall()]
            quotas = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM provider_quotas WHERE utc_day = ?;", (_utc_day_str(),)
                ).fetchall()
            ]
            cache_rows = int(conn.execute("SELECT COUNT(*) FROM http_cache;").fetchone()[0])
            miss_rows = int(conn.execute("SELECT COUNT(*) FROM retrieval_misses;").fetchone()[0])
            return {
                "db_path": str(self.db_path),
                "circuits": circuits,
                "today_quotas": quotas,
                "cache_entries": cache_rows,
                "staged_misses": miss_rows,
            }
        finally:
            conn.close()
