"""Tests for WAL SQLite external-content FTS5 L1 index."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from hummbl_bib.index import LocalBibliographyIndex


def test_incremental_index_fts5_collate_binary_and_duplicate_dois(tmp_path: Path) -> None:
    bib_dir = tmp_path / "bibliography"
    bib_dir.mkdir()
    mappings_dir = tmp_path / "mappings"
    mappings_dir.mkdir()
    (mappings_dir / "T1_crosswalk_v1.json").write_text('{"P1": ["Pearl2009"]}', encoding="utf-8")
    (tmp_path / "corpus-manifest.json").write_text(
        json.dumps({"digest": "deadbeef12345678"}), encoding="utf-8"
    )

    shard1 = bib_dir / "T1_canonical.bib"
    shard1.write_text(
        "@book{EBanks2026Geospatial,\n"
        "  author = {Banks, Elena},\n"
        "  title = {Geospatial Governance Models},\n"
        "  publisher = {MIT Press},\n"
        "  year = {2026},\n"
        "  doi = {10.1000/shared-doi},\n"
        "  abstract = {Canonical geospatial governance framework.},\n"
        "  keywords = {HUMMBL:SY}\n"
        "}\n"
        "@book{Ebanks2026Geospatial,\n"
        "  author = {Banks, E.},\n"
        "  title = {Casefold Collision Verification},\n"
        "  publisher = {Oxford Press},\n"
        "  year = {2026},\n"
        "  doi = {10.1000/shared-doi},\n"
        "  abstract = {Distinct case-sensitive bibkey entry.},\n"
        "  keywords = {HUMMBL:DE}\n"
        "}\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "dist" / "bibliography.sqlite"
    idx = LocalBibliographyIndex(db_path, corpus_root=tmp_path)

    r1 = idx.build_incremental(bib_dir, mappings_dir=mappings_dir, corpus_root=tmp_path)
    assert r1.shards_scanned == 1
    assert r1.shards_updated == 1
    assert r1.shards_skipped == 0
    assert r1.total_entries == 2
    assert r1.corpus_digest == "deadbeef12345678"

    # Second run skips unchanged shard
    r2 = idx.build_incremental(bib_dir, mappings_dir=mappings_dir, corpus_root=tmp_path)
    assert r2.shards_updated == 0
    assert r2.shards_skipped == 1

    # WAL mode enabled
    conn = sqlite3.connect(str(db_path))
    assert conn.execute("PRAGMA journal_mode;").fetchone()[0].lower() == "wal"
    conn.close()

    # Case-sensitive bibkey lookup (COLLATE BINARY)
    upper = idx.lookup_by_bibkey("EBanks2026Geospatial")
    lower = idx.lookup_by_bibkey("Ebanks2026Geospatial")
    assert upper is not None and lower is not None
    assert upper.title == "Geospatial Governance Models"
    assert lower.title == "Casefold Collision Verification"
    assert upper.bibtex is not None and "@book{EBanks2026Geospatial," in upper.bibtex

    # Non-unique DOI lookup returns both entries
    doi_hits = idx.lookup_by_doi("https://doi.org/10.1000/SHARED-DOI")
    assert len(doi_hits) == 2

    # FTS5 search with tier filter and punctuation safety
    hits = idx.search('"geospatial governance" AND NOT (models', tier="T1", limit=5)
    assert len(hits) == 1
    assert hits[0].citation_id == "EBanks2026Geospatial"
    assert hits[0].in_corpus is True
    assert hits[0].ephemeral is False
    # Malformed FTS5 punctuation never raises OperationalError
    assert idx.search('"geospatial governance" AND NOT (broken', tier="T1", limit=5) == []

    # Removing a shard cleans up entries
    shard1.unlink()
    r3 = idx.build_incremental(bib_dir, mappings_dir=mappings_dir, corpus_root=tmp_path)
    assert r3.shards_removed == 1
    assert r3.total_entries == 0
