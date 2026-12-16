"""Command-line interface for hummbl-bib."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hummbl_bib.index import LocalBibliographyIndex
from hummbl_bib.resolver import BibliographyResolver
from hummbl_bib.retractions import RetractionWatchStore
from hummbl_bib.security import SafeHTTPClient
from hummbl_bib.state import RuntimeStateStore


def _build_resolver(args: argparse.Namespace) -> BibliographyResolver:
    index = LocalBibliographyIndex(args.index_db) if args.index_db else None
    rw = RetractionWatchStore(args.retractions_db) if args.retractions_db else None
    state = RuntimeStateStore(args.state_db) if args.state_db else None
    return BibliographyResolver(index=index, retractions=rw, state=state)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hummbl-bib",
        description="Local-first federated epistemic bibliography resolver (L1 WAL FTS5 -> L2 open APIs).",
    )
    parser.add_argument(
        "--index-db",
        default="dist/bibliography.sqlite",
        help="Path to L1 WAL SQLite FTS5 database (default: dist/bibliography.sqlite)",
    )
    parser.add_argument(
        "--retractions-db",
        default=".cache/retraction_watch.sqlite",
        help="Path to offline Retraction Watch SQLite DB (default: .cache/retraction_watch.sqlite)",
    )
    parser.add_argument(
        "--state-db",
        default=".cache/hummbl-bib-state.sqlite",
        help="Path to shared WAL runtime state DB (default: .cache/hummbl-bib-state.sqlite)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # index
    p_idx = sub.add_parser("index", help="Build or incrementally update the L1 WAL SQLite FTS5 index.")
    p_idx.add_argument("--bib-dir", required=True, help="Directory containing .bib files")
    p_idx.add_argument("--mappings-dir", default=None, help="Optional mappings/ directory for hash tracking")
    p_idx.add_argument("--corpus-root", default=None, help="Optional corpus root containing corpus-manifest.json")

    # resolve
    p_res = sub.add_parser("resolve", help="Resolve a DOI, arXiv ID, or BibTeX key (L1 -> L2).")
    p_res.add_argument("identifier", help="DOI, arXiv ID, or BibTeX key")
    p_res.add_argument("--expected-title", default=None, help="Cross-check resolved title against expectation")
    p_res.add_argument("--expected-author", action="append", default=None, help="Cross-check author surname (repeatable)")
    p_res.add_argument("--local-only", action="store_true", help="Disable L2 fallback (deterministic L1 only)")
    p_res.add_argument("--commercial-safe-only", action="store_true", help="Exclude non-commercial providers/abstracts")
    p_res.add_argument("--no-abstract", action="store_true", help="Omit abstract from output")
    p_res.add_argument("--no-bibtex", action="store_true", help="Omit bibtex from output")
    p_res.add_argument("--session-id", default="cli", help="Session ID for miss staging deduplication")
    p_res.add_argument("--research-brief-gap", action="store_true", help="Mark miss as research_brief_gap=true")
    p_res.add_argument("--operator-tag", default=None, help="Optional Base120/taxonomy operator tag")

    # search
    p_srch = sub.add_parser("search", help="Search L1 FTS5 and cascade to L2 open APIs on miss.")
    p_srch.add_argument("query", help="Search text")
    p_srch.add_argument("--tier", default=None, help="Optional L1 tier filter (e.g., T1)")
    p_srch.add_argument("--limit", type=int, default=10, help="Max results (default: 10)")
    p_srch.add_argument("--local-only", action="store_true", help="Disable L2 fallback")
    p_srch.add_argument("--commercial-safe-only", action="store_true", help="Exclude non-commercial providers/abstracts")
    p_srch.add_argument("--no-abstract", action="store_true", help="Omit abstracts from output")
    p_srch.add_argument("--include-bibtex", action="store_true", help="Include BibTeX entries")
    p_srch.add_argument("--session-id", default="cli", help="Session ID for miss staging")

    # sync-retractions
    p_rw = sub.add_parser("sync-retractions", help="Sync CC0 Retraction Watch CSV into retraction_watch.sqlite.")
    p_rw.add_argument("--force", action="store_true", help="Bypass 24h freshness check")
    p_rw.add_argument("--from-csv", default=None, help="Import from a local CSV file instead of network")

    # export-misses
    p_exp = sub.add_parser("export-misses", help="Export promotion-eligible staged L1 misses as JSONL.")
    p_exp.add_argument("--min-sessions", type=int, default=2, help="Minimum distinct sessions (default: 2)")
    p_exp.add_argument("--no-brief-gaps", action="store_true", help="Do not include single-session research_brief_gap rows")
    p_exp.add_argument("--limit", type=int, default=500, help="Max receipts to export")

    # status
    sub.add_parser("status", help="Show L1 index, Retraction Watch, and WAL runtime state summary.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "index":
        idx = LocalBibliographyIndex(args.index_db)
        report = idx.build_incremental(
            bib_dir=args.bib_dir,
            mappings_dir=args.mappings_dir,
            corpus_root=args.corpus_root,
        )
        print(
            json.dumps(
                {
                    "db_path": report.db_path,
                    "shards_scanned": report.shards_scanned,
                    "shards_updated": report.shards_updated,
                    "shards_skipped": report.shards_skipped,
                    "shards_removed": report.shards_removed,
                    "total_entries": report.total_entries,
                    "corpus_digest": report.corpus_digest,
                },
                indent=2,
            )
        )
        return 0

    if args.command == "sync-retractions":
        rw = RetractionWatchStore(args.retractions_db)
        if args.from_csv:
            csv_text = Path(args.from_csv).read_text(encoding="utf-8", errors="replace")
            imported, skipped = rw.import_csv_text(csv_text)
            print(json.dumps({"status": "updated", "rows_imported": imported, "rows_skipped": skipped}, indent=2))
            return 0
        report = rw.sync_from_url(SafeHTTPClient(), force=args.force)
        print(
            json.dumps(
                {
                    "status": report.status,
                    "rows_imported": report.rows_imported,
                    "rows_skipped": report.rows_skipped,
                    "http_status": report.http_status,
                    "message": report.message,
                },
                indent=2,
            )
        )
        return 0

    if args.command == "export-misses":
        state = RuntimeStateStore(args.state_db)
        receipts = state.export_misses(
            min_sessions=args.min_sessions,
            include_brief_gaps=not args.no_brief_gaps,
            limit=args.limit,
        )
        for rec in receipts:
            print(json.dumps(rec.to_dict(), separators=(",", ":")))
        return 0

    if args.command == "status":
        idx = LocalBibliographyIndex(args.index_db)
        rw = RetractionWatchStore(args.retractions_db)
        state = RuntimeStateStore(args.state_db)
        print(
            json.dumps(
                {
                    "l1_index": idx.stats(),
                    "retraction_watch": {
                        "available": rw.is_available(),
                        "db_path": str(rw.db_path),
                    },
                    "runtime_state": state.summary(),
                },
                indent=2,
            )
        )
        return 0

    resolver = _build_resolver(args)
    if args.command == "resolve":
        cit = resolver.resolve(
            identifier=args.identifier,
            expected_title=args.expected_title,
            expected_authors=args.expected_author,
            local_only=args.local_only,
            commercial_safe_only=args.commercial_safe_only,
            include_abstract=not args.no_abstract,
            include_bibtex=not args.no_bibtex,
            session_id=args.session_id,
            research_brief_gap=args.research_brief_gap,
            operator_tag=args.operator_tag,
        )
        print(json.dumps(cit.to_dict(include_bibtex=not args.no_bibtex), indent=2))
        return 0 if cit.resolution_status.value == "VERIFIED" else 1

    if args.command == "search":
        hits = resolver.search(
            query=args.query,
            tier=args.tier,
            limit=args.limit,
            local_only=args.local_only,
            commercial_safe_only=args.commercial_safe_only,
            include_abstract=not args.no_abstract,
            include_bibtex=args.include_bibtex,
            session_id=args.session_id,
        )
        print(json.dumps([h.to_dict(include_bibtex=args.include_bibtex) for h in hits], indent=2))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
