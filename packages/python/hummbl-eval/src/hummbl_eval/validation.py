"""Semantic graph validation for the Phase 1 relation registry."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from .records import Record, Relation


class SemanticError(ValueError):
    """A structurally valid object violates domain semantics."""


ACYCLIC_RELATIONS = {
    "hummbl:contains",
    "hummbl:authorized_by",
    "hummbl:supersedes",
    "hummbl:strictly_precedes",
}


def _has_cycle(edges: Iterable[tuple[str, str]]) -> bool:
    adjacency: dict[str, list[str]] = defaultdict(list)
    for source, target in edges:
        adjacency[source].append(target)
    state: dict[str, int] = {}  # 1 = visiting, 2 = visited

    for start in tuple(adjacency):
        if state.get(start) == 2:
            continue
        stack: list[tuple[str, int]] = [(start, 0)]
        state[start] = 1
        while stack:
            node, idx = stack[-1]
            neighbors = adjacency.get(node, ())
            if idx < len(neighbors):
                stack[-1] = (node, idx + 1)
                nxt = neighbors[idx]
                nxt_state = state.get(nxt, 0)
                if nxt_state == 1:
                    return True
                if nxt_state == 0:
                    state[nxt] = 1
                    stack.append((nxt, 0))
            else:
                state[node] = 2
                stack.pop()
    return False


def validate_graph(records: Iterable[Record], relations: Iterable[Relation]) -> None:
    """Validate endpoint, epistemic, and relation-specific cycle invariants."""

    record_list = list(records)
    record_map = {record.record_id: record for record in record_list}
    relation_list = list(relations)
    if len(record_map) != len(record_list):
        raise SemanticError("duplicate record identity")
    seen_relations: set[str] = set()
    for relation in relation_list:
        if relation.relation_id in seen_relations:
            raise SemanticError("duplicate relation identity")
        seen_relations.add(relation.relation_id)
        try:
            source = record_map[relation.source_record_id]
            target = record_map[relation.target_record_id]
        except KeyError as exc:
            raise SemanticError("relation endpoint does not exist") from exc
        if relation.relation_type == "hummbl:supports":
            if source.record_type != "hummbl:Evidence" or target.record_type != "hummbl:Claim":
                raise SemanticError(
                    "supports requires Evidence -> Claim; receipts are not evidence"
                )

    for relation_type in ACYCLIC_RELATIONS:
        edges = (
            (item.source_record_id, item.target_record_id)
            for item in relation_list
            if item.relation_type == relation_type
        )
        if _has_cycle(edges):
            raise SemanticError(f"{relation_type} relation must be acyclic")
