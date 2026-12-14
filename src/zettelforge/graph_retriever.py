"""
Graph Retriever - Knowledge graph traversal for note retrieval.

Traverses the KG starting from query entities, collects note IDs
reachable within max_depth hops, and scores them by proximity.
Score formula: 1 / (1 + hop_distance)
"""

from abc import abstractmethod
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from zettelforge.storage_backend import StorageBackend


class GraphSource(Protocol):
    """Read interface the traversal needs from any graph store."""

    @abstractmethod
    def get_node(self, entity_type: str, entity_value: str) -> dict | None:
        """Find the starting node for a query entity."""

    @abstractmethod
    def get_node_by_id(self, node_id: str) -> dict | None:
        """Look up a node along a traversal path."""

    @abstractmethod
    def get_outgoing_edges(self, node_id: str) -> list[dict]:
        """Return outgoing edges visible to this graph source."""


class StoreGraphSource:
    """Adapts a StorageBackend's scoped KG tables to the traversal interface.

    Recall's graph stage must read the same per-store graph that
    _update_knowledge_graph writes. The process-global JSONL KG mixes every
    store on the machine and grows without bound, so traversing it from an
    isolated store yields phantom note IDs and unbounded BFS cost.
    """

    def __init__(
        self,
        store: "StorageBackend",
        *,
        domain: str | None = None,
        include_expired: bool = False,
        exclude_superseded: bool = True,
        max_tlp: str | None = None,
    ) -> None:
        from zettelforge.sqlite_backend import SQLiteBackend

        self._store = store
        self._policy = (
            dict(
                domain=domain,
                include_expired=include_expired,
                exclude_superseded=exclude_superseded,
                max_tlp=max_tlp,
            )
            if isinstance(store, SQLiteBackend)
            else {}
        )

    def get_node(self, entity_type: str, entity_value: str) -> dict | None:
        return self._store.get_kg_node(entity_type, entity_value)

    def get_node_by_id(self, node_id: str) -> dict | None:
        return self._store.get_kg_node_by_id(node_id)

    def get_outgoing_edges(self, node_id: str) -> list[dict]:
        return self._store.get_kg_edges_from(node_id, **self._policy)


@dataclass
class ScoredResult:
    """A note found via graph traversal with its score and path."""

    note_id: str
    score: float
    hops: int
    path: list[str] = field(default_factory=list)


class GraphRetriever:
    """Retrieve notes by traversing the knowledge graph from query entities."""

    def __init__(self, knowledge_graph: GraphSource) -> None:
        self.kg = knowledge_graph

    def retrieve_note_ids(
        self,
        query_entities: dict[str, list[str]],
        max_depth: int = 2,
        *,
        include_expired_edges: bool = False,
        at_time: str | None = None,
        max_tlp: str | None = None,
    ) -> list[ScoredResult]:
        if not query_entities:
            return []

        best: dict[str, ScoredResult] = {}

        for entity_type, values in query_entities.items():
            for entity_value in values:
                self._bfs_collect(
                    entity_type,
                    entity_value,
                    max_depth,
                    best,
                    include_expired_edges=include_expired_edges,
                    at_time=at_time,
                    max_tlp=max_tlp,
                )

        results = list(best.values())
        results.sort(key=lambda r: r.score, reverse=True)
        return results

    def _bfs_collect(
        self,
        start_type: str,
        start_value: str,
        max_depth: int,
        best: dict[str, ScoredResult],
        *,
        include_expired_edges: bool = False,
        at_time: str | None = None,
        max_tlp: str | None = None,
    ) -> None:
        from zettelforge.governance_validator import tlp_allowed
        from zettelforge.knowledge_graph import is_edge_temporally_valid

        start_node = self.kg.get_node(start_type, start_value)
        if not start_node:
            return

        start_node_id = start_node["node_id"]
        visited: set[str] = set()
        queue = deque([(start_node_id, 0, [f"{start_type}:{start_value}"])])

        while queue:
            current_id, depth, path = queue.popleft()

            if current_id in visited:
                continue
            visited.add(current_id)

            node = self.kg.get_node_by_id(current_id)
            if not node:
                continue

            if node["entity_type"] == "note":
                note_id = node["entity_value"]
                score = 1.0 / (1.0 + depth)
                if note_id not in best or score > best[note_id].score:
                    best[note_id] = ScoredResult(
                        note_id=note_id,
                        score=score,
                        hops=depth,
                        path=path,
                    )

            if depth >= max_depth:
                continue

            for edge in self.kg.get_outgoing_edges(current_id):
                # Unreviewed suggestions are for direct inspection only.
                if edge.get("edge_type") == "candidate":
                    continue
                edge_props = edge.get("properties") or {}
                if not include_expired_edges and not is_edge_temporally_valid(
                    edge_props, at_time=at_time
                ):
                    continue
                if max_tlp and not tlp_allowed(str(edge_props.get("tlp") or ""), max_tlp):
                    continue
                to_id = edge["to_node_id"]
                to_node = self.kg.get_node_by_id(to_id)
                if to_node and to_id not in visited:
                    step_label = f"{to_node['entity_type']}:{to_node['entity_value']}"
                    queue.append((to_id, depth + 1, [*path, step_label]))
