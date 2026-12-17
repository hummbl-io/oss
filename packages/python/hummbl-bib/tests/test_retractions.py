"""Tests for separate offline Retraction Watch SQLite store (Reinstatement override, 304, 403 fallback)."""

from __future__ import annotations

from pathlib import Path

from hummbl_bib.models import RetractionStatus
from hummbl_bib.retractions import RetractionWatchStore
from hummbl_bib.security import HTTPResponse, SafeHTTPClient

_SAMPLE_RW_CSV = """Record ID,Title,OriginalPaperDOI,RetractionNature,Reason,RetractionDate
101,Retracted Study,10.1000/retracted.1,Retraction,+Falsification/Fabrication of Data,3/15/2023 0:00
102,Reinstated Study Early,10.1000/reinstated.1,Retraction,+Error in Analyses,1/10/2022 0:00
103,Reinstated Study Later,10.1000/reinstated.1,Reinstatement,+Reinstatement After Review,6/20/2023 0:00
104,Concerned Study,10.1000/eoc.1,Expression of concern,+Investigation by Journal,5/01/2024 0:00
105,Corrected Study,10.1000/corrected.1,Correction,+Typo in Table 2,7/01/2024 0:00
106,No DOI Paper,unavailable,Retraction,+Duplication,1/01/2024 0:00
107,Blank DOI Paper,,Retraction,+Duplication,1/01/2024 0:00
"""


def test_retraction_watch_reinstatement_correction_and_invalid_doi_skip(tmp_path: Path) -> None:
    rw = RetractionWatchStore(tmp_path / "retraction_watch.sqlite")
    # Before sync -> UNKNOWN
    assert rw.lookup_doi("10.1000/retracted.1").status == RetractionStatus.UNKNOWN

    imported, skipped = rw.import_csv_text(_SAMPLE_RW_CSV, etag='"v1"')
    assert imported == 5
    assert skipped == 2

    # Retracted
    r = rw.lookup_doi("https://doi.org/10.1000/RETRACTED.1")
    assert r.status == RetractionStatus.RETRACTED
    assert r.retracted is True
    assert "Falsification" in (r.reason or "")

    # Later Reinstatement overrides earlier Retraction
    reinst = rw.lookup_doi("10.1000/reinstated.1")
    assert reinst.status == RetractionStatus.REINSTATED
    assert reinst.retracted is False
    assert reinst.notice_count == 2

    # Expression of concern
    eoc = rw.lookup_doi("10.1000/eoc.1")
    assert eoc.status == RetractionStatus.EXPRESSION_OF_CONCERN
    assert eoc.retracted is False

    # Pure Correction is NOT flagged as retracted
    corr = rw.lookup_doi("10.1000/corrected.1")
    assert corr.status == RetractionStatus.NONE
    assert corr.retracted is False

    # Clean DOI
    clean = rw.lookup_doi("10.1000/clean.999")
    assert clean.status == RetractionStatus.NONE
    assert clean.retracted is False


def test_sync_from_url_handles_304_fresh_skip_and_403_stale_fallback(tmp_path: Path) -> None:
    rw = RetractionWatchStore(tmp_path / "retraction_watch.sqlite")

    # Initial 200 sync
    client_200 = SafeHTTPClient(
        allowed_hosts=("gitlab.com",),
        dns_resolver=lambda _h: ["172.65.251.78"],
        transport=lambda url, hdrs, t, m: HTTPResponse(
            status=200,
            body=_SAMPLE_RW_CSV.encode("utf-8"),
            headers={"etag": '"abc"', "last-modified": "Tue, 16 Dec 2026 00:00:00 GMT"},
        ),
    )
    rep1 = rw.sync_from_url(client_200)
    assert rep1.status == "updated"
    assert rep1.rows_imported == 5

    # Immediate re-sync skipped due to 24h freshness window
    rep2 = rw.sync_from_url(client_200)
    assert rep2.status == "skipped_fresh"

    # Forced sync hitting GitLab 403 Rack Attack retains existing local cache cleanly
    client_403 = SafeHTTPClient(
        allowed_hosts=("gitlab.com",),
        dns_resolver=lambda _h: ["172.65.251.78"],
        transport=lambda url, hdrs, t, m: HTTPResponse(status=403, body=b"Forbidden", headers={}),
    )
    rep3 = rw.sync_from_url(client_403, force=True)
    assert rep3.status == "stale_fallback"
    assert rep3.http_status == 403
    assert rw.lookup_doi("10.1000/retracted.1").retracted is True

    # 304 Not Modified with min_interval_hours=0
    seen_headers: dict[str, str] = {}

    def _transport_304(url, hdrs, t, m):
        seen_headers.update(hdrs)
        return HTTPResponse(status=304, body=b"", headers={})

    client_304 = SafeHTTPClient(
        allowed_hosts=("gitlab.com",),
        dns_resolver=lambda _h: ["172.65.251.78"],
        transport=_transport_304,
    )
    rep4 = rw.sync_from_url(client_304, min_interval_hours=0)
    assert rep4.status == "not_modified"
    assert seen_headers.get("If-None-Match") == '"abc"'
