"""ProviderAdapter protocol and 4 built-in zero-dependency L2 providers (Crossref, OpenAlex, DataCite, arXiv)."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from hummbl_bib.bibtex import synthesize_bibtex
from hummbl_bib.models import (
    MetadataLicense,
    MetadataMatch,
    ResolutionStatus,
    ResolvedCitation,
    RetractionStatus,
    utc_now_iso,
)
from hummbl_bib.security import (
    SafeHTTPClient,
    SecurityError,
    normalize_doi,
    quote_path_segment,
    sanitize_external_authors,
    sanitize_external_text,
)

_XML_TAG_RE = re.compile(r"<[^>]+>")
_ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}


@dataclass(slots=True)
class ProviderFetchResult:
    """Normalized outcome of a single L2 provider ID lookup."""

    http_status: int
    citation: ResolvedCitation | None = None
    error: str | None = None


@dataclass(slots=True)
class ProviderSearchResult:
    """Normalized outcome of a single L2 provider search query."""

    http_status: int
    citations: list[ResolvedCitation] = field(default_factory=list)
    error: str | None = None


@runtime_checkable
class ProviderAdapter(Protocol):
    """Extensible plugin contract for L2 scholarly API providers."""

    name: str
    allowed_hosts: tuple[str, ...]
    supported_id_types: tuple[str, ...]
    metadata_license: MetadataLicense
    abstract_redistributable: bool
    daily_request_limit: int | None
    daily_credit_limit: float | None

    def resolve_id(
        self, id_type: str, identifier: str, http_client: SafeHTTPClient
    ) -> ProviderFetchResult: ...

    def search(
        self, query: str, limit: int, http_client: SafeHTTPClient
    ) -> ProviderSearchResult: ...


def _strip_xml_tags(raw: str | None) -> str | None:
    if not raw:
        return None
    return _XML_TAG_RE.sub(" ", raw)


def _decode_openalex_inverted_index(inv: dict[str, list[int]] | None) -> str | None:
    if not inv or not isinstance(inv, dict):
        return None
    pairs: list[tuple[int, str]] = []
    for word, positions in inv.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            if isinstance(pos, int) and 0 <= pos < 20000:
                pairs.append((pos, str(word)))
    if not pairs:
        return None
    pairs.sort(key=lambda p: p[0])
    return " ".join(w for _, w in pairs)


def _safe_year(value: Any) -> int | None:
    if isinstance(value, int) and 1000 <= value <= 2100:
        return value
    if isinstance(value, str):
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) >= 4:
            y = int(digits[:4])
            if 1000 <= y <= 2100:
                return y
    return None


def _make_bibkey(authors: list[str], year: int | None, title: str | None, fallback_id: str) -> str:
    first_surname = "Unknown"
    if authors:
        a0 = authors[0]
        parts = a0.split(",")[0].split() if "," in a0 else a0.split()
        if parts:
            cleaned = re.sub(r"[^A-Za-z0-9]", "", parts[-1])
            if cleaned:
                first_surname = cleaned
    yr = str(year) if year is not None else "nd"
    word = ""
    if title:
        for tok in re.findall(r"[A-Za-z0-9]{4,}", title):
            if tok.lower() not in {"with", "from", "that", "this", "into", "over", "under"}:
                word = tok.capitalize()
                break
    if not word:
        word = re.sub(r"[^A-Za-z0-9]", "", fallback_id)[-8:] or "Work"
    return f"{first_surname}{yr}{word}"


def _parse_crossref_item(item: dict[str, Any]) -> ResolvedCitation:
    doi = normalize_doi(item.get("DOI"))
    raw_titles = item.get("title") or []
    title = sanitize_external_text(raw_titles[0] if raw_titles else None, "title")

    raw_authors: list[str] = []
    for a in item.get("author") or []:
        if not isinstance(a, dict):
            continue
        given = (a.get("given") or "").strip()
        family = (a.get("family") or a.get("name") or "").strip()
        full = f"{given} {family}".strip() if given and family else (family or given)
        if full:
            raw_authors.append(full)
    authors = sanitize_external_authors(raw_authors)

    year: int | None = None
    for date_field in ("published-print", "published-online", "issued", "created"):
        parts = (item.get(date_field) or {}).get("date-parts") or []
        if parts and isinstance(parts[0], list) and parts[0]:
            year = _safe_year(parts[0][0])
            if year is not None:
                break

    containers = item.get("container-title") or []
    venue = sanitize_external_text(
        containers[0] if containers else item.get("publisher"), "venue"
    )
    abstract = sanitize_external_text(_strip_xml_tags(item.get("abstract")), "abstract")

    # Strict retraction check: Crossref places updated-by (type == "retraction") on the retracted work
    retraction_status = RetractionStatus.NONE
    retracted = False
    retraction_reason: str | None = None
    for upd in item.get("updated-by") or []:
        if isinstance(upd, dict) and str(upd.get("type", "")).lower() == "retraction":
            retraction_status = RetractionStatus.RETRACTED
            retracted = True
            retraction_reason = sanitize_external_text(
                upd.get("label") or "Crossref retraction notice", "retraction_reason"
            )
            break

    cid = f"doi:{doi}" if doi else _make_bibkey(authors, year, title, "crossref")
    bibkey = _make_bibkey(authors, year, title, doi or "crossref")
    return ResolvedCitation(
        citation_id=cid,
        resolution_status=ResolutionStatus.VERIFIED,
        metadata_match=MetadataMatch.UNCHECKED,
        doi=doi,
        title=title,
        authors=authors,
        year=year,
        venue=venue,
        abstract=abstract,
        tier=None,
        origin="crossref",
        in_corpus=False,
        ephemeral=True,
        corpus_digest=None,
        retrieved_at=utc_now_iso(),
        retraction_status=retraction_status,
        retracted=retracted,
        retraction_reason=retraction_reason,
        metadata_license=MetadataLicense.CC0,
        abstract_redistributable=False,
        reliability_grade="ungraded",
        l0_available=False,
        l0_notes=[],
        untrusted_external_text=True,
        error=None,
        bibtex=synthesize_bibtex(bibkey, "article", title, authors, year, venue, doi),
    )


class CrossrefProvider:
    """Crossref REST API provider (Polite Pool via mailto)."""

    name = "crossref"
    allowed_hosts = ("api.crossref.org",)
    supported_id_types = ("doi",)
    metadata_license = MetadataLicense.CC0
    abstract_redistributable = False
    daily_request_limit: int | None = 50_000
    daily_credit_limit: float | None = None

    def __init__(self, mailto: str | None = None) -> None:
        self.mailto = mailto or os.environ.get("HUMMBL_BIB_MAILTO")

    def _mailto_qs(self) -> str:
        if not self.mailto:
            return ""
        return f"mailto={urllib.parse.quote(self.mailto, safe='@._+-')}"

    def resolve_id(
        self, id_type: str, identifier: str, http_client: SafeHTTPClient
    ) -> ProviderFetchResult:
        if id_type != "doi":
            return ProviderFetchResult(http_status=404)
        encoded = quote_path_segment(identifier)
        qs = self._mailto_qs()
        url = f"https://api.crossref.org/works/{encoded}" + (f"?{qs}" if qs else "")
        resp = http_client.get(url)
        if resp.status == 404:
            return ProviderFetchResult(http_status=404)
        if resp.status != 200:
            return ProviderFetchResult(http_status=resp.status, error=f"crossref_http_{resp.status}")
        try:
            data = json.loads(resp.body.decode("utf-8"))
            msg = data.get("message")
            if not isinstance(msg, dict):
                return ProviderFetchResult(http_status=502, error="crossref_invalid_payload")
            return ProviderFetchResult(http_status=200, citation=_parse_crossref_item(msg))
        except (ValueError, UnicodeDecodeError) as exc:
            return ProviderFetchResult(http_status=502, error=f"crossref_parse_error:{exc}")

    def search(
        self, query: str, limit: int, http_client: SafeHTTPClient
    ) -> ProviderSearchResult:
        q = urllib.parse.quote(query, safe="")
        rows = max(1, min(limit, 25))
        qs = self._mailto_qs()
        url = f"https://api.crossref.org/works?query={q}&rows={rows}" + (f"&{qs}" if qs else "")
        resp = http_client.get(url)
        if resp.status != 200:
            return ProviderSearchResult(http_status=resp.status, error=f"crossref_http_{resp.status}")
        try:
            data = json.loads(resp.body.decode("utf-8"))
            items = (data.get("message") or {}).get("items") or []
            citations = [_parse_crossref_item(it) for it in items if isinstance(it, dict)]
            return ProviderSearchResult(http_status=200, citations=citations[:limit])
        except (ValueError, UnicodeDecodeError) as exc:
            return ProviderSearchResult(http_status=502, error=f"crossref_parse_error:{exc}")


def _parse_openalex_work(work: dict[str, Any]) -> ResolvedCitation:
    doi = normalize_doi(work.get("doi"))
    title = sanitize_external_text(work.get("display_name") or work.get("title"), "title")

    raw_authors: list[str] = []
    for auth in work.get("authorships") or []:
        if not isinstance(auth, dict):
            continue
        name = (auth.get("author") or {}).get("display_name") or auth.get("raw_author_name")
        if name:
            raw_authors.append(str(name))
    authors = sanitize_external_authors(raw_authors)

    year = _safe_year(work.get("publication_year"))
    primary_loc = work.get("primary_location") or {}
    source = primary_loc.get("source") or {}
    venue = sanitize_external_text(source.get("display_name"), "venue")

    inv_abs = _decode_openalex_inverted_index(work.get("abstract_inverted_index"))
    abstract = sanitize_external_text(inv_abs, "abstract")

    is_retracted = bool(work.get("is_retracted", False))
    retraction_status = (
        RetractionStatus.RETRACTED if is_retracted else RetractionStatus.NONE
    )
    retraction_reason = "OpenAlex is_retracted=true" if is_retracted else None

    oa_id = str(work.get("id") or "")
    cid = f"doi:{doi}" if doi else (oa_id or _make_bibkey(authors, year, title, "openalex"))
    bibkey = _make_bibkey(authors, year, title, doi or oa_id or "openalex")
    return ResolvedCitation(
        citation_id=cid,
        resolution_status=ResolutionStatus.VERIFIED,
        metadata_match=MetadataMatch.UNCHECKED,
        doi=doi,
        title=title,
        authors=authors,
        year=year,
        venue=venue,
        abstract=abstract,
        tier=None,
        origin="openalex",
        in_corpus=False,
        ephemeral=True,
        corpus_digest=None,
        retrieved_at=utc_now_iso(),
        retraction_status=retraction_status,
        retracted=is_retracted,
        retraction_reason=retraction_reason,
        metadata_license=MetadataLicense.CC0,
        # OpenAlex omits plaintext abstracts for legal constraints; the
        # inverted-index reconstruction must not be treated as redistributable.
        abstract_redistributable=False,
        reliability_grade="ungraded",
        l0_available=False,
        l0_notes=[],
        untrusted_external_text=True,
        error=None,
        bibtex=synthesize_bibtex(bibkey, "article", title, authors, year, venue, doi),
    )


class OpenAlexProvider:
    """OpenAlex REST API provider (CC0 metadata, free single-ID lookups, $1/day free key)."""

    name = "openalex"
    allowed_hosts = ("api.openalex.org",)
    supported_id_types = ("doi", "arxiv")
    metadata_license = MetadataLicense.CC0
    abstract_redistributable = True
    daily_request_limit: int | None = 100_000
    daily_credit_limit: float | None = 1.0  # Free API key budget ($1.00/day)

    def __init__(self, api_key: str | None = None, mailto: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("OPENALEX_API_KEY")
        self.mailto = mailto or os.environ.get("HUMMBL_BIB_MAILTO")

    def _auth_params(self) -> list[str]:
        params: list[str] = []
        if self.api_key:
            params.append(f"api_key={urllib.parse.quote(self.api_key, safe='')}")
        if self.mailto:
            params.append(f"mailto={urllib.parse.quote(self.mailto, safe='@._+-')}")
        return params

    def resolve_id(
        self, id_type: str, identifier: str, http_client: SafeHTTPClient
    ) -> ProviderFetchResult:
        if id_type == "doi":
            doi_url = f"https://doi.org/{quote_path_segment(identifier)}"
            url = f"https://api.openalex.org/works/{doi_url}"
        elif id_type == "arxiv":
            bare = identifier.split("v", 1)[0]
            doi_url = f"https://doi.org/{quote_path_segment(f'10.48550/arxiv.{bare}')}"
            url = f"https://api.openalex.org/works/{doi_url}"
        else:
            return ProviderFetchResult(http_status=404)

        params = self._auth_params()
        if params:
            url += "?" + "&".join(params)
        resp = http_client.get(url)
        if resp.status == 404:
            return ProviderFetchResult(http_status=404)
        if resp.status != 200:
            return ProviderFetchResult(http_status=resp.status, error=f"openalex_http_{resp.status}")
        try:
            data = json.loads(resp.body.decode("utf-8"))
            if not isinstance(data, dict) or not data.get("id"):
                return ProviderFetchResult(http_status=502, error="openalex_invalid_payload")
            return ProviderFetchResult(http_status=200, citation=_parse_openalex_work(data))
        except (ValueError, UnicodeDecodeError) as exc:
            return ProviderFetchResult(http_status=502, error=f"openalex_parse_error:{exc}")

    def search(
        self, query: str, limit: int, http_client: SafeHTTPClient
    ) -> ProviderSearchResult:
        params = [
            f"search={urllib.parse.quote(query, safe='')}",
            f"per-page={max(1, min(limit, 25))}",
        ]
        params.extend(self._auth_params())
        url = "https://api.openalex.org/works?" + "&".join(params)
        resp = http_client.get(url)
        if resp.status != 200:
            return ProviderSearchResult(http_status=resp.status, error=f"openalex_http_{resp.status}")
        try:
            data = json.loads(resp.body.decode("utf-8"))
            results = data.get("results") or []
            citations = [_parse_openalex_work(w) for w in results if isinstance(w, dict)]
            return ProviderSearchResult(http_status=200, citations=citations[:limit])
        except (ValueError, UnicodeDecodeError) as exc:
            return ProviderSearchResult(http_status=502, error=f"openalex_parse_error:{exc}")


def _parse_datacite_item(item: dict[str, Any]) -> ResolvedCitation:
    attrs = item.get("attributes") or {}
    doi = normalize_doi(attrs.get("doi") or item.get("id"))
    titles = attrs.get("titles") or []
    raw_title = None
    if titles and isinstance(titles[0], dict):
        raw_title = titles[0].get("title")
    title = sanitize_external_text(raw_title, "title")

    raw_authors: list[str] = []
    for creator in attrs.get("creators") or []:
        if not isinstance(creator, dict):
            continue
        name = creator.get("name") or (
            f"{creator.get('givenName', '')} {creator.get('familyName', '')}".strip()
        )
        if name:
            raw_authors.append(str(name))
    authors = sanitize_external_authors(raw_authors)

    year = _safe_year(attrs.get("publicationYear"))
    pub = attrs.get("publisher")
    if isinstance(pub, dict):
        pub = pub.get("name")
    venue = sanitize_external_text(pub, "venue")

    raw_abs: str | None = None
    for desc in attrs.get("descriptions") or []:
        if isinstance(desc, dict) and str(desc.get("descriptionType", "")).lower() == "abstract":
            raw_abs = desc.get("description")
            break
    abstract = sanitize_external_text(_strip_xml_tags(raw_abs), "abstract")

    cid = f"doi:{doi}" if doi else _make_bibkey(authors, year, title, "datacite")
    bibkey = _make_bibkey(authors, year, title, doi or "datacite")
    return ResolvedCitation(
        citation_id=cid,
        resolution_status=ResolutionStatus.VERIFIED,
        metadata_match=MetadataMatch.UNCHECKED,
        doi=doi,
        title=title,
        authors=authors,
        year=year,
        venue=venue,
        abstract=abstract,
        tier=None,
        origin="datacite",
        in_corpus=False,
        ephemeral=True,
        corpus_digest=None,
        retrieved_at=utc_now_iso(),
        retraction_status=RetractionStatus.UNKNOWN,
        retracted=None,
        retraction_reason=None,
        metadata_license=MetadataLicense.CC0,
        abstract_redistributable=True,
        reliability_grade="ungraded",
        l0_available=False,
        l0_notes=[],
        untrusted_external_text=True,
        error=None,
        bibtex=synthesize_bibtex(bibkey, "misc", title, authors, year, venue, doi),
    )


class DataCiteProvider:
    """DataCite public REST API provider (datasets, preprints, software DOIs)."""

    name = "datacite"
    allowed_hosts = ("api.datacite.org",)
    supported_id_types = ("doi",)
    metadata_license = MetadataLicense.CC0
    abstract_redistributable = True
    daily_request_limit: int | None = 50_000
    daily_credit_limit: float | None = None

    def resolve_id(
        self, id_type: str, identifier: str, http_client: SafeHTTPClient
    ) -> ProviderFetchResult:
        if id_type != "doi":
            return ProviderFetchResult(http_status=404)
        url = f"https://api.datacite.org/dois/{quote_path_segment(identifier)}"
        resp = http_client.get(url)
        if resp.status == 404:
            return ProviderFetchResult(http_status=404)
        if resp.status != 200:
            return ProviderFetchResult(http_status=resp.status, error=f"datacite_http_{resp.status}")
        try:
            data = json.loads(resp.body.decode("utf-8"))
            item = data.get("data")
            if not isinstance(item, dict):
                return ProviderFetchResult(http_status=502, error="datacite_invalid_payload")
            return ProviderFetchResult(http_status=200, citation=_parse_datacite_item(item))
        except (ValueError, UnicodeDecodeError) as exc:
            return ProviderFetchResult(http_status=502, error=f"datacite_parse_error:{exc}")

    def search(
        self, query: str, limit: int, http_client: SafeHTTPClient
    ) -> ProviderSearchResult:
        q = urllib.parse.quote(query, safe="")
        size = max(1, min(limit, 25))
        url = f"https://api.datacite.org/dois?query={q}&page[size]={size}"
        resp = http_client.get(url)
        if resp.status != 200:
            return ProviderSearchResult(http_status=resp.status, error=f"datacite_http_{resp.status}")
        try:
            data = json.loads(resp.body.decode("utf-8"))
            items = data.get("data") or []
            citations = [_parse_datacite_item(it) for it in items if isinstance(it, dict)]
            return ProviderSearchResult(http_status=200, citations=citations[:limit])
        except (ValueError, UnicodeDecodeError) as exc:
            return ProviderSearchResult(http_status=502, error=f"datacite_parse_error:{exc}")


def _parse_arxiv_atom(xml_bytes: bytes) -> list[ResolvedCitation]:
    # Reject DTD/ENTITY declarations before invoking ElementTree
    if b"<!DOCTYPE" in xml_bytes[:4096].upper() or b"<!ENTITY" in xml_bytes[:4096].upper():
        raise SecurityError("Rejected XML containing DOCTYPE/ENTITY declaration")
    root = ET.fromstring(xml_bytes)
    citations: list[ResolvedCitation] = []
    for entry in root.findall("atom:entry", _ATOM_NS):
        raw_id = (entry.findtext("atom:id", default="", namespaces=_ATOM_NS) or "").strip()
        raw_title = entry.findtext("atom:title", default="", namespaces=_ATOM_NS)
        if not raw_id or not raw_title:
            continue
        arxiv_short = raw_id.rsplit("/abs/", 1)[-1].strip()
        title = sanitize_external_text(raw_title, "title")
        raw_authors = [
            a.findtext("atom:name", default="", namespaces=_ATOM_NS)
            for a in entry.findall("atom:author", _ATOM_NS)
        ]
        authors = sanitize_external_authors([a for a in raw_authors if a])
        published = entry.findtext("atom:published", default="", namespaces=_ATOM_NS)
        year = _safe_year(published)
        summary = sanitize_external_text(
            entry.findtext("atom:summary", default="", namespaces=_ATOM_NS), "abstract"
        )
        raw_doi = entry.findtext("arxiv:doi", default="", namespaces=_ATOM_NS)
        doi = normalize_doi(raw_doi)
        if not doi and re.match(r"^\d{4}\.\d{4,5}", arxiv_short):
            bare = arxiv_short.split("v", 1)[0]
            doi = normalize_doi(f"10.48550/arxiv.{bare}")

        cat_el = entry.find("arxiv:primary_category", _ATOM_NS)
        cat = cat_el.attrib.get("term") if cat_el is not None else None
        venue = sanitize_external_text(f"arXiv:{cat}" if cat else "arXiv", "venue")

        cid = f"arxiv:{arxiv_short}"
        bibkey = _make_bibkey(authors, year, title, arxiv_short)
        citations.append(
            ResolvedCitation(
                citation_id=cid,
                resolution_status=ResolutionStatus.VERIFIED,
                metadata_match=MetadataMatch.UNCHECKED,
                doi=doi,
                title=title,
                authors=authors,
                year=year,
                venue=venue,
                abstract=summary,
                tier=None,
                origin="arxiv",
                in_corpus=False,
                ephemeral=True,
                corpus_digest=None,
                retrieved_at=utc_now_iso(),
                retraction_status=RetractionStatus.UNKNOWN,
                retracted=None,
                retraction_reason=None,
                metadata_license=MetadataLicense.CC0,
                abstract_redistributable=False,
                reliability_grade="ungraded",
                l0_available=False,
                l0_notes=[],
                untrusted_external_text=True,
                error=None,
                bibtex=synthesize_bibtex(bibkey, "misc", title, authors, year, venue, doi),
            )
        )
    return citations


class ArxivProvider:
    """arXiv public Atom API provider (preprints)."""

    name = "arxiv"
    allowed_hosts = ("export.arxiv.org",)
    supported_id_types = ("arxiv",)
    metadata_license = MetadataLicense.CC0
    abstract_redistributable = True
    daily_request_limit: int | None = 10_000
    daily_credit_limit: float | None = None

    def resolve_id(
        self, id_type: str, identifier: str, http_client: SafeHTTPClient
    ) -> ProviderFetchResult:
        if id_type != "arxiv":
            return ProviderFetchResult(http_status=404)
        url = f"https://export.arxiv.org/api/query?id_list={quote_path_segment(identifier)}"
        resp = http_client.get(url, headers={"Accept": "application/atom+xml"})
        if resp.status != 200:
            return ProviderFetchResult(http_status=resp.status, error=f"arxiv_http_{resp.status}")
        try:
            items = _parse_arxiv_atom(resp.body)
            if not items:
                return ProviderFetchResult(http_status=404)
            return ProviderFetchResult(http_status=200, citation=items[0])
        except (ET.ParseError, SecurityError) as exc:
            return ProviderFetchResult(http_status=502, error=f"arxiv_parse_error:{exc}")

    def search(
        self, query: str, limit: int, http_client: SafeHTTPClient
    ) -> ProviderSearchResult:
        q = urllib.parse.quote(query, safe="")
        max_res = max(1, min(limit, 25))
        url = f"https://export.arxiv.org/api/query?search_query=all:{q}&max_results={max_res}"
        resp = http_client.get(url, headers={"Accept": "application/atom+xml"})
        if resp.status != 200:
            return ProviderSearchResult(http_status=resp.status, error=f"arxiv_http_{resp.status}")
        try:
            items = _parse_arxiv_atom(resp.body)
            return ProviderSearchResult(http_status=200, citations=items[:limit])
        except (ET.ParseError, SecurityError) as exc:
            return ProviderSearchResult(http_status=502, error=f"arxiv_parse_error:{exc}")
