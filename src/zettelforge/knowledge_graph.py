"""
Knowledge Graph — Phase 6 Ontology & Knowledge Graph Storage
A-MEM Agentic Memory Architecture V1.0

Implements a Neo4j-inspired knowledge graph for A-MEM with:
- Entity nodes (CVE, Actor, Tool, Campaign, Asset, Note)
- Relationship edges with semantic types
- JSONL persistence with atomic writes
- Temporal indexing for time-based queries (Task 2)

Temporal Graph Extension (2026-04-06):
- Added temporal edge types: TEMPORAL_BEFORE, TEMPORAL_AFTER, SUPERSEDES
- Added temporal index for time-range queries
- Supports "what changed since X" queries
"""

import json
import os
import threading
import uuid
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from zettelforge.log import get_logger

if TYPE_CHECKING:
    from zettelforge.neo4j_knowledge_graph import Neo4jKnowledgeGraph

_logger = get_logger("zettelforge.knowledge_graph")


def _parse_utc_naive_ts(value: str | datetime) -> datetime:
    """Parse an ISO 8601 timestamp string or datetime into naive UTC."""
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def is_edge_temporally_valid(
    properties: dict | None,
    *,
    at_time: datetime | str | None = None,
) -> bool:
    """Return False if an edge is revoked or outside its [valid_from, valid_until] window.

    Edges without ``revoked``, ``valid_from``, or ``valid_until`` properties
    remain unconditionally valid for backward compatibility.
    """
    if not properties or not isinstance(properties, dict):
        return True
    if properties.get("revoked") is True:
        return False

    valid_from = properties.get("valid_from")
    valid_until = properties.get("valid_until")
    if not valid_from and not valid_until:
        return True

    ref_dt = (
        _parse_utc_naive_ts(at_time)
        if at_time is not None
        else datetime.now(UTC).replace(tzinfo=None)
    )
    if valid_from:
        try:
            if ref_dt < _parse_utc_naive_ts(str(valid_from)):
                return False
        except (ValueError, TypeError):
            _logger.debug("invalid_edge_valid_from", value=str(valid_from))
    if valid_until:
        try:
            if ref_dt > _parse_utc_naive_ts(str(valid_until)):
                return False
        except (ValueError, TypeError):
            _logger.debug("invalid_edge_valid_until", value=str(valid_until))
    return True


# Pre-v2.5.1 writers (now removed from the codebase, but persisted on disk
# in older deployments) used {source_id, target_id, relation_type} instead of
# {from_node_id, to_node_id, relationship}. _normalize_edge_schema() rewrites
# legacy entries on load so both shapes are tolerated. Missing edge_id is
# treated as terminal — we cannot index without one.
_LEGACY_EDGE_KEY_MAP = {
    "source_id": "from_node_id",
    "target_id": "to_node_id",
    "relation_type": "relationship",
}


def _normalize_edge_schema(edge: dict) -> dict | None:
    """Return a copy of ``edge`` with legacy keys remapped, or ``None`` if
    the entry is missing fields the cache requires.

    Idempotent: edges already in the canonical shape pass through unchanged.

    ``relationship`` is required because downstream code (``add_edge`` dedup
    scan, ``get_neighbors``, traversal) does direct subscripting on it; a
    legacy row without ``relation_type`` would otherwise survive load and
    trigger a deferred KeyError on first read.
    """
    if not isinstance(edge, dict) or not edge.get("edge_id"):
        return None
    out = dict(edge)
    for legacy, canonical in _LEGACY_EDGE_KEY_MAP.items():
        if canonical not in out and legacy in out:
            out[canonical] = out[legacy]
    if "from_node_id" not in out or "to_node_id" not in out or "relationship" not in out:
        return None
    return out


def _edge_source(edge: dict) -> str:
    """SQLite exports store note IDs at top level, JSONL writers in properties."""
    return str(edge.get("note_id") or (edge.get("properties") or {}).get("note_id") or "")


