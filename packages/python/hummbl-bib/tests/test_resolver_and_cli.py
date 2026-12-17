"""Offline end-to-end tests for BibliographyResolver (4 mocked L2 providers) and CLI."""

from __future__ import annotations

import json
from pathlib import Path

from hummbl_bib.cli import main as cli_main
from hummbl_bib.index import LocalBibliographyIndex
from hummbl_bib.models import (
    MetadataLicense,
    MetadataMatch,
    ResolutionStatus,
    RetractionStatus,
)
from hummbl_bib.providers import (
    ArxivProvider,
    CrossrefProvider,
    DataCiteProvider,
    OpenAlexProvider,
)
from hummbl_bib.resolver import BibliographyResolver
from hummbl_bib.retractions import RetractionWatchStore
from hummbl_bib.security import HTTPResponse, SafeHTTPClient
from hummbl_bib.state import RuntimeStateStore

_CROSSREF_WORK = {
    "message": {
        "DOI": "10.1038/s41586-021-03819-2",
        "title": ["Highly accurate protein structure prediction with AlphaFold"],
        "author": [{"given": "John", "family": "Jumper"}, {"given": "Demis", "family": "Hassabis"}],
        "issued": {"date-parts": [[2021, 7, 15]]},
        "container-title": ["Nature"],
        "abstract": "<jats:p>Proteins are essential to life.</jats:p>",
        "update-to": [{"type": "erratum", "label": "Author Correction"}],
    }
}

_OPENALEX_WORK = {
    "id": "https://openalex.org/W99999",
    "doi": "https://doi.org/10.1000/oa.retracted",
    "display_name": "Retracted OpenAlex Paper",
    "publication_year": 2024,
    "is_retracted": True,
    "authorships": [{"author": {"display_name": "Jane Doe"}}],
    "primary_location": {"source": {"display_name": "Open Journal"}},
    "abstract_inverted_index": {"This": [0], "paper": [1], "was": [2], "retracted.": [3]},
}

_DATACITE_WORK = {
    "data": {
        "id": "10.5281/zenodo.123456",
        "attributes": {
            "doi": "10.5281/zenodo.123456",
            "titles": [{"title": "HUMMBL Benchmark Dataset"}],
            "creators": [{"name": "Bowlby, Reuben"}],
            "publicationYear": 2026,
            "publisher": "Zenodo",
            "descriptions": [{"descriptionType": "Abstract", "description": "Open benchmark data."}],
        },
    }
}

_ARXIV_ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2409.13740v1</id>
    <title>PaperQA2: High-Accuracy Scientific Retrieval</title>
    <summary>Retrieval augmented scientific QA.</summary>
    <published>2024-09-20T00:00:00Z</published>
    <author><name>Michael Skarlinski</name></author>
    <arxiv:primary_category term="cs.AI" />
  </entry>
