"""Single mutable WAL SQLite external-content FTS5 L1 index for BibTeX corpora."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hummbl_bib.bibtex import (
    parse_bib_entries_from_file,
    recover_raw_bibtex,
    split_bib_authors,
    strip_bibtex_field,
    synthesize_bibtex,
)
from hummbl_bib.models import (
    MetadataLicense,
    MetadataMatch,
    ResolutionStatus,
    ResolvedCitation,
    RetractionStatus,
)
from hummbl_bib.security import normalize_doi, sanitize_fts5_query

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS index_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shard_state (
    path TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    mtime_ns INTEGER NOT NULL,
    entry_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS mapping_state (
    path TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entries (
    rowid INTEGER PRIMARY KEY,
    bibkey TEXT UNIQUE NOT NULL COLLATE BINARY,
    entry_type TEXT NOT NULL,
    doi TEXT,
    title TEXT NOT NULL,
    authors TEXT NOT NULL,
    year INTEGER,
    venue TEXT NOT NULL,
    abstract TEXT NOT NULL,
    keywords TEXT NOT NULL,
    tier TEXT NOT NULL,
    shard_path TEXT NOT NULL,
    byte_offset INTEGER NOT NULL,
    byte_len INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_entries_doi ON entries(doi);
CREATE INDEX IF NOT EXISTS idx_entries_tier ON entries(tier);
CREATE INDEX IF NOT EXISTS idx_entries_shard ON entries(shard_path);

CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(
    title,
    authors,
    venue,
    abstract,
    keywords,
    content='entries',
    content_rowid='rowid',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS entries_ai AFTER INSERT ON entries BEGIN
    INSERT INTO entries_fts(rowid, title, authors, venue, abstract, keywords)
    VALUES (new.rowid, new.title, new.authors, new.venue, new.abstract, new.keywords);
END;

CREATE TRIGGER IF NOT EXISTS entries_ad AFTER DELETE ON entries BEGIN
    INSERT INTO entries_fts(entries_fts, rowid, title, authors, venue, abstract, keywords)
    VALUES ('delete', old.rowid, old.title, old.authors, old.venue, old.abstract, old.keywords);
END;

CREATE TRIGGER IF NOT EXISTS entries_au AFTER UPDATE ON entries BEGIN
    INSERT INTO entries_fts(entries_fts, rowid, title, authors, venue, abstract, keywords)
    VALUES ('delete', old.rowid, old.title, old.authors, old.venue, old.abstract, old.keywords);
    INSERT INTO entries_fts(rowid, title, authors, venue, abstract, keywords)
    VALUES (new.rowid, new.title, new.authors, new.venue, new.abstract, new.keywords);
END;
"""