class KnowledgeGraph:
    """
    Knowledge graph storage with temporal indexing.
    Uses JSONL for append-only persistence.
    """

    def __init__(self, data_dir: str | None = None) -> None:
        from zettelforge.memory_store import get_default_data_dir

        base_dir = Path(data_dir) if data_dir else get_default_data_dir()
        self.nodes_file = base_dir / "kg_nodes.jsonl"
        self.edges_file = base_dir / "kg_edges.jsonl"

        # In-memory caches
        self._nodes: dict[str, dict] = {}  # node_id -> node data
        self._node_index: dict[str, dict[str, str]] = {}  # entity_type -> entity_value -> node_id
        self._edges: dict[str, dict] = {}  # edge_id -> edge data
        self._edges_from: dict[str, list[dict]] = {}  # node_id -> outgoing edges
        self._edges_to: dict[str, list[dict]] = {}  # node_id -> incoming edges

        # ===== Temporal Index (Task 2) =====
        # Temporal edges indexed by timestamp
        self._temporal_index: dict[str, list[dict]] = {}  # timestamp -> temporal edges
        self._entity_timeline: dict[str, list[dict]] = {}  # entity_value -> timeline of states

        self._lock = threading.RLock()
        self._load_all()

    def _load_all(self) -> None:
        """Load nodes and edges from JSONL files."""
        if self.nodes_file.exists():
            with open(self.nodes_file) as f:
                for line in f:
                    if line.strip():
                        try:
                            node = json.loads(line)
                            self._cache_node(node)
                        except json.JSONDecodeError:
                            continue

        if self.edges_file.exists():
            skipped_malformed = 0
            with open(self.edges_file) as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        edge = json.loads(line)
                    except json.JSONDecodeError:
                        skipped_malformed += 1
                        continue
                    edge = _normalize_edge_schema(edge)
                    if edge is None:
                        skipped_malformed += 1
                        continue
                    # Older append-only writers reused an edge ID across sources.
                    # Split only records with distinct, explicit provenance. A
                    # later correction from the same source still replaces it.
                    previous = self._edges.get(edge["edge_id"])
                    if previous:
                        source = _edge_source(edge)
                        old_source = _edge_source(previous)
                        if source and old_source and source != old_source:
                            key = json.dumps([edge["edge_id"], source])
                            edge["edge_id"] = f"edge_{uuid.uuid5(uuid.NAMESPACE_OID, key).hex}"
                    self._cache_edge(edge)
                    # Index temporal edges
                    if (
                        edge.get("relationship", "").startswith("TEMPORAL_")
                        or edge.get("relationship") == "SUPERSEDES"
                    ):
                        self._index_temporal_edge(edge)
            if skipped_malformed:
                # Pre-v2.5.1 deployments wrote edges under both
                # {from_node_id, to_node_id, relationship} and
                # {source_id, target_id, relation_type}; the loader now
                # normalizes the latter to the former. Anything still
                # un-normalizable is silently dropped here. Logged at
                # warning so operators can see the count without crashing.
                _logger.warning(
                    "kg_edges_skipped_malformed",
                    count=skipped_malformed,
                    file=str(self.edges_file),
                )

    def _cache_node(self, node: dict) -> None:
        self._nodes[node["node_id"]] = node
        etype = node["entity_type"]
        evalue = node["entity_value"]
        if etype not in self._node_index:
            self._node_index[etype] = {}
        self._node_index[etype][evalue] = node["node_id"]

    def _cache_edge(self, edge: dict) -> None:
        existing = self._edges.get(edge["edge_id"])
        if existing:
            # All adjacency indexes point at this same dictionary.
            existing.update(edge)
            return
        self._edges[edge["edge_id"]] = edge
        self._edges_from.setdefault(edge["from_node_id"], []).append(edge)
        self._edges_to.setdefault(edge["to_node_id"], []).append(edge)

    # ===== Temporal Indexing (Task 2) =====

    def _parse_timestamp(self, ts_string: str) -> datetime | None:
        """Parse various timestamp formats."""
        if not ts_string:
            return None

        # ISO format — try first, fall through to fmt list on parse failure
        try:
            return datetime.fromisoformat(ts_string.replace("Z", "+00:00"))
        except Exception:  # noqa: S110 — best-effort parse; fall through to alt fmts
            pass

        # Common formats
        formats = ["%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d %b %Y", "%B %d, %Y"]
        for fmt in formats:
            try:
                return datetime.strptime(ts_string, fmt)
            except Exception:  # noqa: S112 — best-effort parse; try next fmt
                continue
        return None

    def _index_temporal_edge(self, edge: dict) -> None:
        """Index a temporal edge in the temporal index."""
        ts = edge.get("properties", {}).get("timestamp") or edge.get("created_at", "")
        if ts:
            if ts not in self._temporal_index:
                self._temporal_index[ts] = []
            self._temporal_index[ts].append(edge)

        # Also index in entity timeline
        from_node = self._nodes.get(edge["from_node_id"], {})
        to_node = self._nodes.get(edge["to_node_id"], {})

        entity_key = f"{from_node.get('entity_type')}:{from_node.get('entity_value')}"
        if entity_key not in self._entity_timeline:
            self._entity_timeline[entity_key] = []

        self._entity_timeline[entity_key].append(
            {
                "edge": edge,
                "timestamp": ts,
                "to_entity": f"{to_node.get('entity_type')}:{to_node.get('entity_value')}",
            }
        )

    def add_temporal_edge(
        self,
        from_type: str,
        from_value: str,
        to_type: str,
        to_value: str,
        relationship: str,  # TEMPORAL_BEFORE, TEMPORAL_AFTER, SUPERSEDES
        timestamp: str,
        properties: dict | None = None,
    ) -> str:
        """Add a temporal edge with timestamp."""
        props = properties or {}
        props["timestamp"] = timestamp

        edge_id = self.add_edge(from_type, from_value, to_type, to_value, relationship, props)

        # Index in temporal structures
        edge = self._edges.get(edge_id)
        if edge:
            self._index_temporal_edge(edge)

        return edge_id

    def get_entity_timeline(self, entity_type: str, entity_value: str) -> list[dict]:
        """Get timeline of states for an entity."""
        entity_key = f"{entity_type}:{entity_value}"
        timeline = self._entity_timeline.get(entity_key, [])

        # Sort by timestamp
        timeline.sort(key=lambda x: x["timestamp"] or "")
        return timeline

    def get_changes_since(self, timestamp: str) -> list[dict]:
        """Get all entity changes since a given timestamp."""
        changes = []

        for ts, edges in self._temporal_index.items():
            if ts >= timestamp:
                for edge in edges:
                    from_node = self._nodes.get(edge["from_node_id"], {})
                    to_node = self._nodes.get(edge["to_node_id"], {})
                    changes.append(
                        {
                            "timestamp": ts,
                            "from": f"{from_node.get('entity_type')}:{from_node.get('entity_value')}",
                            "relationship": edge["relationship"],
                            "to": f"{to_node.get('entity_type')}:{to_node.get('entity_value')}",
                        }
                    )

        changes.sort(key=lambda x: x["timestamp"])
        return changes

    # ===== Core Graph Operations =====

    def add_node(self, entity_type: str, entity_value: str, properties: dict | None = None) -> str:
        """Add or update a node. Returns node_id."""
        with self._lock:
            # Check if exists
            if entity_type in self._node_index and entity_value in self._node_index[entity_type]:
                node_id = self._node_index[entity_type][entity_value]
                node = self._nodes[node_id]
                if properties:
                    node["properties"].update(properties)
                    node["updated_at"] = datetime.now().isoformat()
                    self._append_jsonl(self.nodes_file, node)
                return node_id

            # Create new
            node_id = f"node_{uuid.uuid4().hex[:12]}"
            node = {
                "node_id": node_id,
                "entity_type": entity_type,
                "entity_value": entity_value,
                "properties": properties or {},
                "created_at": datetime.now().isoformat(),
                "updated_at": datetime.now().isoformat(),
            }
            self._cache_node(node)
            self._append_jsonl(self.nodes_file, node)
            return node_id

    def add_edge(
        self,
        from_type: str,
        from_value: str,
        to_type: str,
        to_value: str,
        relationship: str,
        properties: dict | None = None,
    ) -> str:
        """Add or update a relationship edge between two entities. Auto-creates nodes."""
        with self._lock:
            from_id = self.add_node(from_type, from_value)
            to_id = self.add_node(to_type, to_value)

            # Check if edge exists
            props = dict(properties or {})
            source = str(props.get("note_id") or "")
            existing = None
            for edge in self._edges_from.get(from_id, []):
                if (
                    edge["to_node_id"] == to_id
                    and edge["relationship"] == relationship
                    and _edge_source(edge) == source
                ):
                    existing = edge
                    break

            if existing:
                if props:
                    # Promote edge_type if a more specific type is provided
                    # (fixes pre-upgrade causal edges stuck as "heuristic")
                    new_edge_type = props.pop("edge_type", None)
                    if new_edge_type and existing.get("edge_type") == "heuristic":
                        existing["edge_type"] = new_edge_type
                    existing.setdefault("properties", {}).update(props)
                    existing["updated_at"] = datetime.now().isoformat()
                    self._append_jsonl(self.edges_file, existing)
                edge_id: str = existing["edge_id"]
                return edge_id

            # Create new edge
            edge_id = f"edge_{uuid.uuid4().hex[:12]}"
            edge_type = props.pop("edge_type", "heuristic")
            edge = {
                "edge_id": edge_id,
                "from_node_id": from_id,
                "to_node_id": to_id,
                "relationship": relationship,
                "edge_type": edge_type,
                "properties": props,
                "created_at": datetime.now().isoformat(),
                "updated_at": datetime.now().isoformat(),
            }
            self._cache_edge(edge)
            self._append_jsonl(self.edges_file, edge)

            # Index temporal edges
            if relationship.startswith("TEMPORAL_") or relationship == "SUPERSEDES":
                self._index_temporal_edge(edge)

            return edge_id

    def _append_jsonl(self, path: Path, data: dict) -> None:
        """Append to JSONL file atomically-ish."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps(data) + "\n")

    def get_node(self, entity_type: str, entity_value: str) -> dict | None:
        """Get node by type and value."""
        node_id = self._node_index.get(entity_type, {}).get(entity_value)
        if node_id:
            return self._nodes.get(node_id)
        return None

    def get_node_by_id(self, node_id: str) -> dict | None:
        """Get node by its internal node_id."""
        return self._nodes.get(node_id)

    def get_outgoing_edges(self, node_id: str) -> list[dict]:
        """Return all outgoing edges for a node_id.

        Each edge dict contains at minimum: edge_id, from_node_id, to_node_id,
        relationship, properties, created_at, updated_at.
        """
        return list(self._edges_from.get(node_id, []))

    def get_neighbors(
        self,
        entity_type: str,
        entity_value: str,
        relationship: str | None = None,
        *,
        include_expired: bool = False,
        at_time: datetime | str | None = None,
    ) -> list[dict]:
        """Get all adjacent nodes (outgoing edges) for a given node."""
        node_id = self._node_index.get(entity_type, {}).get(entity_value)
        if not node_id:
            return []

        neighbors = []
        for edge in self._edges_from.get(node_id, []):
            if relationship and edge["relationship"] != relationship:
                continue
            if not include_expired and not is_edge_temporally_valid(
                edge.get("properties"), at_time=at_time
            ):
                continue
            to_node = self._nodes.get(edge["to_node_id"])
            if to_node:
                neighbors.append(
                    {
                        "node": to_node,
                        "relationship": edge["relationship"],
                        "edge_properties": edge.get("properties", {}),
                        "note_id": _edge_source(edge),
                        "edge_type": edge.get("edge_type", "heuristic"),
                    }
                )
        return neighbors

    def traverse(
        self,
        start_type: str,
        start_value: str,
        max_depth: int = 2,
        *,
        include_expired: bool = False,
        at_time: datetime | str | None = None,
        max_tlp: str | None = None,
    ) -> list[list[dict]]:
        """Return paths of edge steps up to max_depth."""
        from zettelforge.governance_validator import tlp_allowed

        start_node_id = self._node_index.get(start_type, {}).get(start_value)
        if not start_node_id:
            return []

        visited = set()
        results = []

        def _dfs(current_id: str, depth: int, path: list[dict]) -> None:
            if depth > max_depth or current_id in visited:
                return
            visited.add(current_id)

            for edge in self._edges_from.get(current_id, []):
                edge_props = edge.get("properties") or {}
                if not include_expired and not is_edge_temporally_valid(
                    edge_props, at_time=at_time
                ):
                    continue
                if max_tlp and not tlp_allowed(str(edge_props.get("tlp") or ""), max_tlp):
                    continue
                to_id = edge["to_node_id"]
                rel = edge["relationship"]
                to_node = self._nodes.get(to_id)
                if not to_node:
                    continue

                step = {
                    "from_type": self._nodes[current_id]["entity_type"],
                    "from_value": self._nodes[current_id]["entity_value"],
                    "relationship": rel,
                    "to_type": to_node["entity_type"],
                    "to_value": to_node["entity_value"],
                    "note_id": _edge_source(edge),
                    "edge_type": edge.get("edge_type", "heuristic"),
                    "edge_properties": edge_props,
                }
                new_path = [*path, step]
                results.append(new_path)
                if step["edge_type"] != "candidate":
                    _dfs(to_id, depth + 1, new_path)

        _dfs(start_node_id, 1, [])
        return results

    def shortest_path(
        self,
        from_type: str,
        from_value: str,
        to_type: str,
        to_value: str,
        max_depth: int | None = None,
    ) -> list[dict] | None:
        """Undirected shortest path between two entities, or ``None`` if none.

        Default-backend BFS counterpart to the Neo4j path-query backend, used
        when Neo4j path-finding is disabled or as the explicit fallback. Edges
        are walked in both directions (path discovery ignores orientation);
        each step reports the edge's stored from/to orientation, so the return
        shape matches :meth:`Neo4jKnowledgeGraph.shortest_path`.
        """
        start = self._node_index.get(from_type, {}).get(from_value)
        goal = self._node_index.get(to_type, {}).get(to_value)
        if not start or not goal:
            return None
        if start == goal:
            return []
        depth_cap = 5 if max_depth is None else max_depth
        # BFS with parent pointers: node_id -> (prev_node_id, step_dict).
        came_from: dict[str, tuple[str, dict]] = {start: ("", {})}
        frontier: deque[tuple[str, int]] = deque([(start, 0)])
        while frontier:
            current_id, depth = frontier.popleft()
            if depth >= depth_cap:
                continue
            for edge in (
                *self._edges_from.get(current_id, []),
                *self._edges_to.get(current_id, []),
            ):
                if edge.get("edge_type") == "candidate":
                    continue
                if not is_edge_temporally_valid(edge.get("properties")):
                    continue
                neighbor_id = (
                    edge["to_node_id"]
                    if edge["from_node_id"] == current_id
                    else edge["from_node_id"]
                )
                if neighbor_id in came_from or neighbor_id not in self._nodes:
                    continue
                frm = self._nodes[edge["from_node_id"]]
                to = self._nodes[edge["to_node_id"]]
                came_from[neighbor_id] = (
                    current_id,
                    {
                        "from_type": frm["entity_type"],
                        "from_value": frm["entity_value"],
                        "relationship": edge["relationship"],
                        "to_type": to["entity_type"],
                        "to_value": to["entity_value"],
                    },
                )
                if neighbor_id == goal:
                    steps: list[dict] = []
                    node = goal
                    while node != start:
                        prev, step = came_from[node]
                        steps.append(step)
                        node = prev
                    steps.reverse()
                    return steps
                frontier.append((neighbor_id, depth + 1))
        return None

    def get_causal_edges(
        self,
        entity_type: str,
        entity_value: str,
        max_depth: int = 3,
        max_visited: int = 50,
        *,
        include_expired: bool = False,
        at_time: datetime | str | None = None,
    ) -> list[dict]:
        """BFS over OUTGOING causal edges — traces forward from cause to effects."""
        node_id = self._node_index.get(entity_type, {}).get(entity_value.lower())
        if not node_id:
            return []

        visited: set = set()
        bfs_queue = deque([(node_id, 0)])
        causal_edges = []

        while bfs_queue and len(visited) < max_visited:
            current_id, depth = bfs_queue.popleft()
            if depth > max_depth or current_id in visited:
                continue
            visited.add(current_id)

            for edge in self._edges_from.get(current_id, []):
                if edge.get("edge_type") == "causal":
                    if not include_expired and not is_edge_temporally_valid(
                        edge.get("properties"), at_time=at_time
                    ):
                        continue
                    causal_edges.append(edge)
                    to_id = edge["to_node_id"]
                    if to_id not in visited:
                        bfs_queue.append((to_id, depth + 1))

        return causal_edges

    def get_incoming_causal(
        self,
        entity_type: str,
        entity_value: str,
        max_depth: int = 3,
        max_visited: int = 50,
        *,
        include_expired: bool = False,
        at_time: datetime | str | None = None,
    ) -> list[dict]:
        """BFS over INCOMING causal edges — traces back to root causes ('why' queries)."""
        node_id = self._node_index.get(entity_type, {}).get(entity_value.lower())
        if not node_id:
            return []

        visited: set = set()
        bfs_queue = deque([(node_id, 0)])
        causal_edges = []

        while bfs_queue and len(visited) < max_visited:
            current_id, depth = bfs_queue.popleft()
            if depth > max_depth or current_id in visited:
                continue
            visited.add(current_id)

            for edge in self._edges_to.get(current_id, []):
                if edge.get("edge_type") == "causal":
                    if not include_expired and not is_edge_temporally_valid(
                        edge.get("properties"), at_time=at_time
                    ):
                        continue
                    causal_edges.append(edge)
                    from_id = edge["from_node_id"]
                    if from_id not in visited:
                        bfs_queue.append((from_id, depth + 1))

        return causal_edges

    def get_latest_state(self, entity_type: str, entity_value: str) -> dict | None:
        """Get the latest known state of an entity."""
        timeline = self.get_entity_timeline(entity_type, entity_value)
        if timeline:
            return timeline[-1]
        return None


# Global singleton
_kg_instance: KnowledgeGraph | None = None
_kg_lock = threading.Lock()


def get_knowledge_graph() -> KnowledgeGraph:
    """Get global knowledge graph instance.

    Storage-backend selection. Neo4j is intentionally NOT a storage backend
    here: it is a scoped, opt-in path-query seam (see :func:`find_shortest_path`),
    not a wholesale store. Wiring ``ZETTELFORGE_BACKEND=neo4j`` as a full backend
    regresses the traversal recall actually uses by ~6x on real CTI data, so the
    default backend always owns storage, recall, and traversal.
    Enterprise: Tries TypeDB first, falls back to JSONL.
    Community: Always uses JSONL.
    """
    global _kg_instance
    if _kg_instance is None:
        with _kg_lock:
            if _kg_instance is None:
                from zettelforge.extensions import has_extension

                backend = os.environ.get("ZETTELFORGE_BACKEND", "sqlite")
                if backend == "typedb" and has_extension("enterprise"):
                    try:
                        from zettelforge_enterprise.typedb_client import TypeDBKnowledgeGraph

                        _kg_instance = TypeDBKnowledgeGraph()
                    except Exception as e:
                        from zettelforge.log import get_logger as _get_logger

                        _get_logger("zettelforge.kg").warning(
                            "typedb_unavailable_fallback_jsonl", error=str(e)
                        )
                        _kg_instance = KnowledgeGraph()
                else:
                    _kg_instance = KnowledgeGraph()
    return _kg_instance


# Neo4j path-query seam (AGE-117). The driver is cached so a path query does not
# reconnect/re-init schema each call. This is the ONLY production wiring to Neo4j;
# storage, recall, and traversal stay on the default backend.
_neo4j_path_backend: "Neo4jKnowledgeGraph | None" = None
_neo4j_path_lock = threading.Lock()


def _get_neo4j_path_backend() -> "Neo4jKnowledgeGraph":
    """Return the cached Neo4j path-query backend, connecting on first use.

    Raises ``Neo4jUnavailableError`` if the ``neo4j`` extra is missing or the
    database is unreachable. Caching is deliberate: schema init runs once.
    """
    global _neo4j_path_backend
    if _neo4j_path_backend is None:
        with _neo4j_path_lock:
            if _neo4j_path_backend is None:
                from zettelforge.neo4j_knowledge_graph import Neo4jKnowledgeGraph

                _neo4j_path_backend = Neo4jKnowledgeGraph()
    return _neo4j_path_backend


def _sqlite_shortest_path(
    data_dir: str,
    from_type: str,
    from_value: str,
    to_type: str,
    to_value: str,
    max_depth: int | None = None,
) -> list[dict] | None:
    """Undirected BFS shortest path over the canonical SQLite knowledge graph."""
    from pathlib import Path

    from zettelforge.sqlite_backend import SQLiteBackend

    expanded = Path(data_dir).expanduser()
    db_path = expanded / "zettelforge.db"
    if not db_path.exists():
        return None

    backend = SQLiteBackend(data_dir=str(expanded))
    backend.initialize()
    try:
        nodes = backend.get_all_kg_nodes()
        edges = backend.get_all_kg_edges(current_only=True)
    finally:
        backend.close()

    by_key: dict[tuple[str, str], dict] = {}
    for node in nodes:
        key = (node["entity_type"], node["entity_value"].lower())
        by_key[key] = node

    start_key = (from_type, from_value.lower())
    goal_key = (to_type, to_value.lower())
    if start_key not in by_key or goal_key not in by_key:
        return None
    if start_key == goal_key:
        return []

    adj: dict[tuple[str, str], list[tuple[tuple[str, str], dict]]] = {}
    for edge in edges:
        if edge["edge_type"] == "candidate":
            continue
        src = (edge["from_type"], edge["from_value"].lower())
        dst = (edge["to_type"], edge["to_value"].lower())
        step = {
            "from_type": edge["from_type"],
            "from_value": edge["from_value"],
            "relationship": edge["relationship"],
            "to_type": edge["to_type"],
            "to_value": edge["to_value"],
        }
        adj.setdefault(src, []).append((dst, step))
        adj.setdefault(dst, []).append((src, step))

    depth_cap = max_depth if max_depth is not None else 6
    came_from: dict[tuple[str, str], tuple[tuple[str, str], dict] | None] = {start_key: None}
    frontier: deque[tuple[tuple[str, str], int]] = deque([(start_key, 0)])

    while frontier:
        current, depth = frontier.popleft()
        if depth >= depth_cap:
            continue
        for neighbor, step in adj.get(current, []):
            if neighbor in came_from:
                continue
            came_from[neighbor] = (current, step)
            if neighbor == goal_key:
                steps: list[dict] = []
                cursor = goal_key
                while cursor != start_key:
                    parent_step = came_from[cursor]
                    if parent_step is None:
                        break
                    prev, st = parent_step
                    steps.append(st)
                    cursor = prev
                steps.reverse()
                return steps
            frontier.append((neighbor, depth + 1))
    return None


def _default_shortest_path(
    cfg: object,
    from_type: str,
    from_value: str,
    to_type: str,
    to_value: str,
    max_depth: int | None = None,
) -> list[dict] | None:
    """Answer shortest-path using the canonical default KG (SQLite or injected/JSONL)."""
    if _kg_instance is not None:
        return _kg_instance.shortest_path(from_type, from_value, to_type, to_value, max_depth)

    backend_name = getattr(cfg, "backend", "sqlite")
    if backend_name == "sqlite":
        data_dir = getattr(getattr(cfg, "storage", None), "data_dir", None)
        if data_dir:
            from pathlib import Path

            if (Path(data_dir).expanduser() / "zettelforge.db").exists():
                return _sqlite_shortest_path(
                    data_dir, from_type, from_value, to_type, to_value, max_depth
                )

    return get_knowledge_graph().shortest_path(from_type, from_value, to_type, to_value, max_depth)


def find_shortest_path(
    from_type: str,
    from_value: str,
    to_type: str,
    to_value: str,
    max_depth: int | None = None,
) -> list[dict] | None:
    """Find the undirected shortest path between two entities.

    Scoped Neo4j seam (AGE-117): when ``neo4j.pathfinding`` is enabled this
    routes the query to Neo4j (the one operation where it is ~20x faster than
    the default backend, which has no native shortest-path operator). Storage,
    recall, and traversal stay on the default backend regardless.

    Fail-loud + explicit-fallback: if Neo4j is unreachable and ``neo4j.fallback``
    is false (default), the error propagates. If fallback is true, it logs
    loudly and degrades to the default backend's BFS path-finding. When
    pathfinding is disabled, the default backend answers directly.
    """
    from zettelforge.config import get_config

    cfg = get_config()
    if not cfg.neo4j.pathfinding:
        return _default_shortest_path(cfg, from_type, from_value, to_type, to_value, max_depth)

    from zettelforge.neo4j_knowledge_graph import Neo4jUnavailableError

    try:
        backend = _get_neo4j_path_backend()
        return backend.shortest_path(from_type, from_value, to_type, to_value, max_depth)
    except Neo4jUnavailableError:
        if cfg.neo4j.fallback:
            _logger.warning(
                "neo4j_pathfinding_unavailable_explicit_fallback",
                hint="ZETTELFORGE_NEO4J_FALLBACK=true",
            )
            return _default_shortest_path(cfg, from_type, from_value, to_type, to_value, max_depth)
        raise