</feed>
"""


def _mock_http_client(mode: str = "normal") -> SafeHTTPClient:
    def _transport(url: str, hdrs: dict[str, str], timeout: float, max_bytes: int) -> HTTPResponse:
        if mode == "outage":
            return HTTPResponse(status=503, body=b"Service Unavailable", headers={})
        if "api.crossref.org/works/10.1038" in url:
            return HTTPResponse(status=200, body=json.dumps(_CROSSREF_WORK).encode("utf-8"), headers={})
        if "api.datacite.org/dois/10.5281" in url:
            return HTTPResponse(status=200, body=json.dumps(_DATACITE_WORK).encode("utf-8"), headers={})
        if "api.openalex.org/works/https://doi.org/10.1000%2Foa.retracted" in url:
            return HTTPResponse(status=200, body=json.dumps(_OPENALEX_WORK).encode("utf-8"), headers={})
        if "api.openalex.org/works?search=" in url:
            return HTTPResponse(
                status=200,
                body=json.dumps({"results": [_OPENALEX_WORK]}).encode("utf-8"),
                headers={},
            )
        if "export.arxiv.org/api/query?id_list=2409.13740" in url:
            return HTTPResponse(status=200, body=_ARXIV_ATOM, headers={})
        return HTTPResponse(status=404, body=b"Not Found", headers={})

    return SafeHTTPClient(
        dns_resolver=lambda _h: ["93.184.216.34"],
        transport=_transport,
    )


def test_resolver_l1_l2_cascade_mismatch_retraction_and_tri_state(tmp_path: Path) -> None:
    bib_dir = tmp_path / "bibliography"
    bib_dir.mkdir()
    (bib_dir / "T1_canonical.bib").write_text(
        "@book{Pearl2009Causality,\n"
        "  author = {Pearl, Judea},\n"
        "  title = {Causality},\n"
        "  publisher = {Cambridge University Press},\n"
        "  year = {2009},\n"
        "  doi = {10.1017/cbo9780511803161},\n"
        "  abstract = {Foundational causal inference text.}\n"
        "}\n",
        encoding="utf-8",
    )

    idx = LocalBibliographyIndex(tmp_path / "dist" / "bibliography.sqlite", corpus_root=tmp_path)
    idx.build_incremental(bib_dir, corpus_root=tmp_path)

    rw = RetractionWatchStore(tmp_path / "rw.sqlite")
    rw.import_csv_text(
        "Record ID,Title,OriginalPaperDOI,RetractionNature,Reason,RetractionDate\n"
        "1,Causal Test,10.1017/cbo9780511803161,Retraction,+Test Alarm,1/01/2025 0:00\n"
    )
    alerts: list[str] = []
    state = RuntimeStateStore(tmp_path / "state.sqlite")
    resolver = BibliographyResolver(
        index=idx,
        retractions=rw,
        state=state,
        providers=[CrossrefProvider(), DataCiteProvider(), OpenAlexProvider(), ArxivProvider()],
        http_client=_mock_http_client("normal"),
        retraction_alert_callback=lambda c: alerts.append(c.citation_id),
    )

    # 1. L1 hit triggers offline Retraction Watch overlay + bus alert callback
    l1 = resolver.resolve("10.1017/cbo9780511803161", expected_title="Causality")
    assert l1.resolution_status == ResolutionStatus.VERIFIED
    assert l1.in_corpus is True
    assert l1.ephemeral is False
    assert l1.retraction_status == RetractionStatus.RETRACTED
    assert l1.retracted is True
    assert l1.metadata_match == MetadataMatch.EXACT
    assert alerts == ["Pearl2009Causality"]

    # 2. L2 Crossref hit: Erratum is NOT retraction, commercial_safe_only strips Crossref abstract
    cr = resolver.resolve(
        "10.1038/s41586-021-03819-2",
        expected_title="Quantum Gravity in Five Dimensions",
        commercial_safe_only=True,
        session_id="sess-a",
    )
    assert cr.resolution_status == ResolutionStatus.VERIFIED
    assert cr.origin == "crossref"
    assert cr.in_corpus is False
    assert cr.ephemeral is True
    assert cr.retracted is False
    assert cr.metadata_match == MetadataMatch.MISMATCH
    assert cr.abstract is None  # stripped because abstract_redistributable=False
    assert cr.metadata_license == MetadataLicense.CC0

    # 3. L2 DataCite hit (falls through Crossref 404 -> DataCite 200)
    dc = resolver.resolve("10.5281/zenodo.123456", session_id="sess-a")
    assert dc.resolution_status == ResolutionStatus.VERIFIED
    assert dc.origin == "datacite"
    assert dc.venue == "Zenodo"

    # 4. L2 OpenAlex hit with live is_retracted=true + inverted-index abstract decoded
    oa = resolver.resolve("10.1000/oa.retracted", session_id="sess-a")
    assert oa.resolution_status == ResolutionStatus.VERIFIED
    assert oa.origin == "openalex"
    assert oa.retracted is True
    assert oa.abstract == "This paper was retracted."

    # 5. Typed arXiv dispatch
    ax = resolver.resolve("arxiv:2409.13740")
    assert ax.resolution_status == ResolutionStatus.VERIFIED
    assert ax.origin == "arxiv"
    assert ax.doi == "10.48550/arxiv.2409.13740"

    # 6. Opaque BibTeX key NOT fuzzy-matched to L2
    opaque = resolver.resolve("OEDHealth")
    assert opaque.resolution_status == ResolutionStatus.NOT_FOUND
    assert opaque.error == "bibkey_not_in_local_corpus"

    # 7. Authoritative 404 across all providers -> NOT_FOUND
    missing = resolver.resolve("10.9999/nonexistent.999")
    assert missing.resolution_status == ResolutionStatus.NOT_FOUND

    # 8. Transient outage -> UNAVAILABLE (distinct from NOT_FOUND)
    outage_resolver = BibliographyResolver(
        index=idx,
        retractions=rw,
        state=RuntimeStateStore(tmp_path / "state2.sqlite"),
        http_client=_mock_http_client("outage"),
    )
    unavail = outage_resolver.resolve("10.9999/outage.1")
    assert unavail.resolution_status == ResolutionStatus.UNAVAILABLE

    # 9. Kill switch forces local_only
    ks_resolver = BibliographyResolver(
        index=idx,
        http_client=_mock_http_client("normal"),
        kill_switch_check=lambda: True,
    )
    blocked = ks_resolver.resolve("10.1038/s41586-021-03819-2")
    assert blocked.resolution_status == ResolutionStatus.NOT_FOUND
    assert blocked.error == "local_only_miss"

    # 10. verify_batch defaults include_abstract=False
    batch = resolver.verify_batch([{"doi": "10.5281/zenodo.123456", "expected_title": "HUMMBL Benchmark Dataset"}])
    assert len(batch) == 1
    assert batch[0].abstract is None
    assert batch[0].metadata_match == MetadataMatch.EXACT


def test_cli_index_resolve_status_and_export_misses(tmp_path: Path, capsys) -> None:
    bib_dir = tmp_path / "bibliography"
    bib_dir.mkdir()
    (bib_dir / "T1_canonical.bib").write_text(
        "@article{CliTest2026,\n"
        "  author = {Tester, Alice},\n"
        "  title = {CLI Grounding Test},\n"
        "  journal = {Test Journal},\n"
        "  year = {2026},\n"
        "  doi = {10.1000/cli.2026},\n"
        "  abstract = {Testing CLI end to end.}\n"
        "}\n",
        encoding="utf-8",
    )
    idx_db = str(tmp_path / "bib.sqlite")
    rw_db = str(tmp_path / "rw.sqlite")
    st_db = str(tmp_path / "state.sqlite")

    rc = cli_main(["--index-db", idx_db, "--retractions-db", rw_db, "--state-db", st_db, "index", "--bib-dir", str(bib_dir)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["total_entries"] == 1

    rc2 = cli_main(["--index-db", idx_db, "--retractions-db", rw_db, "--state-db", st_db, "resolve", "10.1000/cli.2026", "--local-only"])
    assert rc2 == 0
    res = json.loads(capsys.readouterr().out)
    assert res["citation_id"] == "CliTest2026"
    assert res["in_corpus"] is True

    rc3 = cli_main(["--index-db", idx_db, "--retractions-db", rw_db, "--state-db", st_db, "status"])
    assert rc3 == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["l1_index"]["total_entries"] == 1


def test_crossref_updated_by_retraction_vs_update_to_notice() -> None:
    """Crossref places updated-by on the retracted original and update-to on the notice."""
    from hummbl_bib.providers import _parse_crossref_item

    retracted_original = _parse_crossref_item(
        {
            "DOI": "10.1016/S0140-6736(97)11096-0",
            "title": ["Ileal-lymphoid-nodular hyperplasia"],
            "author": [{"given": "A J", "family": "Wakefield"}],
            "issued": {"date-parts": [[1998]]},
            "updated-by": [{"type": "retraction", "label": "Retraction"}],
            "update-to": [],
        }
    )
    assert retracted_original.retraction_status == RetractionStatus.RETRACTED
    assert retracted_original.retracted is True

    retraction_notice = _parse_crossref_item(
        {
            "DOI": "10.1016/S0140-6736(10)60175-4",
            "title": ["Retraction--Ileal-lymphoid-nodular hyperplasia"],
            "author": [{"given": "The Editors", "family": "Lancet"}],
            "issued": {"date-parts": [[2010]]},
            "update-to": [{"type": "retraction", "label": "Retraction"}],
        }
    )
    assert retraction_notice.retraction_status == RetractionStatus.NONE
    assert retraction_notice.retracted is False
