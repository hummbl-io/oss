"""Core data models for hummbl-bib (resolved_citation.v0.1 and retrieval_miss_receipt.v0.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class ResolutionStatus(StrEnum):
    """Tri-state epistemic resolution status."""

    VERIFIED = "VERIFIED"
    NOT_FOUND = "NOT_FOUND"
    UNAVAILABLE = "UNAVAILABLE"


class MetadataMatch(StrEnum):
    """Cross-verification status against caller-supplied title/author expectations."""

    EXACT = "exact"
    PARTIAL = "partial"
    MISMATCH = "mismatch"
    UNCHECKED = "unchecked"


class RetractionStatus(StrEnum):
    """Deterministic retraction state derived from Retraction Watch and live flags."""

    RETRACTED = "retracted"
    EXPRESSION_OF_CONCERN = "expression_of_concern"
    REINSTATED = "reinstated"
    NONE = "none"
    UNKNOWN = "unknown"


class MetadataLicense(StrEnum):
    """Provider metadata license classification (orthogonal to abstract copyright)."""

    CC0 = "cc0"
    CC_BY = "cc_by"
    NON_COMMERCIAL = "non_commercial"
    CUSTOM_TOS = "custom_tos"
    UNKNOWN = "unknown"


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with Z suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(slots=True)
class BibEntry:
    """Parsed BibTeX entry with lossless file-slice byte offsets."""

    bibkey: str
    entry_type: str
    fields: dict[str, str]
    shard_path: str = ""
    tier: str = ""
    byte_offset: int = 0
    byte_len: int = 0

    @property
    def title(self) -> str:
        return self.fields.get("title", "")

    @property
    def author(self) -> str:
        return self.fields.get("author", "")

    @property
    def year(self) -> int | None:
        raw = self.fields.get("year", "").strip()
        if not raw:
            return None
        digits = "".join(ch for ch in raw if ch.isdigit())
        if len(digits) >= 4:
            try:
                return int(digits[:4])
            except ValueError:
                return None
        return None

    @property
    def venue(self) -> str:
        for key in ("journal", "booktitle", "publisher", "institution", "school", "howpublished"):
            val = self.fields.get(key, "").strip()
            if val:
                return val
        return ""

    @property
    def abstract(self) -> str:
        return self.fields.get("abstract", "")

    @property
    def keywords(self) -> str:
        return self.fields.get("keywords", "")

    @property
    def doi(self) -> str:
        return self.fields.get("doi", "")


@dataclass(slots=True)
class ResolvedCitation:
    """Canonical normalized citation matching bibliography/resolved_citation.v0.1.schema.json."""

    citation_id: str
    resolution_status: ResolutionStatus
    metadata_match: MetadataMatch = MetadataMatch.UNCHECKED
    doi: str | None = None
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    tier: str | None = None
    origin: str = "none"
    in_corpus: bool = False
    ephemeral: bool = True
    corpus_digest: str | None = None
    retrieved_at: str | None = None
    retraction_status: RetractionStatus = RetractionStatus.UNKNOWN
    retracted: bool | None = None
    retraction_reason: str | None = None
    metadata_license: MetadataLicense = MetadataLicense.UNKNOWN
    abstract_redistributable: bool = False
    reliability_grade: str = "ungraded"
    l0_available: bool = False
    l0_notes: list[str] = field(default_factory=list)
    untrusted_external_text: bool = False
    error: str | None = None
    bibtex: str | None = None

    def to_dict(self, include_bibtex: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "citation_id": self.citation_id,
            "resolution_status": self.resolution_status.value,
            "metadata_match": self.metadata_match.value,
            "doi": self.doi,
            "title": self.title,
            "authors": list(self.authors),
            "year": self.year,
            "venue": self.venue,
            "abstract": self.abstract,
            "tier": self.tier,
            "origin": self.origin,
            "in_corpus": self.in_corpus,
            "ephemeral": self.ephemeral,
            "corpus_digest": self.corpus_digest,
            "retrieved_at": self.retrieved_at,
            "retraction_status": self.retraction_status.value,
            "retracted": self.retracted,
            "retraction_reason": self.retraction_reason,
            "metadata_license": self.metadata_license.value,
            "abstract_redistributable": self.abstract_redistributable,
            "reliability_grade": self.reliability_grade,
            "l0_available": self.l0_available,
            "l0_notes": list(self.l0_notes),
            "untrusted_external_text": self.untrusted_external_text,
            "error": self.error,
        }
        if include_bibtex and self.bibtex is not None:
            payload["bibtex"] = self.bibtex
        return payload


@dataclass(slots=True)
class RetrievalMissReceipt:
    """Abstract-free staging record matching bibliography/retrieval_miss_receipt.v0.1.schema.json."""

    normalized_key: str
    doi: str | None
    title: str | None
    venue: str | None
    year: int | None
    origin: str
    hit_count: int
    distinct_sessions: int
    research_brief_gap: bool
    operator_tag: str | None
    last_corpus_digest: str | None
    first_seen_at: str
    last_seen_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "normalized_key": self.normalized_key,
            "doi": self.doi,
            "title": self.title,
            "venue": self.venue,
            "year": self.year,
            "origin": self.origin,
            "hit_count": self.hit_count,
            "distinct_sessions": self.distinct_sessions,
            "research_brief_gap": self.research_brief_gap,
            "operator_tag": self.operator_tag,
            "last_corpus_digest": self.last_corpus_digest,
            "first_seen_at": self.first_seen_at,
            "last_seen_at": self.last_seen_at,
        }
