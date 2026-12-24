# Copyright 2024-2026 Reuben Bowlby
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Epistemic Graph Gate — Ontology/Knowledge-Graph-consuming runtime guardrail.

Bridges the ontology/knowledge-graph layer (e.g., ``hummbl-cognition`` CLP v1.1
SQLite index or AXIS Epistemic Objects) into runtime governance enforcement.

Enforces fail-closed admission rules over typed epistemic nodes and
provenance-bearing relations:
- Rejects unknown nodes (fail-closed)
- Enforces bi-temporal validity windows (``valid_from`` / ``valid_until`` vs ``as_of``)
- Enforces minimum confidence threshold
- Requires grounded provenance on every evaluated relation (when ``require_edge_provenance=True``)
- Blocks superseded claims (active ``SUPERSEDES`` edge <= ``as_of``)
- Escalates (or denies) contested claims (active ``CONTESTS`` edge <= ``as_of``)

Stdlib-only. Zero third-party runtime dependencies.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Iterable, Sequence


class RelationKind(str, Enum):
    """Typed epistemic relation kinds aligned with CLP v1.1 and AXIS Epistemic Objects."""

    SUPPORTS = "supports"
    CONTESTS = "contests"
    SUPERSEDES = "supersedes"
    DERIVES_FROM = "derives_from"
    DEPENDS_ON = "depends_on"
    LINK = "link"


class GraphGateVerdict(str, Enum):
    """Deterministic admission verdict for an epistemic node."""

    ADMIT = "ADMIT"
    ESCALATE = "ESCALATE"
    DENY = "DENY"


@dataclass(frozen=True)
class EdgeProvenance:
    """Provenance record attached to a typed epistemic relation."""

    source_id: str
    agent: str
    timestamp: str
    evidence_ref: str | None = None
    signature: str | None = None
    confidence: float = 1.0

    def is_grounded(self, *, require_evidence: bool = False) -> bool:
        """Return True when mandatory provenance fields are non-empty."""
        if not (self.source_id.strip() and self.agent.strip() and self.timestamp.strip()):
            return False
        if require_evidence and not (self.evidence_ref and self.evidence_ref.strip()):
            return False
        return True


@dataclass(frozen=True)
class EpistemicRelation:
    """Directed, typed relation between two epistemic nodes with edge provenance."""

    src: str
    dst: str
    kind: RelationKind
    provenance: EdgeProvenance | None = None
    valid_from: str | None = None


@dataclass(frozen=True)
class EpistemicNode:
    """Typed epistemic claim/fact node in a knowledge graph."""

    node_id: str
    content: str
    timestamp: str
    valid_from: str | None = None
    valid_until: str | None = None
    confidence: float = 1.0
    assurance_level: str | None = None
    evidence_ref: str | None = None
    ontology_type: str | None = None


