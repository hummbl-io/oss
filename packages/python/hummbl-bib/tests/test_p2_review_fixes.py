"""Regression tests for P2 review findings on hummbl-io/oss#705."""

from __future__ import annotations

from pathlib import Path

import pytest
from hummbl_bib.bibtex import strip_bibtex_field
from hummbl_bib.index import LocalBibliographyIndex
from hummbl_bib.models import (
    MetadataLicense,
    MetadataMatch,
    ResolutionStatus,
    ResolvedCitation,
)
from hummbl_bib.providers import (
    ProviderAdapter,
    ProviderFetchResult,
    ProviderSearchResult,
)
from hummbl_bib.resolver import BibliographyResolver
from hummbl_bib.retractions import RetractionWatchStore
from hummbl_bib.security import SafeHTTPClient, verify_metadata_match
from hummbl_bib.state import RuntimeStateStore


class _StubProvider(ProviderAdapter):
    name = "stub"
    daily_request_limit = 1
    daily_credit_limit = 10.0
    allowed_hosts: tuple[str, ...] = ()
    supported_id_types: tuple[str, ...] = ("doi",)
    metadata_license = MetadataLicense.CC0
    abstract_redistributable = True
    supports_search = True

    def __init__(self) -> None:
        self.resolve_calls = 0
        self.search_calls: list[int] = []

    def resolve_id(self, _id_type: str, identifier: str, http_client: SafeHTTPClient) -> ProviderFetchResult:
        self.resolve_calls += 1
        return ProviderFetchResult(
            http_status=200,
            citation=ResolvedCitation(
                citation_id=identifier,
                resolution_status=ResolutionStatus.VERIFIED,
                metadata_match=MetadataMatch.UNCHECKED,
                doi=identifier,
                title="Quota Cached Paper",
                authors=["Ada Lovelace"],
                year=2025,
                origin=self.name,
            ),
        )

    def search(
        self, query: str, limit: int, http_client: SafeHTTPClient
    ) -> ProviderSearchResult:
        self.search_calls.append(limit)
        items = [
            ResolvedCitation(
                citation_id=f"stub-{i}",
                resolution_status=ResolutionStatus.VERIFIED,
                metadata_match=MetadataMatch.UNCHECKED,
                doi=f"10.1000/stub-{i}",
                title=f"Stub Result {i}",
                authors=["Ada Lovelace"],
                year=2025,
                origin=self.name,
            )
            for i in range(limit)
        ]
        return ProviderSearchResult(http_status=200, citations=items)


def test_cached_resolve_does_not_consume_quota_or_fail_when_exhausted(tmp_path: Path) -> None:
    state = RuntimeStateStore(tmp_path / "state.sqlite")
    stub = _StubProvider()
    resolver = BibliographyResolver(state=state, providers=[stub])

    first = resolver.resolve("10.1000/cached-quota")
    second = resolver.resolve("10.1000/cached-quota")

    assert first.resolution_status == ResolutionStatus.VERIFIED
    assert second.resolution_status == ResolutionStatus.VERIFIED
    assert stub.resolve_calls == 1


def test_search_cache_key_uses_remaining_count(tmp_path: Path) -> None:
    state = RuntimeStateStore(tmp_path / "state.sqlite")
    stub = _StubProvider()
    stub.daily_request_limit = 10
    resolver = BibliographyResolver(state=state, providers=[stub])

    r1 = resolver.search("epistemic citation", limit=1)
    r2 = resolver.search("epistemic citation", limit=3)

    assert len(r1) == 1
    assert len(r2) == 3
    assert stub.search_calls == [1, 3]


