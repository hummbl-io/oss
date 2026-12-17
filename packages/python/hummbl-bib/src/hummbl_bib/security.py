"""Security guardrails, identifier normalization, metadata matching, and safe HTTP transport."""

from __future__ import annotations

import ipaddress
import re
import socket
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from hummbl_bib.models import MetadataMatch

# Crossref/SICI-compatible DOI regex (permits <>[]+'$ seen in real DOIs like Lorenz 1963)
# Rejects whitespace, control chars, and non-ASCII. Path traversal (`..`) rejected separately.
DOI_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:<>\[\]+'$A-Za-z0-9]+$")
ARXIV_NEW_RE = re.compile(r"^\d{4}\.\d{4,5}(?:v\d+)?$")
ARXIV_OLD_RE = re.compile(r"^[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?$")
PMID_RE = re.compile(r"^\d{1,10}$")

DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)\s*", re.IGNORECASE)
_DOI_WEB_SUFFIX_RE = re.compile(r"/full/?$", re.IGNORECASE)
ARXIV_PREFIX_RE = re.compile(
    r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:)\s*", re.IGNORECASE
)
PMID_PREFIX_RE = re.compile(r"^(?:pmid:|pubmed:)\s*", re.IGNORECASE)

def _is_bidi_or_invisible(ch: str) -> bool:
    """Return True for bidi overrides, directional isolates, zero-width chars, BOM, tags, or variation selectors."""
    cp = ord(ch)
    return (
        0x200B <= cp <= 0x200F
        or 0x202A <= cp <= 0x202E
        or 0x2060 <= cp <= 0x2069
        or cp == 0xFEFF
        or 0xFE00 <= cp <= 0xFE0F
        or 0xE0000 <= cp <= 0xE007F
        or 0xE0100 <= cp <= 0xE01EF
    )


def _strip_bidi_and_invisible(text: str) -> str:
    """Strip bidi, zero-width, tag, and variation-selector codepoints without regex astral ranges."""
    return "".join(ch for ch in text if not _is_bidi_or_invisible(ch))
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_WHITESPACE_RE = re.compile(r"\s+")

DEFAULT_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "api.crossref.org",
        "api.openalex.org",
        "api.datacite.org",
        "export.arxiv.org",
        "gitlab.com",
    }
)

FIELD_MAX_LENGTHS: dict[str, int] = {
    "title": 500,
    "author": 200,
    "venue": 300,
    "retraction_reason": 400,
    "abstract": 4000,
    "note": 1000,
}

_STOP_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "using",
        "via",
        "with",
    }
)


class SecurityError(ValueError):
    """Raised when an input or outbound HTTP target violates security policy."""


def _is_strict_ascii(value: str) -> bool:
    return all(ord(ch) < 128 for ch in value)


def normalize_doi(raw: str | None) -> str | None:
    """Canonicalize and validate a DOI. Returns lowercase bare DOI or None if invalid."""
    if not raw or not isinstance(raw, str):
        return None
    text = unicodedata.normalize("NFKC", raw).strip()
    if not text:
        return None
    text = DOI_PREFIX_RE.sub("", text).strip()
    # Decode percent-encoding once if present (rejecting control/non-ASCII after decode)
    if "%" in text:
        text = urllib.parse.unquote(text).strip()
    if not text or not _is_strict_ascii(text):
        return None
    if any(seg == ".." for seg in text.split("/")):
        return None
    while text.count("/") >= 2 and _DOI_WEB_SUFFIX_RE.search(text):
        text = _DOI_WEB_SUFFIX_RE.sub("", text)
    if not DOI_RE.match(text):
        return None
    return text.lower()


def normalize_arxiv_id(raw: str | None) -> str | None:
    """Canonicalize and validate an arXiv identifier. Returns bare ID or None if invalid."""
    if not raw or not isinstance(raw, str):
        return None
    text = unicodedata.normalize("NFKC", raw).strip()
    if not text:
        return None
    text = ARXIV_PREFIX_RE.sub("", text).strip()
    if text.lower().endswith(".pdf"):
        text = text[:-4]
    if not text or not _is_strict_ascii(text):
        return None
    if any(seg == ".." for seg in text.split("/")):
        return None
    if ARXIV_NEW_RE.match(text) or ARXIV_OLD_RE.match(text):
        return text
    return None


def normalize_pmid(raw: str | None) -> str | None:
    """Canonicalize and validate a PubMed ID."""
    if not raw or not isinstance(raw, str):
        return None
    text = unicodedata.normalize("NFKC", raw).strip()
    text = PMID_PREFIX_RE.sub("", text).strip()
    if not text or not _is_strict_ascii(text):
        return None
    return text if PMID_RE.match(text) else None