@dataclass(frozen=True)
class GraphGateDecision:
    """Structured, auditable guardrail decision with blocking provenance trace."""

    verdict: GraphGateVerdict
    node_id: str
    as_of: str
    reasons: tuple[str, ...]
    blocking_relations: tuple[EpistemicRelation, ...] = ()
    provenance_complete: bool = True

    @property
    def admitted(self) -> bool:
        return self.verdict is GraphGateVerdict.ADMIT


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(ts: str) -> datetime:
    normalized = ts.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class EpistemicGraphGate:
    """Fail-closed runtime guardrail that evaluates epistemic graph relations."""

    def __init__(
        self,
        nodes: Iterable[EpistemicNode] = (),
        relations: Iterable[EpistemicRelation] = (),
        *,
        min_confidence: float = 0.0,
        require_edge_provenance: bool = True,
        require_edge_evidence: bool = False,
        deny_contested: bool = False,
    ) -> None:
        self._nodes: dict[str, EpistemicNode] = {n.node_id: n for n in nodes}
        self._relations: list[EpistemicRelation] = list(relations)
        self.min_confidence = min_confidence
        self.require_edge_provenance = require_edge_provenance
        self.require_edge_evidence = require_edge_evidence
        self.deny_contested = deny_contested

    @classmethod
    def from_cognition_sqlite(
        cls,
        db_path: str | Path,
        *,
        min_confidence: float = 0.0,
        require_edge_provenance: bool = True,
        require_edge_evidence: bool = False,
        deny_contested: bool = False,
    ) -> EpistemicGraphGate:
        """Load nodes and provenance-bearing relations directly from a CLP SQLite index."""
        path = Path(db_path)
        if not path.exists():
            return cls(
                min_confidence=min_confidence,
                require_edge_provenance=require_edge_provenance,
                require_edge_evidence=require_edge_evidence,
                deny_contested=deny_contested,
            )

        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(entries);").fetchall()
            }
            has_valid_time = "valid_time" in cols

            entry_rows = conn.execute("SELECT * FROM entries;").fetchall()
            nodes: list[EpistemicNode] = []
            entry_by_id: dict[str, dict] = {}
            for r in entry_rows:
                d = dict(r)
                entry_by_id[d["id"]] = d
                nodes.append(
                    EpistemicNode(
                        node_id=d["id"],
                        content=d["content"],
                        timestamp=d["timestamp"],
                        valid_from=d.get("valid_time") if has_valid_time else None,
                        confidence=float(d["confidence"]),
                        assurance_level=d.get("assurance_level"),
                        evidence_ref=d.get("evidence"),
                        ontology_type=d.get("type"),
                    )
                )

            link_rows = conn.execute("SELECT src, dst, kind FROM links;").fetchall()
            relations: list[EpistemicRelation] = []
            for lr in link_rows:
                raw_kind = str(lr["kind"]).lower()
                try:
                    kind = RelationKind(raw_kind)
                except ValueError:
                    kind = RelationKind.LINK

                src_entry = entry_by_id.get(lr["src"])
                prov: EdgeProvenance | None = None
                edge_valid_from: str | None = None
                if src_entry is not None:
                    prov = EdgeProvenance(
                        source_id=src_entry["id"],
                        agent=src_entry["agent"],
                        timestamp=src_entry["timestamp"],
                        evidence_ref=src_entry.get("evidence"),
                        signature=src_entry.get("signature"),
                        confidence=float(src_entry["confidence"]),
                    )
                    edge_valid_from = (
                        src_entry.get("valid_time") if has_valid_time else None
                    ) or src_entry["timestamp"]

                relations.append(
                    EpistemicRelation(
                        src=lr["src"],
                        dst=lr["dst"],
                        kind=kind,
                        provenance=prov,
                        valid_from=edge_valid_from,
                    )
                )
        finally:
            conn.close()

        return cls(
            nodes=nodes,
            relations=relations,
            min_confidence=min_confidence,
            require_edge_provenance=require_edge_provenance,
            require_edge_evidence=require_edge_evidence,
            deny_contested=deny_contested,
        )

    def _relation_active_at(self, rel: EpistemicRelation, as_of_dt: datetime) -> bool:
        ts = rel.valid_from or (rel.provenance.timestamp if rel.provenance else None)
        if not ts:
            return True
        return _parse_iso(ts) <= as_of_dt

    def evaluate(
        self,
        node_id: str,
        *,
        as_of: str | None = None,
    ) -> GraphGateDecision:
        """Evaluate whether ``node_id`` may be admitted at timestamp ``as_of``."""
        eval_ts = as_of or _utc_now_iso()
        as_of_dt = _parse_iso(eval_ts)

        node = self._nodes.get(node_id)
        if node is None:
            return GraphGateDecision(
                verdict=GraphGateVerdict.DENY,
                node_id=node_id,
                as_of=eval_ts,
                reasons=("node_not_found",),
                provenance_complete=False,
            )

        reasons: list[str] = []
        blocking: list[EpistemicRelation] = []
        provenance_complete = True

        # 1. Temporal validity window
        effective_start = node.valid_from or node.timestamp
        if _parse_iso(effective_start) > as_of_dt:
            reasons.append(f"not_yet_valid:{effective_start}>{eval_ts}")
        if node.valid_until is not None and _parse_iso(node.valid_until) < as_of_dt:
            reasons.append(f"expired:{node.valid_until}<{eval_ts}")

        # 2. Confidence floor
        if node.confidence < self.min_confidence:
            reasons.append(f"confidence_below_floor:{node.confidence:.3f}<{self.min_confidence:.3f}")

        # 3. Inspect active relations incident to node_id
        incident: Sequence[EpistemicRelation] = [
            r for r in self._relations
            if (r.dst == node_id or r.src == node_id) and self._relation_active_at(r, as_of_dt)
        ]

        ungrounded: list[EpistemicRelation] = []
        superseding: list[EpistemicRelation] = []
        contesting: list[EpistemicRelation] = []

        for rel in incident:
            if rel.provenance is None or not rel.provenance.is_grounded(
                require_evidence=self.require_edge_evidence
            ):
                provenance_complete = False
                if self.require_edge_provenance:
                    ungrounded.append(rel)

            if rel.dst == node_id and rel.kind is RelationKind.SUPERSEDES:
                superseding.append(rel)
            elif rel.dst == node_id and rel.kind is RelationKind.CONTESTS:
                contesting.append(rel)

        if ungrounded:
            reasons.append(f"ungrounded_edge_provenance:{len(ungrounded)}")
            blocking.extend(ungrounded)

        if superseding:
            reasons.append(
                "superseded_by:" + ",".join(sorted(r.src for r in superseding))
            )
            blocking.extend(superseding)

        if reasons:
            return GraphGateDecision(
                verdict=GraphGateVerdict.DENY,
                node_id=node_id,
                as_of=eval_ts,
                reasons=tuple(reasons),
                blocking_relations=tuple(blocking),
                provenance_complete=provenance_complete,
            )

        if contesting:
            verdict = GraphGateVerdict.DENY if self.deny_contested else GraphGateVerdict.ESCALATE
            return GraphGateDecision(
                verdict=verdict,
                node_id=node_id,
                as_of=eval_ts,
                reasons=("contested_by:" + ",".join(sorted(r.src for r in contesting)),),
                blocking_relations=tuple(contesting),
                provenance_complete=provenance_complete,
            )

        return GraphGateDecision(
            verdict=GraphGateVerdict.ADMIT,
            node_id=node_id,
            as_of=eval_ts,
            reasons=(),
            blocking_relations=(),
            provenance_complete=provenance_complete,
        )
