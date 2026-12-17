"""hummbl-bib — Local-first federated epistemic bibliography resolver (zero third-party runtime deps)."""

from hummbl_bib.bibtex import (
    parse_bib_entries_from_bytes,
    parse_bib_entries_from_file,
    recover_raw_bibtex,
    synthesize_bibtex,
)
from hummbl_bib.index import IndexBuildReport, LocalBibliographyIndex
from hummbl_bib.models import (
    BibEntry,
    MetadataLicense,
    MetadataMatch,
    ResolutionStatus,
    ResolvedCitation,
    RetractionStatus,
    RetrievalMissReceipt,
)
from hummbl_bib.providers import (
    ArxivProvider,
    CrossrefProvider,
    DataCiteProvider,
    OpenAlexProvider,
    ProviderAdapter,
    ProviderFetchResult,
    ProviderSearchResult,
)
from hummbl_bib.resolver import BibliographyResolver
from hummbl_bib.retractions import (
    RetractionLookupResult,
    RetractionSyncReport,
    RetractionWatchStore,
)
from hummbl_bib.security import (
    SafeHTTPClient,
    SecurityError,
    detect_identifier,
    normalize_arxiv_id,
    normalize_doi,
    sanitize_external_text,
    sanitize_fts5_query,
    verify_metadata_match,
)
from hummbl_bib.state import RuntimeStateStore

__version__ = "0.1.0"

__all__ = [
    "ArxivProvider",
    "BibEntry",
    "BibliographyResolver",
    "CrossrefProvider",
    "DataCiteProvider",
    "IndexBuildReport",
    "LocalBibliographyIndex",
    "MetadataLicense",
    "MetadataMatch",
    "OpenAlexProvider",
    "ProviderAdapter",
    "ProviderFetchResult",
    "ProviderSearchResult",
    "ResolutionStatus",
    "ResolvedCitation",
    "RetractionLookupResult",
    "RetractionStatus",
    "RetractionSyncReport",
    "RetractionWatchStore",
    "RetrievalMissReceipt",
    "RuntimeStateStore",
    "SafeHTTPClient",
    "SecurityError",
    "__version__",
    "detect_identifier",
    "normalize_arxiv_id",
    "normalize_doi",
    "parse_bib_entries_from_bytes",
    "parse_bib_entries_from_file",
    "recover_raw_bibtex",
    "sanitize_external_text",
    "sanitize_fts5_query",
    "synthesize_bibtex",
    "verify_metadata_match",
]