@dataclass(slots=True)
class IndexBuildReport:
    """Summary of an incremental L1 SQLite FTS5 index build."""

    db_path: str
    shards_scanned: int
    shards_updated: int
    shards_skipped: int
    shards_removed: int
    total_entries: int
    corpus_digest: str


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _connect_wal(db_path: Path, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        uri = db_path.resolve().as_uri() + "?mode=ro"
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


def _read_manifest_digest(corpus_root: Path) -> str | None:
    manifest_path = corpus_root / "corpus-manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        digest = data.get("digest")
        return str(digest) if digest else None
    except (OSError, ValueError):
        return None


class LocalBibliographyIndex:
    """WAL-mode SQLite external-content FTS5 index over a BibTeX corpus."""

    def __init__(self, db_path: str | Path, corpus_root: str | Path | None = None) -> None:
        self.db_path = Path(db_path)
        self.corpus_root = Path(corpus_root) if corpus_root is not None else None

    def build_incremental(
        self,
        bib_dir: str | Path,
        mappings_dir: str | Path | None = None,
        corpus_root: str | Path | None = None,
    ) -> IndexBuildReport:
        """Incrementally index all `.bib` shards under `bib_dir` into WAL SQLite FTS5."""
        bib_path = Path(bib_dir).resolve()
        root = Path(corpus_root).resolve() if corpus_root is not None else bib_path.parent
        self.corpus_root = root

        bib_files = sorted(bib_path.rglob("*.bib"))
        conn = _connect_wal(self.db_path, readonly=False)
        try:
            conn.executescript(_SCHEMA_SQL)
            existing_shards = {
                row["path"]: (row["sha256"], row["mtime_ns"], row["entry_count"])
                for row in conn.execute("SELECT path, sha256, mtime_ns, entry_count FROM shard_state")
            }

            current_rel_paths: set[str] = set()
            shards_updated = 0
            shards_skipped = 0
            per_file_digests: list[tuple[str, str]] = []

            for fpath in bib_files:
                try:
                    rel = fpath.resolve().relative_to(root).as_posix()
                except ValueError:
                    rel = fpath.as_posix()
                current_rel_paths.add(rel)

                st = fpath.stat()
                prev = existing_shards.get(rel)
                file_sha = _sha256_file(fpath)
                per_file_digests.append((rel, file_sha))

                if prev is not None and prev[0] == file_sha:
                    shards_skipped += 1
                    continue

                entries = parse_bib_entries_from_file(fpath, relative_to=root)
                conn.execute("BEGIN IMMEDIATE;")
                try:
                    conn.execute("DELETE FROM entries WHERE shard_path = ?;", (rel,))
                    seen_in_shard: set[str] = set()
                    for e in entries:
                        if e.bibkey in seen_in_shard:
                            raise ValueError(f"Duplicate bibkey {e.bibkey!r} within shard {rel!r}")
                        seen_in_shard.add(e.bibkey)
                    if entries:
                        bibkeys = [e.bibkey for e in entries]
                        for start in range(0, len(bibkeys), 500):
                            batch = bibkeys[start : start + 500]
                            placeholders = ",".join("?" for _ in batch)
                            conflict = conn.execute(
                                f"SELECT bibkey, shard_path FROM entries WHERE bibkey IN ({placeholders}) LIMIT 1;",
                                batch,
                            ).fetchone()
                            if conflict is not None:
                                raise ValueError(
                                    f"Duplicate bibkey {conflict['bibkey']!r} in shard {rel!r} "
                                    f"(already indexed in {conflict['shard_path']!r})"
                                )
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO entries(
                            bibkey, entry_type, doi, title, authors, year, venue,
                            abstract, keywords, tier, shard_path, byte_offset, byte_len
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        [
                            (
                                e.bibkey,
                                e.entry_type,
                                normalize_doi(e.doi),
                                e.title,
                                e.author,
                                e.year,
                                e.venue,
                                e.abstract,
                                e.keywords,
                                e.tier,
                                e.shard_path,
                                e.byte_offset,
                                e.byte_len,
                            )
                            for e in entries
                        ],
                    )
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO shard_state(path, sha256, mtime_ns, entry_count)
                        VALUES (?, ?, ?, ?);
                        """,
                        (rel, file_sha, st.st_mtime_ns, len(entries)),
                    )
                    conn.execute("COMMIT;")
                except Exception:
                    conn.execute("ROLLBACK;")
                    raise
                shards_updated += 1

            removed_paths = set(existing_shards.keys()) - current_rel_paths
            if removed_paths:
                conn.execute("BEGIN IMMEDIATE;")
                try:
                    for rel in sorted(removed_paths):
                        conn.execute("DELETE FROM entries WHERE shard_path = ?;", (rel,))
                        conn.execute("DELETE FROM shard_state WHERE path = ?;", (rel,))
                    conn.execute("COMMIT;")
                except Exception:
                    conn.execute("ROLLBACK;")
                    raise

            # Track mappings/*.json hashes if provided
            if mappings_dir is not None and Path(mappings_dir).is_dir():
                m_root = Path(mappings_dir).resolve()
                m_files = sorted(m_root.glob("*.json"))
                conn.execute("BEGIN IMMEDIATE;")
                try:
                    conn.execute("DELETE FROM mapping_state;")
                    for mf in m_files:
                        try:
                            m_rel = mf.relative_to(root).as_posix()
                        except ValueError:
                            m_rel = mf.as_posix()
                        conn.execute(
                            "INSERT INTO mapping_state(path, sha256) VALUES (?, ?);",
                            (m_rel, _sha256_file(mf)),
                        )
                    conn.execute("COMMIT;")
                except Exception:
                    conn.execute("ROLLBACK;")
                    raise

            # Compute or read corpus digest
            manifest_digest = _read_manifest_digest(root)
            if manifest_digest is None:
                agg = hashlib.sha256()
                for rel, sha in sorted(per_file_digests):
                    agg.update(f"{rel}:{sha}\n".encode())
                corpus_digest = agg.hexdigest()
            else:
                corpus_digest = manifest_digest

            total_entries = int(conn.execute("SELECT COUNT(*) FROM entries;").fetchone()[0])
            conn.execute("BEGIN IMMEDIATE;")
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO index_meta(key, value) VALUES ('corpus_digest', ?);",
                    (corpus_digest,),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO index_meta(key, value) VALUES ('corpus_root', ?);",
                    (str(root),),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO index_meta(key, value) VALUES ('schema_version', '1');",
                )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise

            return IndexBuildReport(
                db_path=str(self.db_path),
                shards_scanned=len(bib_files),
                shards_updated=shards_updated,
                shards_skipped=shards_skipped,
                shards_removed=len(removed_paths),
                total_entries=total_entries,
                corpus_digest=corpus_digest,
            )
        finally:
            conn.close()

    def is_available(self) -> bool:
        return self.db_path.is_file()

    def get_meta(self) -> dict[str, str]:
        if not self.is_available():
            return {}
        conn = _connect_wal(self.db_path, readonly=True)
        try:
            return {
                row["key"]: row["value"]
                for row in conn.execute("SELECT key, value FROM index_meta;")
            }
        finally:
            conn.close()

    def _row_to_citation(
        self,
        row: sqlite3.Row,
        corpus_digest: str | None,
        root_dir: Path | None,
        include_bibtex: bool = True,
        include_abstract: bool = True,
    ) -> ResolvedCitation:
        authors = split_bib_authors(row["authors"])
        bibtex: str | None = None
        if include_bibtex:
            bibtex = recover_raw_bibtex(
                row["shard_path"],
                row["byte_offset"],
                row["byte_len"],
                root_dir=root_dir,
            )
            if bibtex is not None and not include_abstract:
                bibtex = strip_bibtex_field(bibtex, "abstract")
            if bibtex is None:
                bibtex = synthesize_bibtex(
                    bibkey=row["bibkey"],
                    entry_type=row["entry_type"],
                    title=row["title"],
                    authors=authors,
                    year=row["year"],
                    venue=row["venue"] or None,
                    doi=row["doi"],
                    abstract=row["abstract"] if include_abstract else None,
                )

        return ResolvedCitation(
            citation_id=row["bibkey"],
            resolution_status=ResolutionStatus.VERIFIED,
            metadata_match=MetadataMatch.UNCHECKED,
            doi=row["doi"],
            title=row["title"] or None,
            authors=authors,
            year=row["year"],
            venue=row["venue"] or None,
            abstract=(row["abstract"] or None) if include_abstract else None,
            tier=row["tier"] or None,
            origin="hummbl-bibliography",
            in_corpus=True,
            ephemeral=False,
            corpus_digest=corpus_digest,
            retrieved_at=None,
            retraction_status=RetractionStatus.UNKNOWN,
            retracted=None,
            retraction_reason=None,
            metadata_license=MetadataLicense.CC0,
            abstract_redistributable=False,
            reliability_grade="ungraded",
            l0_available=False,
            l0_notes=[],
            untrusted_external_text=False,
            error=None,
            bibtex=bibtex,
        )

    def lookup_by_doi(
        self,
        doi: str,
        include_bibtex: bool = True,
        include_abstract: bool = True,
    ) -> list[ResolvedCitation]:
        if not self.is_available():
            return []
        norm = normalize_doi(doi)
        if not norm:
            return []
        conn = _connect_wal(self.db_path, readonly=True)
        try:
            meta = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM index_meta;")
            }
            root = self.corpus_root or (Path(meta["corpus_root"]) if "corpus_root" in meta else None)
            rows = conn.execute(
                "SELECT * FROM entries WHERE doi = ? ORDER BY bibkey ASC;",
                (norm,),
            ).fetchall()
            return [
                self._row_to_citation(
                    row,
                    meta.get("corpus_digest"),
                    root,
                    include_bibtex=include_bibtex,
                    include_abstract=include_abstract,
                )
                for row in rows
            ]
        finally:
            conn.close()

    def lookup_by_bibkey(
        self,
        bibkey: str,
        include_bibtex: bool = True,
        include_abstract: bool = True,
    ) -> ResolvedCitation | None:
        if not self.is_available():
            return None
        conn = _connect_wal(self.db_path, readonly=True)
        try:
            meta = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM index_meta;")
            }
            root = self.corpus_root or (Path(meta["corpus_root"]) if "corpus_root" in meta else None)
            row = conn.execute(
                "SELECT * FROM entries WHERE bibkey = ?;",
                (bibkey,),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_citation(
                row,
                meta.get("corpus_digest"),
                root,
                include_bibtex=include_bibtex,
                include_abstract=include_abstract,
            )
        finally:
            conn.close()

    def search(
        self,
        query: str,
        tier: str | None = None,
        limit: int = 10,
        include_bibtex: bool = False,
        include_abstract: bool = True,
    ) -> list[ResolvedCitation]:
        if not self.is_available():
            return []
        fts_expr = sanitize_fts5_query(query)
        if not fts_expr:
            return []
        conn = _connect_wal(self.db_path, readonly=True)
        try:
            meta = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM index_meta;")
            }
            root = self.corpus_root or (Path(meta["corpus_root"]) if "corpus_root" in meta else None)
            if tier:
                sql = """
                    SELECT e.*
                    FROM entries_fts f
                    JOIN entries e ON e.rowid = f.rowid
                    WHERE entries_fts MATCH ? AND e.tier = ?
                    ORDER BY bm25(entries_fts)
                    LIMIT ?;
                """
                rows = conn.execute(sql, (fts_expr, tier, max(1, limit))).fetchall()
            else:
                sql = """
                    SELECT e.*
                    FROM entries_fts f
                    JOIN entries e ON e.rowid = f.rowid
                    WHERE entries_fts MATCH ?
                    ORDER BY bm25(entries_fts)
                    LIMIT ?;
                """
                rows = conn.execute(sql, (fts_expr, max(1, limit))).fetchall()
            return [
                self._row_to_citation(
                    row,
                    meta.get("corpus_digest"),
                    root,
                    include_bibtex=include_bibtex,
                    include_abstract=include_abstract,
                )
                for row in rows
            ]
        finally:
            conn.close()

    def stats(self) -> dict[str, Any]:
        if not self.is_available():
            return {"available": False, "db_path": str(self.db_path)}
        conn = _connect_wal(self.db_path, readonly=True)
        try:
            meta = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM index_meta;")
            }
            total = int(conn.execute("SELECT COUNT(*) FROM entries;").fetchone()[0])
            with_doi = int(
                conn.execute("SELECT COUNT(*) FROM entries WHERE doi IS NOT NULL;").fetchone()[0]
            )
            shards = int(conn.execute("SELECT COUNT(*) FROM shard_state;").fetchone()[0])
            return {
                "available": True,
                "db_path": str(self.db_path),
                "total_entries": total,
                "entries_with_doi": with_doi,
                "shards": shards,
                "corpus_digest": meta.get("corpus_digest"),
                "corpus_root": meta.get("corpus_root"),
            }
        finally:
            conn.close()
