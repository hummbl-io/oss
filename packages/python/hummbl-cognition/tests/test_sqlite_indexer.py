"""Unit tests for Tier 1 SQLite WAL indexer (relational + FTS5 + recursive graph traversal)."""
import tempfile
from pathlib import Path

import pytest

from hummbl_cognition.ledger_writer import read_entries
from hummbl_cognition.models import LedgerEntry, compute_content_hash
from hummbl_cognition.sqlite_indexer import (
    build_sqlite_index,
    get_epistemic_status,
    index_single_entry,
    search_entries,
    traverse_graph,
)


@pytest.mark.parametrize("entry_type", ["MILESTONE", "HULE"])
@pytest.mark.parametrize("incremental", [False, True])
def test_metadata_filters_preserve_stored_case(tmp_path, entry_type, incremental):
    """SQLite exact filters match ledger reads, including historical types and tags."""
    entry = LedgerEntry.create(
        agent="reviewer", vendor="local", model="test", entry_type=entry_type,
        scope="project", content="Recorded release milestone", tags=("ReleaseCandidate",),
    )
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(entry.to_jsonl() + "\n", encoding="utf-8")
    database = tmp_path / "index.db"
    if incremental:
        index_single_entry(entry, db_path=database)
    else:
        assert build_sqlite_index(ledger_path=ledger, db_path=database) == 1

    for filters in (
        {"entry_type": entry_type},
        {"tags": ["ReleaseCandidate"]},
        {"entry_type": entry_type, "tags": ["ReleaseCandidate"], "scope": "project"},
        {"entry_type": entry_type.lower()},
        {"tags": ["releasecandidate"]},
        {"scope": "PROJECT"},
    ):
        expected = [row.id for row in read_entries(ledger_path=ledger, **filters)]
        found = [row["id"] for row in search_entries("", db_path=database, **filters)]
        assert found == expected, filters