def test_duplicate_bibkey_across_shards_is_rejected_without_data_loss(tmp_path: Path) -> None:
    bib_root = tmp_path / "bibs"
    bib_root.mkdir()
    (bib_root / "a.bib").write_text(
        '@article{dup2025, title={First}, author={Alice}, year={2025}, doi={10.1000/a}}\n',
        encoding="utf-8",
    )
    idx = LocalBibliographyIndex(tmp_path / "bib.sqlite")
    idx.build_incremental(bib_root)

    (bib_root / "b.bib").write_text(
        '@article{dup2025, title={Second}, author={Bob}, year={2025}, doi={10.1000/b}}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate bibkey"):
        idx.build_incremental(bib_root)

    found = idx.lookup_by_bibkey("dup2025")
    assert found is not None
    assert found.title == "First"


def test_include_abstract_false_suppresses_abstract_in_bibtex(tmp_path: Path) -> None:
    bib_root = tmp_path / "bibs"
    bib_root.mkdir()
    (bib_root / "a.bib").write_text(
        '@article{abs2025, title={Paper}, author={Alice}, year={2025}, '
        'url={https://example.org/p}, note={keep me}, abstract={Confidential abstract text}}\n',
        encoding="utf-8",
    )
    idx = LocalBibliographyIndex(tmp_path / "bib.sqlite")
    idx.build_incremental(bib_root)

    cit = idx.lookup_by_bibkey("abs2025", include_bibtex=True, include_abstract=False)
    assert cit is not None
    assert cit.abstract is None
    assert cit.bibtex is not None
    assert "Confidential abstract text" not in cit.bibtex
    assert "abstract" not in cit.bibtex.lower()
    assert "url={https://example.org/p}" in cit.bibtex
    assert "note={keep me}" in cit.bibtex


def test_retraction_sync_rejects_html_200_without_wiping_snapshot(tmp_path: Path) -> None:
    store = RetractionWatchStore(tmp_path / "retractions.sqlite")
    store.import_csv_text(
        "Record ID,OriginalPaperDOI,RetractionNature,Reason,RetractionDate\n"
        "1,10.1000/retracted,Retraction,Fake data,2025-01-01\n"
    )

    class _HtmlHttp(SafeHTTPClient):
        def get(self, url: str, headers=None, max_bytes=None):  # type: ignore[override]
            del url, headers, max_bytes
            from hummbl_bib.security import HTTPResponse

            return HTTPResponse(status=200, headers={}, body=b"<html><body>Error</body></html>")

    report = store.sync_from_url(_HtmlHttp(), force=True)
    assert report.status == "stale_fallback"
    assert store.lookup_doi("10.1000/retracted").retracted is True


def test_non_latin_metadata_matches_accurately() -> None:
    cjk = verify_metadata_match(
        actual_title="知識グラフの構築",
        actual_authors=["山田 太郎"],
        expected_title="知識グラフの構築",
        expected_authors=["山田 太郎"],
    )
    assert cjk == MetadataMatch.EXACT

    cyrillic = verify_metadata_match(
        actual_title="Теория алгоритмов",
        actual_authors=["Иванов Иван"],
        expected_title="Теория алгоритмов",
        expected_authors=["Иванов Иван"],
    )
    assert cyrillic == MetadataMatch.EXACT


def test_commercial_safe_only_strips_abstract_while_preserving_non_canonical_bibtex_fields(
    tmp_path: Path,
) -> None:
    class _RichBibProvider(_StubProvider):
        name = "richbib"
        abstract_redistributable = False

        def resolve_id(self, _id_type: str, identifier: str, http_client: SafeHTTPClient) -> ProviderFetchResult:
            raw_bib = (
                "@article{rich2025,\n"
                "  title = {Rich BibTeX Entry},\n"
                "  author = {Ada Lovelace},\n"
                "  year = {2025},\n"
                "  month = {mar},\n"
                "  url = {https://example.org/paper},\n"
                "  urldate = {2026-12-17},\n"
                "  isbn = {978-0-12-345678-9},\n"
                "  eprint = {2501.00001},\n"
                "  note = {Preprint notes with {nested} braces},\n"
                "  abstract = {Non-redistributable {proprietary} abstract}\n"
                "}"
            )
            return ProviderFetchResult(
                http_status=200,
                citation=ResolvedCitation(
                    citation_id=identifier,
                    resolution_status=ResolutionStatus.VERIFIED,
                    metadata_match=MetadataMatch.UNCHECKED,
                    doi=identifier,
                    title="Rich BibTeX Entry",
                    authors=["Ada Lovelace"],
                    year=2025,
                    abstract="Non-redistributable {proprietary} abstract",
                    bibtex=raw_bib,
                    origin=self.name,
                ),
            )

    state = RuntimeStateStore(tmp_path / "state.sqlite")
    resolver = BibliographyResolver(state=state, providers=[_RichBibProvider()])
    cit = resolver.resolve("10.1000/rich-bib", commercial_safe_only=True)

    assert cit.abstract is None
    assert cit.bibtex is not None
    assert "Non-redistributable" not in cit.bibtex
    assert "abstract" not in cit.bibtex.lower()
    for preserved in (
        "month = {mar}",
        "url = {https://example.org/paper}",
        "urldate = {2026-12-17}",
        "isbn = {978-0-12-345678-9}",
        "eprint = {2501.00001}",
        "note = {Preprint notes with {nested} braces}",
    ):
        assert preserved in cit.bibtex


def test_strip_bibtex_field_multi_entry() -> None:
    bib = (
        "@article{first2020,\n"
        "  title = {First},\n"
        "  abstract = {first abstract},\n"
        "}\n"
        "@book{second2021,\n"
        "  title = {Second},\n"
        "  abstract = {second abstract},\n"
        "  year = {2021},\n"
        "}\n"
    )
    out = strip_bibtex_field(bib, "abstract")
    assert "abstract" not in out.lower()
    assert "first abstract" not in out
    assert "second abstract" not in out
    assert "title = {First}" in out
    assert "title = {Second}" in out
    assert "year = {2021}" in out


def test_strip_bibtex_field_skips_string_preamble_comment() -> None:
    bib = (
        '@string{pub = "Springer"}\n'
        '@preamble{"Header"}\n'
        "@Comment{see https://example.org/@handle for details}\n"
        "@article{real2022,\n"
        "  title = {Real},\n"
        "  journal = pub,\n"
        "  abstract = {the abstract},\n"
        "}\n"
    )
    out = strip_bibtex_field(bib, "abstract")
    assert "the abstract" not in out
    assert '@string{pub = "Springer"}' in out
    assert "title = {Real}" in out
    assert "journal = pub" in out


def test_strip_bibtex_field_paren_delimited() -> None:
    bib = (
        "@article(real2023,\n"
        "  title = {Paren Entry},\n"
        "  abstract = {paren abstract},\n"
        "  note = {value with ) paren and {nested} braces},\n"
        ")\n"
    )
    out = strip_bibtex_field(bib, "abstract")
    assert "paren abstract" not in out
    assert "title = {Paren Entry}" in out
    assert "note = {value with ) paren and {nested} braces}" in out


def test_strip_bibtex_field_quote_inside_braces() -> None:
    bib = (
        '@Comment{12" screen}\n'
        "@article{k,\n"
        "  title = {T},\n"
        "  note = {also 12\" screen},\n"
        "  abstract = {private},\n"
        "}\n"
        "@book{later,\n"
        "  title = {Later},\n"
        "  abstract = {later private},\n"
        "}\n"
    )
    out = strip_bibtex_field(bib, "abstract")
    assert "private" not in out
    assert "later private" not in out
    assert "title = {T}" in out
    assert "title = {Later}" in out


def test_strip_bibtex_field_underscore_hyphen_entry_type() -> None:
    bib = (
        "@custom_type{k,\n"
        "  title = {T},\n"
        "  abstract = {private},\n"
        "}\n"
    )
    out = strip_bibtex_field(bib, "abstract")
    assert "private" not in out
    assert "title = {T}" in out


def test_strip_bibtex_field_paren_inside_brace_entry_key() -> None:
    bib = (
        "@article{k),\n"
        "  title = {T},\n"
        "  abstract = {private},\n"
        "}\n"
    )
    out = strip_bibtex_field(bib, "abstract")
    assert "private" not in out
    assert "title = {T}" in out


def test_strip_bibtex_field_percent_comments() -> None:
    bib = (
        "@article{k,\n"
        "  title = {T},\n"
        "  % editorial note } with tricky chars\n"
        "  abstract = {private},\n"
        "}\n"
    )
    out = strip_bibtex_field(bib, "abstract")
    assert "private" not in out
    assert "title = {T}" in out