def detect_identifier(raw: str) -> tuple[str, str]:
    """Classify an input string into (id_type, normalized_value)."""
    cleaned = raw.strip()
    if cleaned.lower().startswith(("doi:", "http://doi.org/", "https://doi.org/", "http://dx.doi.org/", "https://dx.doi.org/")) or cleaned.startswith("10."):
        doi = normalize_doi(cleaned)
        if doi:
            return ("doi", doi)
    if cleaned.lower().startswith(("arxiv:", "http://arxiv.org/", "https://arxiv.org/")):
        arxiv = normalize_arxiv_id(cleaned)
        if arxiv:
            return ("arxiv", arxiv)
    if cleaned.lower().startswith(("pmid:", "pubmed:")):
        pmid = normalize_pmid(cleaned)
        if pmid:
            return ("pmid", pmid)
    arxiv = normalize_arxiv_id(cleaned)
    if arxiv:
        return ("arxiv", arxiv)
    doi = normalize_doi(cleaned)
    if doi:
        return ("doi", doi)
    return ("bibkey", cleaned)


def quote_path_segment(value: str) -> str:
    """Percent-encode an identifier safely for URL path insertion (rejects traversal)."""
    if not _is_strict_ascii(value) or any(seg == ".." for seg in value.split("/")):
        raise SecurityError(f"Unsafe URL path identifier: {value!r}")
    return urllib.parse.quote(value, safe="")