def test_sqlite_indexer_lifecycle_and_traversal():
    """Verify build, FTS5 search, and recursive graph traversal in SQLite indexer."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        ledger_file = tmp_path / "ledger.jsonl"
        db_file = tmp_path / "index.db"

        # Create 3 linked entries (clp-1 -> clp-2 -> clp-3)
        entries = []
        for i, (eid, links, supersedes, content, tag) in enumerate([
            ("clp-111111111111", ("clp-222222222222",), None, "Root architecture decision on memory systems", "architecture"),
            ("clp-222222222222", ("clp-333333333333",), None, "Derived SQLite index implementation", "database"),
            ("clp-333333333333", (), "clp-222222222222", "Superseded index schema with FTS5", "fts5"),
        ], start=1):
            e = LedgerEntry(
                id=eid,
                timestamp=f"2026-08-31T12:0{i}:00Z",
                agent="gemini (agent)",
                vendor="google",
                model="gemini-3.7-flash",
                type="decision",
                scope="project",
                content=content,
                content_hash=compute_content_hash(
                    agent="gemini (agent)",
                    vendor="google",
                    model="gemini-3.7-flash",
                    entry_type="decision",
                    scope="project",
                    content=content
                ),
                confidence=0.9,
                tags=(tag,),
                links=links,
                supersedes=supersedes,
            )
            entries.append(e)

        with open(ledger_file, "w", encoding="utf-8") as f:
            for e in entries:
                f.write(e.to_jsonl() + "\n")

        # 1. Build Index
        count = build_sqlite_index(ledger_path=ledger_file, db_path=db_file)
        assert count == 3
        assert db_file.exists()

        # 2. Search FTS5
        res_arch = search_entries("architecture", db_path=db_file)
        assert len(res_arch) == 1
        assert res_arch[0]["id"] == "clp-111111111111"
        assert "architecture" in res_arch[0]["tags"]

        # Search with Tag Filter
        res_tag = search_entries("", tags=["fts5"], db_path=db_file)
        assert len(res_tag) == 1
        assert res_tag[0]["id"] == "clp-333333333333"

        # 3. Recursive Graph Traversal
        chain = traverse_graph("clp-111111111111", db_path=db_file, max_depth=5)
        assert len(chain) == 2
        # Depth 1: clp-1 -> clp-2
        assert chain[0]["from_id"] == "clp-111111111111"
        assert chain[0]["to_id"] == "clp-222222222222"
        assert chain[0]["depth"] == 1
        # Depth 2: clp-2 -> clp-3
        assert chain[1]["from_id"] == "clp-222222222222"
        assert chain[1]["to_id"] == "clp-333333333333"
        assert chain[1]["depth"] == 2


def test_sqlite_indexer_contests_and_valid_time(tmp_path: Path):
    """Verify CLP v1.1 contests edges, valid_time as_of filtering, and get_epistemic_status."""
    ledger_file = tmp_path / "ledger.jsonl"
    db_file = tmp_path / "index.db"

    def _mk(eid, ts, content, *, valid_time=None, supersedes=None, contests=None, evidence=None):
        return LedgerEntry(
            id=eid,
            timestamp=ts,
            agent="agy",
            vendor="google",
            model="gemini",
            type="decision",
            scope="project",
            content=content,
            content_hash=compute_content_hash(
                agent="agy",
                vendor="google",
                model="gemini",
                entry_type="decision",
                scope="project",
                content=content,
            ),
            valid_time=valid_time,
            supersedes=supersedes,
            contests=contests,
            evidence=evidence,
        )

    e1 = _mk("clp-aaaaaaaaaaaa", "2026-10-01T00:00:00Z", "Original policy claim", valid_time="2026-10-01T00:00:00Z")
    e2 = _mk(
        "clp-bbbbbbbbbbbb",
        "2026-10-05T00:00:00Z",
        "Disputing original policy claim",
        valid_time="2026-10-05T00:00:00Z",
        contests="clp-aaaaaaaaaaaa",
        evidence="audit://report-1",
    )
    e3 = _mk(
        "clp-cccccccccccc",
        "2026-10-10T00:00:00Z",
        "Future scheduled policy",
        valid_time="2026-11-01T00:00:00Z",
    )
    e4 = _mk(
        "clp-dddddddddddd",
        "2026-10-12T00:00:00Z",
        "Replacement policy superseding original",
        valid_time="2026-10-12T00:00:00Z",
        supersedes="clp-aaaaaaaaaaaa",
        evidence="adr://ADR-999",
    )

    ledger_file.write_text("\n".join(e.to_jsonl() for e in (e1, e2, e3, e4)) + "\n", encoding="utf-8")
    assert build_sqlite_index(ledger_path=ledger_file, db_path=db_file) == 4

    # as_of before future valid_time excludes e3
    as_of_oct = search_entries("policy", db_path=db_file, as_of="2026-10-15T00:00:00Z")
    ids_oct = {r["id"] for r in as_of_oct}
    assert "clp-cccccccccccc" not in ids_oct
    assert {"clp-aaaaaaaaaaaa", "clp-bbbbbbbbbbbb", "clp-dddddddddddd"} <= ids_oct

    # exclude_contested and exclude_superseded filter out e1 as of Oct 15
    clean_oct = search_entries(
        "policy",
        db_path=db_file,
        as_of="2026-10-15T00:00:00Z",
        exclude_contested=True,
        exclude_superseded=True,
    )
    assert "clp-aaaaaaaaaaaa" not in {r["id"] for r in clean_oct}

    # Before e2 contested or e4 superseded e1 (Oct 03), e1 is still clean
    clean_early = search_entries(
        "policy",
        db_path=db_file,
        as_of="2026-10-03T00:00:00Z",
        exclude_contested=True,
        exclude_superseded=True,
    )
    assert [r["id"] for r in clean_early] == ["clp-aaaaaaaaaaaa"]

    # get_epistemic_status surfaces both incoming edges with provenance
    status = get_epistemic_status("clp-aaaaaaaaaaaa", db_path=db_file, as_of="2026-10-15T00:00:00Z")
    assert status["found"] is True
    assert status["valid_at_as_of"] is True
    assert len(status["contested_by"]) == 1
    assert status["contested_by"][0]["source_id"] == "clp-bbbbbbbbbbbb"
    assert status["contested_by"][0]["evidence"] == "audit://report-1"
    assert len(status["superseded_by"]) == 1
    assert status["superseded_by"][0]["source_id"] == "clp-dddddddddddd"

