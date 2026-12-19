"""Separate offline CC0 Retraction Watch SQLite database with Reinstatement-aware status."""

from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hummbl_bib.models import RetractionStatus, utc_now_iso
from hummbl_bib.security import SafeHTTPClient, normalize_doi, sanitize_external_text

RETRACTION_WATCH_CSV_URL = (
    "https://gitlab.com/crossref/retraction-watch-data/-/raw/main/retraction_watch.csv"
)

_RW_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS retraction_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS retraction_notices (
    record_id INTEGER PRIMARY KEY,
    original_doi TEXT NOT NULL,
    nature TEXT NOT NULL,
    reason TEXT NOT NULL,
    retraction_date TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_retraction_doi ON retraction_notices(original_doi);
"""


@dataclass(slots=True)
class RetractionLookupResult:
    """Result of checking a DOI against the local Retraction Watch database."""

    status: RetractionStatus
    retracted: bool | None
    reason: str | None = None
    retraction_date: str | None = None
    notice_count: int = 0


@dataclass(slots=True)
class RetractionSyncReport:
    """Outcome of syncing retraction_watch.csv into retraction_watch.sqlite."""

    status: str  # "updated" | "not_modified" | "skipped_fresh" | "stale_fallback"
    rows_imported: int = 0
    rows_skipped: int = 0
    http_status: int | None = None
    message: str = ""


def _parse_rw_date(raw: str) -> tuple[int, int, int]:
    """Parse Retraction Watch dates (e.g., '3/15/2023 0:00' or '2023-03-15') for ordering."""
    text = (raw or "").strip().split(" ", 1)[0]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            dt = datetime.strptime(text, fmt)
            return (dt.year, dt.month, dt.day)
        except ValueError:
            continue
    return (0, 0, 0)


def _connect_rw(db_path: Path, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.execute("PRAGMA busy_timeout=5000;")
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
    conn.row_factory = sqlite3.Row
    return conn


class RetractionWatchStore:
    """Offline SQLite store for Crossref's CC0 Retraction Watch dataset."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def is_available(self) -> bool:
        return self.db_path.is_file()

    def import_csv_text(
        self,
        csv_text: str,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> tuple[int, int]:
        """Parse and atomically replace retraction_notices from Retraction Watch CSV text."""
        reader = csv.DictReader(io.StringIO(csv_text))
        fieldnames = set(reader.fieldnames or [])
        if "OriginalPaperDOI" not in fieldnames:
            raise ValueError("Invalid Retraction Watch CSV: missing 'OriginalPaperDOI' column")
        rows: list[tuple[int, str, str, str, str]] = []
        skipped = 0

        for idx, rec in enumerate(reader, start=1):
            raw_doi = (rec.get("OriginalPaperDOI") or "").strip()
            if not raw_doi or raw_doi.lower() == "unavailable":
                skipped += 1
                continue
            doi = normalize_doi(raw_doi)
            if not doi:
                skipped += 1
                continue

            raw_id = (rec.get("Record ID") or "").strip()
            try:
                record_id = int(raw_id) if raw_id else -idx
            except ValueError:
                record_id = -idx

            nature = sanitize_external_text(rec.get("RetractionNature") or "", "venue") or ""
            reason = sanitize_external_text(rec.get("Reason") or "", "retraction_reason") or ""
            rdate = (rec.get("RetractionDate") or "").strip()
            rows.append((record_id, doi, nature, reason, rdate))

        conn = _connect_rw(self.db_path, readonly=False)
        try:
            conn.executescript(_RW_SCHEMA_SQL)
            conn.execute("BEGIN IMMEDIATE;")
            try:
                conn.execute("DELETE FROM retraction_notices;")
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO retraction_notices(
                        record_id, original_doi, nature, reason, retraction_date
                    ) VALUES (?, ?, ?, ?, ?);
                    """,
                    rows,
                )
                conn.execute(
                    "INSERT OR REPLACE INTO retraction_meta(key, value) VALUES ('last_synced_at', ?);",
                    (utc_now_iso(),),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO retraction_meta(key, value) VALUES ('row_count', ?);",
                    (str(len(rows)),),
                )
                conn.execute(
                    "DELETE FROM retraction_meta WHERE key IN ('etag', 'last_modified');"
                )
                if etag:
                    conn.execute(
                        "INSERT OR REPLACE INTO retraction_meta(key, value) VALUES ('etag', ?);",
                        (etag,),
                    )
                if last_modified:
                    conn.execute(
                        "INSERT OR REPLACE INTO retraction_meta(key, value) VALUES ('last_modified', ?);",
                        (last_modified,),
                    )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise
        finally:
            conn.close()
        return (len(rows), skipped)

    def sync_from_url(
        self,
        http_client: SafeHTTPClient,
        url: str = RETRACTION_WATCH_CSV_URL,
        force: bool = False,
        min_interval_hours: int = 24,
        max_bytes: int = 100 * 1024 * 1024,
    ) -> RetractionSyncReport:
        """Sync Retraction Watch CSV at most once per day with graceful stale-cache fallback."""
        meta: dict[str, str] = {}
        if self.is_available():
            conn = _connect_rw(self.db_path, readonly=True)
            try:
                meta = {
                    r["key"]: r["value"]
                    for r in conn.execute("SELECT key, value FROM retraction_meta;")
                }
            finally:
                conn.close()

        if not force and "last_synced_at" in meta:
            try:
                last_dt = datetime.fromisoformat(meta["last_synced_at"].replace("Z", "+00:00"))
                if datetime.now(timezone.utc) - last_dt < timedelta(hours=min_interval_hours):
                    return RetractionSyncReport(
                        status="skipped_fresh",
                        rows_imported=int(meta.get("row_count", "0")),
                        message=f"Synced within last {min_interval_hours}h",
                    )
            except ValueError:
                pass

        headers = {"Accept": "text/csv, text/plain"}
        if not force:
            if "etag" in meta:
                headers["If-None-Match"] = meta["etag"]
            if "last_modified" in meta:
                headers["If-Modified-Since"] = meta["last_modified"]

        try:
            resp = http_client.get(url, headers=headers, timeout=60.0, max_bytes=max_bytes)
        except Exception as exc:
            return RetractionSyncReport(
                status="stale_fallback",
                rows_imported=int(meta.get("row_count", "0")),
                message=f"Network error during Retraction Watch sync: {exc}",
            )

        if resp.status == 304:
            if self.is_available():
                conn = _connect_rw(self.db_path, readonly=False)
                try:
                    conn.execute("BEGIN IMMEDIATE;")
                    conn.execute(
                        "INSERT OR REPLACE INTO retraction_meta(key, value) VALUES ('last_synced_at', ?);",
                        (utc_now_iso(),),
                    )
                    conn.execute("COMMIT;")
                finally:
                    conn.close()
            return RetractionSyncReport(
                status="not_modified",
                rows_imported=int(meta.get("row_count", "0")),
                http_status=304,
                message="304 Not Modified",
            )

        if resp.status != 200:
            return RetractionSyncReport(
                status="stale_fallback",
                rows_imported=int(meta.get("row_count", "0")),
                http_status=resp.status,
                message=f"HTTP {resp.status}; retaining existing local cache",
            )

        csv_text = resp.body.decode("utf-8", errors="replace")
        try:
            imported, skipped = self.import_csv_text(
                csv_text,
                etag=resp.headers.get("etag"),
                last_modified=resp.headers.get("last-modified"),
            )
        except (ValueError, csv.Error) as exc:
            return RetractionSyncReport(
                status="stale_fallback",
                rows_imported=int(meta.get("row_count", "0")),
                http_status=200,
                message=f"Invalid CSV payload ({exc}); retaining existing local cache",
            )
        return RetractionSyncReport(
            status="updated",
            rows_imported=imported,
            rows_skipped=skipped,
            http_status=200,
            message=f"Imported {imported} notices ({skipped} skipped)",
        )

    def lookup_doi(self, doi: str | None) -> RetractionLookupResult:
        """Compute deterministic Reinstatement-aware retraction status for a DOI."""
        norm = normalize_doi(doi)
        if not norm or not self.is_available():
            return RetractionLookupResult(status=RetractionStatus.UNKNOWN, retracted=None)

        conn = _connect_rw(self.db_path, readonly=True)
        try:
            rows = conn.execute(
                """
                SELECT record_id, nature, reason, retraction_date
                FROM retraction_notices
                WHERE original_doi = ?;
                """,
                (norm,),
            ).fetchall()
        finally:
            conn.close()

        if not rows:
            return RetractionLookupResult(status=RetractionStatus.NONE, retracted=False)

        ordered = sorted(rows, key=lambda r: (_parse_rw_date(r["retraction_date"]), r["record_id"]))
        status = RetractionStatus.NONE
        latest_reason: str | None = None
        latest_date: str | None = None

        for r in ordered:
            nature = (r["nature"] or "").strip().lower()
            if "reinstate" in nature:
                status = RetractionStatus.REINSTATED
                latest_reason = r["reason"] or latest_reason
                latest_date = r["retraction_date"] or latest_date
            elif "retraction" in nature:
                status = RetractionStatus.RETRACTED
                latest_reason = r["reason"] or latest_reason
                latest_date = r["retraction_date"] or latest_date
            elif "expression of concern" in nature:
                if status != RetractionStatus.RETRACTED:
                    status = RetractionStatus.EXPRESSION_OF_CONCERN
                    latest_reason = r["reason"] or latest_reason
                    latest_date = r["retraction_date"] or latest_date
            # Pure "Correction" notices intentionally do not flip status to retracted

        is_retracted = status == RetractionStatus.RETRACTED
        return RetractionLookupResult(
            status=status,
            retracted=is_retracted,
            reason=latest_reason if status != RetractionStatus.NONE else None,
            retraction_date=latest_date if status != RetractionStatus.NONE else None,
            notice_count=len(ordered),
        )