def sanitize_external_text(text: str | None, field_kind: str = "title") -> str | None:
    """Scrub control/bidi characters and cap length on untrusted external text."""
    if text is None:
        return None
    max_len = FIELD_MAX_LENGTHS.get(field_kind, 500)
    cleaned = unicodedata.normalize("NFKC", str(text))
    cleaned = _strip_bidi_and_invisible(cleaned)
    cleaned = _CONTROL_RE.sub(" ", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def sanitize_external_authors(authors: Iterable[str], max_authors: int = 50) -> list[str]:
    """Sanitize and cap an author list from an external provider."""
    result: list[str] = []
    for author in authors:
        if len(result) >= max_authors:
            break
        cleaned = sanitize_external_text(author, "author")
        if cleaned:
            result.append(cleaned)
    return result


def sanitize_fts5_query(raw_query: str, max_tokens: int = 24, max_chars: int = 512) -> str:
    """Build a safe SQLite FTS5 MATCH expression preserving balanced phrase quotes.

    Uses implicit AND over safely quoted tokens/phrases and strips FTS5 boolean/column
    operators so raw user or LLM text cannot trigger syntax errors or DoS.
    """
    if not raw_query or not raw_query.strip():
        return ""
    text = unicodedata.normalize("NFKC", raw_query)
    text = _strip_bidi_and_invisible(text)
    text = _CONTROL_RE.sub(" ", text).strip()
    if len(text) > max_chars:
        text = text[:max_chars]

    parts: list[str] = []
    # Extract balanced double-quoted phrases first; quote remaining alphanumeric tokens
    token_re = re.compile(r'"([^"]{1,200})"|([A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*)')
    for match in token_re.finditer(text):
        phrase, bare = match.group(1), match.group(2)
        if phrase is not None:
            inner = _WHITESPACE_RE.sub(" ", phrase).strip()
            if inner:
                escaped = inner.replace('"', '""')
                parts.append(f'"{escaped}"')
        elif bare is not None:
            # Skip standalone FTS5 boolean keywords when unquoted
            if bare.upper() in {"AND", "OR", "NOT", "NEAR"}:
                continue
            escaped = bare.replace('"', '""')
            parts.append(f'"{escaped}"')
        if len(parts) >= max_tokens:
            break

    return " ".join(parts)


def _content_tokens(text: str) -> set[str]:
    norm = unicodedata.normalize("NFKC", text).lower()
    words = re.findall(r"[^\W_]+", norm, flags=re.UNICODE)
    return {w for w in words if (len(w) > 1 or ord(w[0]) > 127) and w not in _STOP_WORDS}


def _extract_surname(author: str) -> str:
    cleaned = unicodedata.normalize("NFKC", author).strip().lower()
    if not cleaned:
        return ""
    if "," in cleaned:
        surname = cleaned.split(",", 1)[0].strip()
    else:
        tokens = [t for t in re.split(r"\s+", cleaned) if t]
        surname = tokens[-1] if tokens else ""
    return re.sub(r"[\W_]+", "", surname, flags=re.UNICODE)


def verify_metadata_match(
    actual_title: str | None,
    actual_authors: list[str],
    expected_title: str | None = None,
    expected_authors: list[str] | None = None,
) -> MetadataMatch:
    """Cross-verify resolved metadata against caller-supplied title/author expectations."""
    if not expected_title and not expected_authors:
        return MetadataMatch.UNCHECKED

    title_score: float | None = None
    if expected_title:
        exp_tokens = _content_tokens(expected_title)
        act_tokens = _content_tokens(actual_title or "")
        if not exp_tokens or not act_tokens:
            title_score = 0.0
        else:
            inter = len(exp_tokens & act_tokens)
            union = len(exp_tokens | act_tokens)
            title_score = inter / union if union else 0.0

    author_score: float | None = None
    if expected_authors:
        exp_surnames = {_extract_surname(a) for a in expected_authors} - {""}
        act_surnames = {_extract_surname(a) for a in actual_authors} - {""}
        if not exp_surnames or not act_surnames:
            author_score = 0.0
        else:
            author_score = len(exp_surnames & act_surnames) / len(exp_surnames)

    if title_score is not None and title_score < 0.25:
        return MetadataMatch.MISMATCH
    if author_score is not None and author_score == 0.0:
        return MetadataMatch.MISMATCH

    if (title_score is None or title_score >= 0.75) and (
        author_score is None or author_score >= 0.5
    ):
        return MetadataMatch.EXACT
    return MetadataMatch.PARTIAL


def _validate_host_and_ips(
    url: str,
    allowed_hosts: frozenset[str],
    resolver: Callable[[str], list[str]] | None = None,
) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise SecurityError(f"Only HTTPS URLs are permitted, got scheme {parsed.scheme!r}")
    host = (parsed.hostname or "").lower()
    if not host or host not in allowed_hosts:
        raise SecurityError(f"Host {host!r} is not in HTTPS allowlist")

    if resolver is not None:
        ips = resolver(host)
    else:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise SecurityError(f"DNS resolution failed for {host!r}: {exc}") from exc
        ips = [info[4][0] for info in infos]

    if not ips:
        raise SecurityError(f"No IP addresses resolved for {host!r}")

    for raw_ip in ips:
        ip_obj = ipaddress.ip_address(raw_ip)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise SecurityError(f"Blocked non-public IP {raw_ip} resolved for host {host!r}")


class _AllowlistedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Enforces HTTPS host allowlist and public-IP DNS check on every redirect hop."""

    def __init__(
        self,
        allowed_hosts: frozenset[str],
        dns_resolver: Callable[[str], list[str]] | None = None,
        max_redirects: int = 3,
    ) -> None:
        super().__init__()
        self._allowed_hosts = allowed_hosts
        self._dns_resolver = dns_resolver
        self._max_redirects = max_redirects

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        hops = getattr(req, "_hummbl_redirect_hops", 0) + 1
        if hops > self._max_redirects:
            raise SecurityError(f"Exceeded max redirects ({self._max_redirects})")
        _validate_host_and_ips(newurl, self._allowed_hosts, self._dns_resolver)
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None:
            new_req._hummbl_redirect_hops = hops
        return new_req


@dataclass(slots=True)
class HTTPResponse:
    """Bounded HTTP response from SafeHTTPClient."""

    status: int
    body: bytes
    headers: dict[str, str]


class SafeHTTPClient:
    """Stdlib HTTPS client with ProxyHandler({}), host allowlist, and hop-by-hop IP guard."""

    def __init__(
        self,
        allowed_hosts: Iterable[str] = DEFAULT_ALLOWED_HOSTS,
        timeout: float = 15.0,
        max_bytes: int = 20 * 1024 * 1024,
        user_agent: str = "hummbl-bib/0.1.0 (https://github.com/hummbl-io/oss)",
        dns_resolver: Callable[[str], list[str]] | None = None,
        transport: Callable[[str, dict[str, str], float, int], HTTPResponse] | None = None,
    ) -> None:
        self.allowed_hosts: frozenset[str] = frozenset(h.lower() for h in allowed_hosts)
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.user_agent = user_agent
        self._dns_resolver = dns_resolver
        self._transport = transport

    def get(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        max_bytes: int | None = None,
    ) -> HTTPResponse:
        _validate_host_and_ips(url, self.allowed_hosts, self._dns_resolver)
        req_headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        eff_timeout = timeout if timeout is not None else self.timeout
        eff_max_bytes = max_bytes if max_bytes is not None else self.max_bytes

        if self._transport is not None:
            return self._transport(url, req_headers, eff_timeout, eff_max_bytes)

        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _AllowlistedRedirectHandler(self.allowed_hosts, self._dns_resolver),
        )
        req = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with opener.open(req, timeout=eff_timeout) as resp:
                data = resp.read(eff_max_bytes + 1)
                if len(data) > eff_max_bytes:
                    raise SecurityError(
                        f"Response from {url} exceeded max_bytes={eff_max_bytes}"
                    )
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return HTTPResponse(status=resp.status, body=data, headers=resp_headers)
        except urllib.error.HTTPError as exc:
            body = exc.read(min(eff_max_bytes, 65536)) if exc.fp is not None else b""
            resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
            return HTTPResponse(status=exc.code, body=body, headers=resp_headers)
