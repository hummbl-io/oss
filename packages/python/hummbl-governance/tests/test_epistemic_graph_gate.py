"""Unit and vertical-slice tests for EpistemicGraphGate."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from hummbl_governance.epistemic_graph_gate import (
    EdgeProvenance,
    EpistemicGraphGate,
    EpistemicNode,
    EpistemicRelation,
    GraphGateVerdict,
    RelationKind,
)


def _prov(src: str = "clp-src000000001", ts: str = "2026-10-05T00:00:00Z", evidence: str | None = "adr://1") -> EdgeProvenance:
    return EdgeProvenance(source_id=src, agent="agy", timestamp=ts, evidence_ref=evidence)


def test_unknown_node_fails_closed() -> None:
    gate = EpistemicGraphGate()
    decision = gate.evaluate("clp-missing00001", as_of="2026-10-15T00:00:00Z")
    assert decision.verdict is GraphGateVerdict.DENY
    assert not decision.admitted
    assert "node_not_found" in decision.reasons
    assert decision.provenance_complete is False


def test_admits_valid_uncontested_node_with_grounded_provenance() -> None:
    n1 = EpistemicNode(
        node_id="clp-000000000001",
        content="Policy A is active",
        timestamp="2026-10-01T00:00:00Z",
        valid_from="2026-10-01T00:00:00Z",
        valid_until="2026-12-31T23:59:59Z",
        confidence=0.95,
    )
    rel = EpistemicRelation(
        src="clp-000000000002",
        dst="clp-000000000001",
        kind=RelationKind.SUPPORTS,
        provenance=_prov("clp-000000000002", "2026-10-02T00:00:00Z"),
    )
    gate = EpistemicGraphGate(nodes=[n1], relations=[rel], min_confidence=0.8)
    decision = gate.evaluate("clp-000000000001", as_of="2026-10-15T00:00:00Z")
    assert decision.verdict is GraphGateVerdict.ADMIT
    assert decision.admitted is True
    assert decision.provenance_complete is True


def test_temporal_validity_window_enforced() -> None:
    node = EpistemicNode(
        node_id="clp-000000000010",
        content="Q4 freeze window",
        timestamp="2026-09-01T00:00:00Z",
        valid_from="2026-10-01T00:00:00Z",
        valid_until="2026-10-31T23:59:59Z",
    )
    gate = EpistemicGraphGate(nodes=[node])

    early = gate.evaluate("clp-000000000010", as_of="2026-09-15T00:00:00Z")
    assert early.verdict is GraphGateVerdict.DENY
    assert any(r.startswith("not_yet_valid:") for r in early.reasons)

    in_window = gate.evaluate("clp-000000000010", as_of="2026-10-15T00:00:00Z")
    assert in_window.verdict is GraphGateVerdict.ADMIT

    late = gate.evaluate("clp-000000000010", as_of="2026-11-01T00:00:00Z")
    assert late.verdict is GraphGateVerdict.DENY
    assert any(r.startswith("expired:") for r in late.reasons)


def test_ungrounded_edge_provenance_fails_closed() -> None:
    node = EpistemicNode(
        node_id="clp-000000000020",
        content="Claim with ungrounded support",
        timestamp="2026-10-01T00:00:00Z",
    )
    ungrounded = EpistemicRelation(
        src="clp-000000000021",
        dst="clp-000000000020",
        kind=RelationKind.SUPPORTS,
        provenance=None,
    )
    gate = EpistemicGraphGate(nodes=[node], relations=[ungrounded], require_edge_provenance=True)
    decision = gate.evaluate("clp-000000000020", as_of="2026-10-10T00:00:00Z")
    assert decision.verdict is GraphGateVerdict.DENY
    assert decision.provenance_complete is False
    assert any(r.startswith("ungrounded_edge_provenance:") for r in decision.reasons)
    assert decision.blocking_relations == (ungrounded,)


def test_superseded_and_contested_relations() -> None:
    node = EpistemicNode(
        node_id="clp-000000000030",
        content="Original rule",
        timestamp="2026-10-01T00:00:00Z",
    )
    contest_edge = EpistemicRelation(
        src="clp-000000000031",
        dst="clp-000000000030",
        kind=RelationKind.CONTESTS,
        provenance=_prov("clp-000000000031", "2026-10-05T00:00:00Z"),
        valid_from="2026-10-05T00:00:00Z",
    )
    supersede_edge = EpistemicRelation(
        src="clp-000000000032",
        dst="clp-000000000030",
        kind=RelationKind.SUPERSEDES,
        provenance=_prov("clp-000000000032", "2026-10-10T00:00:00Z"),
        valid_from="2026-10-10T00:00:00Z",
    )

    gate = EpistemicGraphGate(nodes=[node], relations=[contest_edge, supersede_edge])

    # Before contestation -> ADMIT
    assert gate.evaluate("clp-000000000030", as_of="2026-10-03T00:00:00Z").verdict is GraphGateVerdict.ADMIT

    # After contestation, before supersession -> ESCALATE
    contested = gate.evaluate("clp-000000000030", as_of="2026-10-07T00:00:00Z")
    assert contested.verdict is GraphGateVerdict.ESCALATE
    assert contested.blocking_relations == (contest_edge,)

    # Strict mode denies contested claims outright
    strict_gate = EpistemicGraphGate(nodes=[node], relations=[contest_edge], deny_contested=True)
    assert strict_gate.evaluate("clp-000000000030", as_of="2026-10-07T00:00:00Z").verdict is GraphGateVerdict.DENY

    # After supersession -> DENY
    superseded = gate.evaluate("clp-000000000030", as_of="2026-10-15T00:00:00Z")
    assert superseded.verdict is GraphGateVerdict.DENY
    assert any(r.startswith("superseded_by:") for r in superseded.reasons)


def test_from_cognition_sqlite_vertical_slice(tmp_path: Path) -> None:
    """End-to-end vertical slice loading a CLP v1.1 SQLite index into EpistemicGraphGate."""
    db_path = tmp_path / "index.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE entries (
            id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            agent TEXT NOT NULL,
            vendor TEXT NOT NULL,
            model TEXT NOT NULL,
            type TEXT NOT NULL,
            scope TEXT NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            confidence REAL NOT NULL,
            supersedes TEXT,
            contests TEXT,
            valid_time TEXT,
            evidence TEXT,
            signature TEXT,
            assurance_level TEXT
        );
        CREATE TABLE links (
            src TEXT NOT NULL,
            dst TEXT NOT NULL,
            kind TEXT NOT NULL,
            PRIMARY KEY (src, dst, kind)
        );
        """
    )
    conn.execute(
        "INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "clp-aaaaaaaaaaaa", "2026-10-01T00:00:00Z", "agy", "google", "gemini",
            "decision", "project", "Base rule", "h1", 0.9, None, None,
            "2026-10-01T00:00:00Z", "adr://1", None, "VERIFIED",
        ),
    )
    conn.execute(
        "INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "clp-bbbbbbbbbbbb", "2026-10-05T00:00:00Z", "claude", "anthropic", "opus",
            "correction", "project", "Contesting base rule", "h2", 0.95, None,
            "clp-aaaaaaaaaaaa", "2026-10-05T00:00:00Z", "audit://2", "sig-xyz", "PEER",
        ),
    )
    conn.execute(
        "INSERT INTO links VALUES ('clp-bbbbbbbbbbbb', 'clp-aaaaaaaaaaaa', 'contests')"
    )
    conn.commit()
    conn.close()

    gate = EpistemicGraphGate.from_cognition_sqlite(db_path, require_edge_evidence=True)

    # Before contestation -> ADMIT
    d_early = gate.evaluate("clp-aaaaaaaaaaaa", as_of="2026-10-02T00:00:00Z")
    assert d_early.verdict is GraphGateVerdict.ADMIT

    # After contestation -> ESCALATE with full provenance from clp-bbbbbbbbbbbb
    d_late = gate.evaluate("clp-aaaaaaaaaaaa", as_of="2026-10-10T00:00:00Z")
    assert d_late.verdict is GraphGateVerdict.ESCALATE
    assert d_late.provenance_complete is True
    assert len(d_late.blocking_relations) == 1
    assert d_late.blocking_relations[0].provenance is not None
    assert d_late.blocking_relations[0].provenance.agent == "claude"
    assert d_late.blocking_relations[0].provenance.evidence_ref == "audit://2"
