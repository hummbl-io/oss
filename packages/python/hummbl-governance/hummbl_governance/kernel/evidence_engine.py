# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""Evidence Engine — K5 invariant enforcement.

Every claim in a receipt is graded using the MTSMU evidence rubric
or marked SPECULATIVE. All-C claims are rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class EvidenceGrade:
    """MTSMU evidence grade per dimension."""

    credibility: str = "C"  # A, B, C
    recency: str = "C"
    methodology: str = "C"
    reproducibility: str = "C"
    relevance: str = "C"

    def average(self) -> str:
        """Compute overall grade from dimensions."""
        scores = {"A": 3, "B": 2, "C": 1}
        total = sum(
            scores.get(getattr(self, dim), 1)
            for dim in ["credibility", "recency", "methodology", "reproducibility", "relevance"]
        )
        avg = total / 5
        if avg >= 2.5:
            return "A"
        if avg >= 1.5:
            return "B"
        return "C"

    def is_acceptable(self) -> bool:
        """Check if grade is acceptable (valid A/B/C dimensions and not all C)."""
        dims = (
            self.credibility,
            self.recency,
            self.methodology,
            self.reproducibility,
            self.relevance,
        )
        if any(not isinstance(val, str) or val not in {"A", "B", "C"} for val in dims):
            return False
        return any(val in {"A", "B"} for val in dims)


class EvidenceEngine:
    """Engine for grading evidence quality using MTSMU rubric."""

    # Primary verifiable source prefixes / institutional domains eligible for
    # Grade A credibility when paired with non-empty methodology.
    _PRIMARY_PREFIXES = ("doi:", "arxiv:", "sha256:", "commit:", "receipt:", "pypi:")
    _PRIMARY_DOMAINS = (
        "https://doi.org/",
        "https://arxiv.org/",
        "https://nist.gov/",
        "https://www.nist.gov/",
        "https://nvlpubs.nist.gov/",
    )

    def _is_primary_source(self, src: str) -> bool:
        if not isinstance(src, str):
            return False
        s = src.strip().lower()
        for p in self._PRIMARY_PREFIXES:
            if s.startswith(p):
                payload = s[len(p):]
                if payload and not any(ch.isspace() for ch in payload) and any(ch.isalnum() for ch in payload):
                    return True
        for d in self._PRIMARY_DOMAINS:
            if s.startswith(d):
                path = s[len(d):].strip("/")
                if path and ".." not in path and not any(ch.isspace() for ch in path) and any(ch.isalnum() for ch in path):
                    return True
        if s.startswith("https://github.com/") and "/commit/" in s:
            commit_part = s.split("/commit/", 1)[1].strip("/")
            if commit_part and all(ch in "0123456789abcdef" for ch in commit_part) and len(commit_part) >= 7:
                return True
        return False

    def grade(
        self,
        claim: str,
        sources: list[str],
        methodology: str = "",
    ) -> EvidenceGrade:
        """Grade a claim using the MTSMU evidence rubric.

        Closes hummbl-io/oss#517 Finding 3:
        - Arbitrary URLs containing keywords like 'experiment' no longer receive
          Grade A credibility; Grade A requires a well-formed primary source
          identifier paired with non-empty methodology (verifies identifier
          syntax, not live external URL or registry resolution).
        - Empty or unsourced claims default to relevance='C', making all-C
          rejection reachable and active.
        """
        if isinstance(sources, (list, tuple, set, frozenset)):
            nonempty_sources = [s.strip() for s in sources if isinstance(s, str) and s.strip()]
        else:
            nonempty_sources = []
        clean_claim = claim.strip() if isinstance(claim, str) else ""
        clean_methodology = methodology.strip() if isinstance(methodology, str) else ""

        # Credibility
        credibility = "C"
        if any(src.startswith("http") or "/" in src or ":" in src for src in nonempty_sources):
            credibility = "B"  # Has path, URL, or structured identifier
        if clean_methodology and any(self._is_primary_source(src) for src in nonempty_sources):
            credibility = "A"  # Verifiable primary source + stated methodology

        # Recency (simplified: no date info = C)
        recency = "C"

        # Methodology
        meth_score = "C"
        if clean_methodology:
            lower_meth = clean_methodology.lower()
            if "reproducible" in lower_meth or "monte carlo" in lower_meth:
                meth_score = "A"
            elif "test" in lower_meth or "review" in lower_meth:
                meth_score = "B"
        methodology_grade = meth_score

        # Reproducibility
        repro = "C"
        if "reproducible" in clean_methodology.lower() or "open source" in clean_methodology.lower():
            repro = "A"
        elif nonempty_sources:
            repro = "B"

        # Relevance (fail-closed default: C when empty or completely unsourced)
        relevance = "C"
        if clean_claim and (nonempty_sources or clean_methodology):
            relevance = "A" if (len(clean_claim) > 20 and nonempty_sources) else "B"

        return EvidenceGrade(
            credibility=credibility,
            recency=recency,
            methodology=methodology_grade,
            reproducibility=repro,
            relevance=relevance,
        )

    def canonicalize(self, claim: str) -> str:
        """Generate a canonical ID for a claim.

        Used to deduplicate and track claims across receipts.
        """
        import hashlib
        return hashlib.sha256(claim.lower().strip().encode()).hexdigest()[:16]

    def grade_receipt_claims(self, payload: Any) -> str:
        """Grade a receipt by its weakest claim.

        Returns "A", "B" or "C", or "UNGRADED" when there are no claims to
        grade. A claim that cannot be read is graded "C".
        """
        claims = payload.get("claims") if isinstance(payload, dict) else None
        if not claims:
            return "UNGRADED"
        if not isinstance(claims, list):
            return "C"
        return max(
            self.grade(
                claim["text"], claim.get("sources", []), claim.get("methodology", "")
            ).average()
            if isinstance(claim, dict) and isinstance(claim.get("text"), str) and claim["text"].strip()
            else "C"
            for claim in claims
        )

    def validate_receipt_claims(self, payload: dict[str, Any]) -> tuple[bool, list[str]]:
        """Validate all claims in a receipt payload.

        Returns (acceptable, [reasons]).
        """
        reasons: list[str] = []
        if not isinstance(payload, dict):
            return False, ["Receipt payload must be a dict"]

        claims = payload.get("claims", [])
        if claims is None or claims == []:
            # No explicit claims = acceptable (payload may be raw data)
            return True, reasons
        if not isinstance(claims, list):
            return False, ["Receipt 'claims' field must be a list"]

        for claim in claims:
            if not isinstance(claim, dict):
                reasons.append("Claim entry must be a dict")
                continue
            raw_text = claim.get("text", "")
            grade = self.grade(
                raw_text,
                claim.get("sources", []),
                claim.get("methodology", ""),
            )
            if not grade.is_acceptable():
                preview = raw_text[:50] if isinstance(raw_text, str) else repr(raw_text)[:50]
                reasons.append(
                    f"Claim '{preview}...' has unacceptable evidence grade (all C)"
                )

        return len(reasons) == 0, reasons
