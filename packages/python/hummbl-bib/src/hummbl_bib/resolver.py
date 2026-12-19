"""Local-first federated bibliography resolver (L1 WAL FTS5 + Retraction Watch -> always-on L2 cascade)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from hummbl_bib.index import LocalBibliographyIndex
from hummbl_bib.models import (
    MetadataLicense,
    MetadataMatch,
    ResolutionStatus,
    ResolvedCitation,
    RetractionStatus,
)
from hummbl_bib.providers import (
    ArxivProvider,
    CrossrefProvider,
    DataCiteProvider,
    OpenAlexProvider,
    ProviderAdapter,
)
from hummbl_bib.retractions import RetractionWatchStore
from hummbl_bib.security import (
    DEFAULT_ALLOWED_HOSTS,
    SafeHTTPClient,
    detect_identifier,
    verify_metadata_match,
)
from hummbl_bib.state import RuntimeStateStore


def _skip_space(bibtex: str, i: int) -> int:
    n = len(bibtex)
    while i < n and bibtex[i].isspace():
        i += 1
    return i


def _scan_braced_value(bibtex: str, i: int) -> int:
    """Index just past a `{...}` value starting at i; honors backslash escapes."""
    n = len(bibtex)
    depth = 1
    i += 1
    while i < n and depth > 0:
        if bibtex[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if bibtex[i] == "{":
            depth += 1
        elif bibtex[i] == "}":
            depth -= 1
        i += 1
    return i


def _scan_quoted_value(bibtex: str, i: int) -> int:
    """Index just past a `"..."` value starting at i; honors escapes and nested braces."""
    n = len(bibtex)
    depth = 0
    i += 1
    while i < n:
        if bibtex[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if bibtex[i] == "{":
            depth += 1
        elif bibtex[i] == "}" and depth > 0:
            depth -= 1
        elif bibtex[i] == '"' and depth == 0:
            return i + 1
        i += 1
    return n


def _scan_bibtex_value(bibtex: str, i: int) -> int:
    """Index just past a BibTeX field value starting at i (brace/quote aware)."""
    n = len(bibtex)
    while i < n:
        ch = bibtex[i]
        if ch == "{":
            i = _scan_braced_value(bibtex, i)
        elif ch == '"':
            i = _scan_quoted_value(bibtex, i)
        elif ch in ",})":
            break
        else:
            i += 1
    return i


def _field_value_end(bibtex: str, i: int) -> tuple[int, bool]:
    """From just after `=`, return (index past value + trailing comma, had_comma)."""
    n = len(bibtex)
    i = _skip_space(bibtex, _scan_bibtex_value(bibtex, _skip_space(bibtex, i)))
    has_comma = i < n and bibtex[i] == ","
    return i + 1 if has_comma else i, has_comma


def _removal_start(bibtex: str, field_start: int, has_trailing_comma: bool) -> int:
    start = field_start
    while start > 0 and bibtex[start - 1] in " \t":
        start -= 1
    if start > 0 and bibtex[start - 1] == "\n":
        start -= 1
        if start > 0 and bibtex[start - 1] == "\r":
            start -= 1
    if not has_trailing_comma:
        prefix = bibtex[:start].rstrip()
        if prefix.endswith(","):
            start = len(prefix) - 1
    return start


def _entry_end(bibtex: str, opener: int) -> int:
    """Index just past the BibTeX entry opened at `opener` (`{` or `(`)."""
    n = len(bibtex)
    open_ch = bibtex[opener]
    brace = 0
    paren = 0
    in_quote = False
    k = opener
    while k < n:
        ch = bibtex[k]
        if ch == "\\":
            k += 2
            continue
        if in_quote:
            if ch == '"':
                in_quote = False
        elif ch == '"':
            in_quote = True
        elif ch == "{":
            brace += 1
        elif ch == "}":
            if open_ch == "{" and brace == 1:
                return k + 1
            if brace > 0:
                brace -= 1
        elif open_ch == "(" and brace == 0:
            if ch == "(":
                paren += 1
            elif ch == ")":
                paren -= 1
                if paren == 0:
                    return k + 1
        k += 1
    return n


def _find_bibtex_field_span(bibtex: str, field_name: str) -> tuple[int, int] | None:
    """Locate the first top-level `field_name = value` span across all entries."""
    n = len(bibtex)
    target = field_name.lower()
    pos = 0
    while True:
        at = bibtex.find("@", pos)
        if at == -1:
            return None
        j = at + 1
        while j < n and bibtex[j].isalnum():
            j += 1
        entry_type = bibtex[at + 1:j].lower()
        j = _skip_space(bibtex, j)
        if j >= n or bibtex[j] not in "{(":
            pos = at + 1
            continue
        opener = j
        end = _entry_end(bibtex, opener)
        if entry_type in {"string", "preamble", "comment"}:
            pos = end
            continue

        # Entry key is bare text up to the first comma before the closer.
        k = opener + 1
        while k < n and bibtex[k] not in ",})":
            k += 1
        if k >= n or bibtex[k] != ",":
            pos = end
            continue
        i = k + 1

        while i < n:
            while i < n and (bibtex[i].isspace() or bibtex[i] == ","):
                i += 1
            if i >= n or bibtex[i] in "})":
                break

            field_start = i
            while i < n and (bibtex[i].isalnum() or bibtex[i] in "_-"):
                i += 1
            name = bibtex[field_start:i].lower()

            i = _skip_space(bibtex, i)
            if i >= n or bibtex[i] != "=":
                nxt = _scan_bibtex_value(bibtex, i)
                i = nxt if nxt > i else i + 1
                continue
            i, has_trailing_comma = _field_value_end(bibtex, i + 1)

            if name == target:
                return _removal_start(bibtex, field_start, has_trailing_comma), i
        pos = end
    return None


def _strip_bibtex_field(bibtex: str, field_name: str = "abstract") -> str:
    """Surgically remove top-level BibTeX fields while preserving all other fields."""
    span = _find_bibtex_field_span(bibtex, field_name)
    if span is None:
        return bibtex
    start, end = span
    return _strip_bibtex_field(bibtex[:start] + bibtex[end:], field_name)


_EXACT_ID_ORDER: dict[str, tuple[str, ...]] = {
    "doi": ("crossref", "datacite", "openalex"),
    "arxiv": ("arxiv", "openalex"),
}

_DISCOVERY_ORDER: tuple[str, ...] = ("openalex", "crossref", "datacite", "arxiv")


def _citation_from_cached_dict(data: dict[str, Any]) -> ResolvedCitation:
    return ResolvedCitation(
        citation_id=str(data["citation_id"]),
        resolution_status=ResolutionStatus(data["resolution_status"]),
        metadata_match=MetadataMatch(data.get("metadata_match", "unchecked")),
        doi=data.get("doi"),
        title=data.get("title"),
        authors=list(data.get("authors") or []),
        year=data.get("year"),
        venue=data.get("venue"),
        abstract=data.get("abstract"),
        tier=data.get("tier"),
        origin=str(data.get("origin", "none")),
        in_corpus=bool(data.get("in_corpus", False)),
        ephemeral=bool(data.get("ephemeral", True)),
        corpus_digest=data.get("corpus_digest"),
        retrieved_at=data.get("retrieved_at"),
        retraction_status=RetractionStatus(data.get("retraction_status", "unknown")),
        retracted=data.get("retracted"),
        retraction_reason=data.get("retraction_reason"),
        metadata_license=MetadataLicense(data.get("metadata_license", "unknown")),
        abstract_redistributable=bool(data.get("abstract_redistributable", False)),
        reliability_grade=str(data.get("reliability_grade", "ungraded")),
        l0_available=bool(data.get("l0_available", False)),
        l0_notes=list(data.get("l0_notes") or []),
        untrusted_external_text=bool(data.get("untrusted_external_text", True)),
        error=data.get("error"),
        bibtex=data.get("bibtex"),
    )


class BibliographyResolver:
    """Orchestrates L1 SQLite FTS5, offline Retraction Watch, and 4-provider L2 fallback."""

    def __init__(
        self,
        index: LocalBibliographyIndex | None = None,
        retractions: RetractionWatchStore | None = None,
        state: RuntimeStateStore | None = None,
        providers: Sequence[ProviderAdapter] | None = None,
        http_client: SafeHTTPClient | None = None,
        kill_switch_check: Callable[[], bool] | None = None,
        retraction_alert_callback: Callable[[ResolvedCitation], None] | None = None,
    ) -> None:
        self.index = index
        self.retractions = retractions
        self.state = state
        self.kill_switch_check = kill_switch_check
        self.retraction_alert_callback = retraction_alert_callback

        self._providers: dict[str, ProviderAdapter] = {}
        initial = (
            list(providers)
            if providers is not None
            else [CrossrefProvider(), DataCiteProvider(), OpenAlexProvider(), ArxivProvider()]
        )
        for p in initial:
            self._providers[p.name] = p

        allowed_hosts = set(DEFAULT_ALLOWED_HOSTS)
        for p in self._providers.values():
            allowed_hosts.update(p.allowed_hosts)
        self.http_client = http_client or SafeHTTPClient(allowed_hosts=allowed_hosts)

    def register_provider(self, adapter: ProviderAdapter) -> None:
        """Register an external ProviderAdapter plugin (and allowlist its HTTPS hosts)."""
        self._providers[adapter.name] = adapter
        self.http_client.allowed_hosts = frozenset(
            set(self.http_client.allowed_hosts) | {h.lower() for h in adapter.allowed_hosts}
        )

    def _is_kill_switch_active(self) -> bool:
        if self.kill_switch_check is None:
            return False
        try:
            return bool(self.kill_switch_check())
        except Exception:  # noqa: BLE001 - kill-switch check must fail closed on any error
            # Fail closed to local_only if kill switch check errors
            return True

    def _apply_retraction_overlay(self, citation: ResolvedCitation) -> ResolvedCitation:
        """Overlay offline Retraction Watch status onto L1 or L2 citations."""
        if self.retractions is not None and citation.doi:
            rw = self.retractions.lookup_doi(citation.doi)
            if rw.status != RetractionStatus.UNKNOWN:
                if rw.status == RetractionStatus.REINSTATED:
                    citation.retraction_status = RetractionStatus.REINSTATED
                    citation.retracted = False
                    citation.retraction_reason = rw.reason
                elif rw.status == RetractionStatus.RETRACTED:
                    citation.retraction_status = RetractionStatus.RETRACTED
                    citation.retracted = True
                    citation.retraction_reason = rw.reason or citation.retraction_reason
                elif rw.status == RetractionStatus.EXPRESSION_OF_CONCERN:
                    if citation.retraction_status != RetractionStatus.RETRACTED:
                        citation.retraction_status = RetractionStatus.EXPRESSION_OF_CONCERN
                        citation.retracted = False
                        citation.retraction_reason = rw.reason
                elif rw.status == RetractionStatus.NONE:
                    # Preserve live L2 retraction if RW snapshot hasn't caught up yet
                    if citation.retraction_status == RetractionStatus.UNKNOWN:
                        citation.retraction_status = RetractionStatus.NONE
                        citation.retracted = False

        if (
            citation.in_corpus
            and citation.retraction_status == RetractionStatus.RETRACTED
            and self.retraction_alert_callback is not None
        ):
            self.retraction_alert_callback(citation)
        return citation

    def _finalize_citation(
        self,
        citation: ResolvedCitation,
        expected_title: str | None = None,
        expected_authors: list[str] | None = None,
        include_abstract: bool = True,
        include_bibtex: bool = True,
        commercial_safe_only: bool = False,
    ) -> ResolvedCitation:
        self._apply_retraction_overlay(citation)
        citation.metadata_match = verify_metadata_match(
            citation.title,
            citation.authors,
            expected_title=expected_title,
            expected_authors=expected_authors,
        )
        if not include_abstract or (commercial_safe_only and not citation.abstract_redistributable):
            citation.abstract = None
            if citation.bibtex:
                citation.bibtex = _strip_bibtex_field(citation.bibtex, "abstract")
        if not include_bibtex:
            citation.bibtex = None
        return citation

    def _ordered_id_providers(
        self, id_type: str, commercial_safe_only: bool
    ) -> list[ProviderAdapter]:
        preferred = _EXACT_ID_ORDER.get(id_type, ())
        ordered: list[ProviderAdapter] = []
        seen: set[str] = set()
        for name in preferred:
            p = self._providers.get(name)
            if p is not None and id_type in p.supported_id_types:
                ordered.append(p)
                seen.add(name)
        for name, p in self._providers.items():
            if name not in seen and id_type in p.supported_id_types:
                ordered.append(p)
        if commercial_safe_only:
            ordered = [p for p in ordered if p.metadata_license != MetadataLicense.NON_COMMERCIAL]
        return ordered

    def _ordered_search_providers(self, commercial_safe_only: bool) -> list[ProviderAdapter]:
        ordered: list[ProviderAdapter] = []
        seen: set[str] = set()
        for name in _DISCOVERY_ORDER:
            p = self._providers.get(name)
            if p is not None:
                ordered.append(p)
                seen.add(name)
        for name, p in self._providers.items():
            if name not in seen:
                ordered.append(p)
        if commercial_safe_only:
            ordered = [p for p in ordered if p.metadata_license != MetadataLicense.NON_COMMERCIAL]
        return ordered

    def _corpus_digest(self) -> str | None:
        if self.index is None or not self.index.is_available():
            return None
        return self.index.get_meta().get("corpus_digest")

    def _record_miss_if_valid(
        self,
        citation: ResolvedCitation,
        session_id: str,
        research_brief_gap: bool,
        operator_tag: str | None,
    ) -> None:
        if self.state is None:
            return
        if not citation.doi or not citation.title or not citation.venue:
            return
        self.state.record_miss(
            normalized_key=f"doi:{citation.doi}",
            doi=citation.doi,
            title=citation.title,
            venue=citation.venue,
            year=citation.year,
            origin=citation.origin,
            session_id=session_id,
            research_brief_gap=research_brief_gap,
            operator_tag=operator_tag,
            corpus_digest=self._corpus_digest(),
        )

    def resolve(
        self,
        identifier: str,
        expected_title: str | None = None,
        expected_authors: list[str] | None = None,
        allow_fallback: bool = True,
        local_only: bool = False,
        commercial_safe_only: bool = False,
        include_abstract: bool = True,
        include_bibtex: bool = True,
        session_id: str = "default",
        research_brief_gap: bool = False,
        operator_tag: str | None = None,
    ) -> ResolvedCitation:
        """Resolve an identifier via L1 local index first, falling back to L2 on miss."""
        id_type, norm = detect_identifier(identifier)
        effective_local_only = local_only or self._is_kill_switch_active()

        # ── Step 1: L1 Canonical Local Index ─────────────────────────────────
        if self.index is not None and self.index.is_available():
            if id_type == "doi":
                hits = self.index.lookup_by_doi(
                    norm, include_bibtex=include_bibtex, include_abstract=include_abstract
                )
                if hits:
                    return self._finalize_citation(
                        hits[0],
                        expected_title=expected_title,
                        expected_authors=expected_authors,
                        include_abstract=include_abstract,
                        include_bibtex=include_bibtex,
                        commercial_safe_only=commercial_safe_only,
                    )
            elif id_type == "arxiv":
                bare = norm.split("v", 1)[0]
                hits = self.index.lookup_by_doi(
                    f"10.48550/arxiv.{bare}",
                    include_bibtex=include_bibtex,
                    include_abstract=include_abstract,
                )
                if hits:
                    return self._finalize_citation(
                        hits[0],
                        expected_title=expected_title,
                        expected_authors=expected_authors,
                        include_abstract=include_abstract,
                        include_bibtex=include_bibtex,
                        commercial_safe_only=commercial_safe_only,
                    )
            elif id_type == "bibkey":
                hit = self.index.lookup_by_bibkey(
                    norm, include_bibtex=include_bibtex, include_abstract=include_abstract
                )
                if hit is not None:
                    return self._finalize_citation(
                        hit,
                        expected_title=expected_title,
                        expected_authors=expected_authors,
                        include_abstract=include_abstract,
                        include_bibtex=include_bibtex,
                        commercial_safe_only=commercial_safe_only,
                    )

        # Never fuzzy-match opaque local BibTeX keys against L2 (research-federation.md L99)
        if id_type == "bibkey":
            return ResolvedCitation(
                citation_id=norm,
                resolution_status=ResolutionStatus.NOT_FOUND,
                origin="none",
                in_corpus=False,
                ephemeral=True,
                corpus_digest=self._corpus_digest(),
                error="bibkey_not_in_local_corpus",
            )

        if not allow_fallback or effective_local_only:
            return ResolvedCitation(
                citation_id=f"{id_type}:{norm}",
                resolution_status=ResolutionStatus.NOT_FOUND,
                doi=norm if id_type == "doi" else None,
                origin="none",
                in_corpus=False,
                ephemeral=True,
                corpus_digest=self._corpus_digest(),
                error="local_only_miss",
            )

        # ── Step 2: L2 Always-On Typed Fallback Cascade ──────────────────────
        providers = self._ordered_id_providers(id_type, commercial_safe_only=commercial_safe_only)
        if not providers:
            return ResolvedCitation(
                citation_id=f"{id_type}:{norm}",
                resolution_status=ResolutionStatus.UNAVAILABLE,
                doi=norm if id_type == "doi" else None,
                origin="none",
                in_corpus=False,
                ephemeral=True,
                error=f"no_provider_for_{id_type}",
            )

        had_unavailable = False
        had_authoritative_404 = False
        last_error: str | None = None

        for provider in providers:
            if self.state is not None and self.state.is_circuit_open(provider.name):
                had_unavailable = True
                last_error = f"{provider.name}_circuit_open"
                continue

            cache_key = f"resolve:{provider.name}:{id_type}:{norm}"

            def _do_fetch(p: ProviderAdapter = provider) -> tuple[int, Any]:
                if self.state is not None and not self.state.check_and_consume_quota(
                    p.name,
                    daily_request_limit=p.daily_request_limit,
                    daily_credit_limit=p.daily_credit_limit,
                    credits=0.0,  # Single-ID lookups are 0 credits on OpenAlex
                ):
                    return (429, {"error": f"{p.name}_quota_exceeded"})
                try:
                    res = p.resolve_id(id_type, norm, self.http_client)
                    if res.http_status == 200 and res.citation is not None:
                        return (200, res.citation.to_dict(include_bibtex=True))
                    return (res.http_status, {"error": res.error or f"http_{res.http_status}"})
                except Exception as exc:  # noqa: BLE001 - any provider failure maps to 503
                    return (503, {"error": str(exc)})

            if self.state is not None:
                status, payload, _ = self.state.single_flight_fetch(cache_key, _do_fetch)
            else:
                status, payload = _do_fetch()

            if status == 200 and isinstance(payload, dict) and "citation_id" in payload:
                if self.state is not None:
                    self.state.record_provider_success(provider.name)
                citation = _citation_from_cached_dict(payload)
                self._record_miss_if_valid(
                    citation,
                    session_id=session_id,
                    research_brief_gap=research_brief_gap,
                    operator_tag=operator_tag,
                )
                return self._finalize_citation(
                    citation,
                    expected_title=expected_title,
                    expected_authors=expected_authors,
                    include_abstract=include_abstract,
                    include_bibtex=include_bibtex,
                    commercial_safe_only=commercial_safe_only,
                )

            if status == 404:
                had_authoritative_404 = True
                if self.state is not None:
                    self.state.record_provider_success(provider.name)
                continue

            # 429 / 5xx / timeout / parse error -> mark unavailable & record failure
            had_unavailable = True
            err_msg = (
                str(payload.get("error"))
                if isinstance(payload, dict) and payload.get("error")
                else f"{provider.name}_http_{status}"
            )
            last_error = err_msg
            if self.state is not None:
                self.state.record_provider_failure(provider.name, err_msg)

        # Tri-state distinction: if any provider was unavailable and we didn't get full 404 certainty
        if had_unavailable:
            return ResolvedCitation(
                citation_id=f"{id_type}:{norm}",
                resolution_status=ResolutionStatus.UNAVAILABLE,
                doi=norm if id_type == "doi" else None,
                origin="none",
                in_corpus=False,
                ephemeral=True,
                retraction_status=RetractionStatus.UNKNOWN,
                retracted=None,
                error=last_error or "l2_providers_unavailable",
            )

        return ResolvedCitation(
            citation_id=f"{id_type}:{norm}",
            resolution_status=ResolutionStatus.NOT_FOUND if had_authoritative_404 else ResolutionStatus.UNAVAILABLE,
            doi=norm if id_type == "doi" else None,
            origin="none",
            in_corpus=False,
            ephemeral=True,
            retraction_status=RetractionStatus.NONE if had_authoritative_404 else RetractionStatus.UNKNOWN,
            retracted=False if had_authoritative_404 else None,
            error="not_found_across_providers",
        )

    def search(
        self,
        query: str,
        tier: str | None = None,
        limit: int = 10,
        allow_fallback: bool = True,
        local_only: bool = False,
        commercial_safe_only: bool = False,
        include_abstract: bool = True,
        include_bibtex: bool = False,
        session_id: str = "default",
        operator_tag: str | None = None,
    ) -> list[ResolvedCitation]:
        """Search L1 local FTS5 first, supplementing from L2 discovery cascade if needed."""
        results: list[ResolvedCitation] = []
        seen_dois: set[str] = set()
        seen_titles: set[str] = set()

        def _add_unique(cit: ResolvedCitation) -> None:
            if cit.doi and cit.doi in seen_dois:
                return
            t_key = (cit.title or "").strip().lower()
            if not cit.doi and t_key and t_key in seen_titles:
                return
            if cit.doi:
                seen_dois.add(cit.doi)
            if t_key:
                seen_titles.add(t_key)
            results.append(cit)

        if self.index is not None and self.index.is_available():
            local_hits = self.index.search(
                query,
                tier=tier,
                limit=limit,
                include_bibtex=include_bibtex,
                include_abstract=include_abstract,
            )
            for hit in local_hits:
                _add_unique(
                    self._finalize_citation(
                        hit,
                        include_abstract=include_abstract,
                        include_bibtex=include_bibtex,
                        commercial_safe_only=commercial_safe_only,
                    )
                )

        effective_local_only = local_only or self._is_kill_switch_active()
        if len(results) >= limit or not allow_fallback or effective_local_only:
            return results[:limit]

        # L2 Discovery Fallback Cascade
        remaining = limit - len(results)
        for provider in self._ordered_search_providers(commercial_safe_only=commercial_safe_only):
            if remaining <= 0:
                break
            if self.state is not None and self.state.is_circuit_open(provider.name):
                continue
            search_credits = 0.001 if provider.name == "openalex" else 0.0
            cache_key = f"search:{provider.name}:{remaining}:{query.strip().lower()}"

            def _do_search(p: ProviderAdapter = provider, req_limit: int = remaining, credits: float = search_credits) -> tuple[int, Any]:
                if self.state is not None and not self.state.check_and_consume_quota(
                    p.name,
                    daily_request_limit=p.daily_request_limit,
                    daily_credit_limit=p.daily_credit_limit,
                    credits=credits,
                ):
                    return (429, {"error": f"{p.name}_quota_exceeded"})
                try:
                    res = p.search(query, req_limit, self.http_client)
                    if res.http_status == 200:
                        return (200, [c.to_dict(include_bibtex=True) for c in res.citations])
                    return (res.http_status, {"error": res.error or f"http_{res.http_status}"})
                except Exception as exc:  # noqa: BLE001 - any provider failure maps to 503
                    return (503, {"error": str(exc)})

            if self.state is not None:
                status, payload, _ = self.state.single_flight_fetch(
                    cache_key, _do_search, ok_ttl=86400.0
                )
            else:
                status, payload = _do_search()

            if status == 200 and isinstance(payload, list):
                if self.state is not None:
                    self.state.record_provider_success(provider.name)
                for item in payload:
                    if not isinstance(item, dict) or "citation_id" not in item:
                        continue
                    cit = _citation_from_cached_dict(item)
                    self._record_miss_if_valid(
                        cit,
                        session_id=session_id,
                        research_brief_gap=False,
                        operator_tag=operator_tag,
                    )
                    self._finalize_citation(
                        cit,
                        include_abstract=include_abstract,
                        include_bibtex=include_bibtex,
                        commercial_safe_only=commercial_safe_only,
                    )
                    _add_unique(cit)
                    if len(results) >= limit:
                        break
                remaining = limit - len(results)
            else:
                err_msg = (
                    str(payload.get("error"))
                    if isinstance(payload, dict) and payload.get("error")
                    else f"{provider.name}_http_{status}"
                )
                if self.state is not None:
                    self.state.record_provider_failure(provider.name, err_msg)

        return results[:limit]

    def verify_batch(
        self,
        items: Iterable[dict[str, Any]],
        allow_fallback: bool = True,
        local_only: bool = False,
        commercial_safe_only: bool = False,
        include_abstract: bool = False,
        include_bibtex: bool = False,
        session_id: str = "default",
    ) -> list[ResolvedCitation]:
        """Batch citation verification defaulting include_abstract=False against prompt injection."""
        out: list[ResolvedCitation] = []
        for item in items:
            identifier = str(item.get("identifier") or item.get("doi") or item.get("bibkey") or "").strip()
            if not identifier:
                continue
            out.append(
                self.resolve(
                    identifier=identifier,
                    expected_title=item.get("expected_title") or item.get("title"),
                    expected_authors=item.get("expected_authors") or item.get("authors"),
                    allow_fallback=allow_fallback,
                    local_only=local_only,
                    commercial_safe_only=commercial_safe_only,
                    include_abstract=include_abstract,
                    include_bibtex=include_bibtex,
                    session_id=session_id,
                    research_brief_gap=bool(item.get("research_brief_gap", False)),
                    operator_tag=item.get("operator_tag"),
                )
            )
        return out
