"""
Storage Backend ABC -- unified interface for JSONL and SQLite persistence.

Defines the abstract interface that all storage backends (JSONL, SQLite,
PostgreSQL) must implement.  Decouples the retrieval and memory-management
layers from the specific storage technology.

BLOCKER-2 fix: includes reindex_vector() for LanceDB sync.
BLOCKER-3 prep: KG edge methods accept note_id for provenance tracking.
"""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import AbstractContextManager, nullcontext
from typing import Any

from zettelforge.note_schema import MemoryNote


class BackendClosedError(RuntimeError):
    """Raised when an operation is attempted on a closed storage backend.

    Surfaces a clean, catchable signal during shutdown races (e.g. atexit
    drain running after close()) instead of an opaque AttributeError on a
    nil connection.
    """


class StorageBackend(ABC):
    """Abstract storage backend for ZettelForge persistence layer."""

    # ── Note Operations ──────────────────────────────────────────────────

    def write_transaction(self) -> AbstractContextManager[None]:
        """Group related writes on backends with transactional storage."""
        return nullcontext()

    @abstractmethod
    def write_note(self, note: MemoryNote) -> None:
        """Persist a new note.  Must assign note.id if empty."""
        raise NotImplementedError

    @abstractmethod
    def rewrite_note(self, note: MemoryNote) -> None:
        """Update an existing note in place (atomic)."""
        raise NotImplementedError

    def _rewrite_note(self, note: MemoryNote) -> None:
        """Support callers using the legacy MemoryStore update method."""
        self.rewrite_note(note)

    @abstractmethod
    def get_note_by_id(self, note_id: str) -> MemoryNote | None:
        """O(1) lookup by note ID."""
        raise NotImplementedError

    @abstractmethod
    def get_note_by_source_ref(self, source_ref: str) -> MemoryNote | None:
        """O(1) lookup by source_ref.  Returns None if not found."""
        raise NotImplementedError

    @abstractmethod
    def iterate_notes(self) -> Iterator[MemoryNote]:
        """Yield all notes.  Used by entity index rebuild, exports."""
        raise NotImplementedError

    @abstractmethod
    def get_notes_by_domain(self, domain: str) -> list[MemoryNote]:
        """All notes in a domain.  Used by vector retriever domain filter."""
        raise NotImplementedError

    @abstractmethod
    def get_recent_notes(self, limit: int = 10) -> list[MemoryNote]:
        """Most recent notes by created_at."""
        raise NotImplementedError

    @abstractmethod
    def count_notes(self) -> int:
        """Total note count."""
        raise NotImplementedError

    @abstractmethod
    def delete_note(self, note_id: str) -> bool:
        """Delete a note by ID.  Returns True if the note existed."""
        raise NotImplementedError

    def promote_consolidated(self, candidate: MemoryNote) -> bool:
        """Promote only the observed version. Never restore a missing or superseded row."""
        # A nontransactional backend must opt in with its own atomic update.
        # The default write_transaction is a no-op and cannot prevent lost writes.
        return False

    def update_memory_tier(self, note_id: str, tier: str) -> None:
        """Update only lifecycle metadata without rewriting a stale snapshot."""
        with self.write_transaction():
            note = self.get_note_by_id(note_id)
            if note is not None:
                note.metadata.memory_tier = tier
                self.rewrite_note(note)

    def mark_access_dirty(self, note_id: str) -> None:
        """Increment access count and update last_accessed timestamp.

        Concrete default that fetches the note, calls increment_access(),
        and rewrites it.  Backends can override for efficiency (e.g. a
        targeted SQL UPDATE instead of a full rewrite).
        """
        note = self.get_note_by_id(note_id)
        if note is None:
            return
        note.increment_access()
        self.rewrite_note(note)

    # ── Vector Index Sync (BLOCKER-2 fix) ────────────────────────────────

    @abstractmethod
    def reindex_vector(self, note_id: str, vector: list[float]) -> None:
        """Update a note's embedding vector and trigger LanceDB re-sync.

        Called by rebuild_index.py when re-embedding notes with a new model.
        Must update both the persistence layer and the LanceDB table.
        """
        raise NotImplementedError

    # ── Knowledge Graph Operations ───────────────────────────────────────

    @abstractmethod
    def add_kg_node(
        self,
        entity_type: str,
        entity_value: str,
        properties: dict | None = None,
    ) -> str:
        """Add or update a KG node.  Returns node_id."""
        raise NotImplementedError

    @abstractmethod
    def add_kg_edge(
        self,
        from_type: str,
        from_value: str,
        to_type: str,
        to_value: str,
        relationship: str,
        note_id: str | None = None,
        properties: dict | None = None,
    ) -> str:
        """Add a KG edge.  note_id tracks provenance (BLOCKER-3 fix).

        When note_id is provided, uniqueness is per
        (from, to, relationship, note_id) -- allowing multiple notes to
        independently assert the same relationship.
        """
        raise NotImplementedError

    @abstractmethod
    def get_kg_node(self, entity_type: str, entity_value: str) -> dict | None:
        """Lookup a KG node by type + value."""
        raise NotImplementedError

    @abstractmethod
    def get_kg_neighbors(
        self,
        entity_type: str,
        entity_value: str,
        relationship: str | None = None,
    ) -> list[dict]:
        """Get adjacent nodes via outgoing edges."""
        raise NotImplementedError

    @abstractmethod
    def traverse_kg(
        self,
        start_type: str,
        start_value: str,
        max_depth: int = 2,
    ) -> list[list[dict]]:
        """BFS/DFS traversal up to max_depth.  Returns list of paths."""
        raise NotImplementedError

    @abstractmethod
    def get_entity_timeline(self, entity_type: str, entity_value: str) -> list[dict]:
        """Get temporal timeline of states for an entity."""
        raise NotImplementedError

    @abstractmethod
    def get_changes_since(self, timestamp: str) -> list[dict]:
        """Get all entity changes since a given ISO-8601 timestamp."""
        raise NotImplementedError

    @abstractmethod
    def get_kg_node_by_id(self, node_id: str) -> dict | None:
        """Lookup a KG node by its internal node_id.

        Needed by provenance_chain() which accesses nodes by ID directly.
        """
        raise NotImplementedError

    def get_recent_notes_by_domain(self, domain: str, limit: int) -> list[MemoryNote]:
        """Most recent notes in a domain (newest first), capped at limit.

        Concrete default delegates to get_notes_by_domain; backends with
        indexed storage should override with a bounded query.
        """
        notes = self.get_notes_by_domain(domain)
        notes.sort(key=lambda n: getattr(n, "created_at", "") or "", reverse=True)
        return notes[: max(0, int(limit))]

    def get_kg_edges_from(self, node_id: str) -> list[dict]:
        """Outgoing KG edges from a node, by internal node_id.

        Read path for scoped graph traversal (GraphRetriever via
        StoreGraphSource). Concrete backends must override; the default
        fails loud rather than silently returning an empty graph.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not implement get_kg_edges_from()"
        )

    def add_temporal_edge(
        self,
        from_type: str,
        from_value: str,
        to_type: str,
        to_value: str,
        relationship: str,
        timestamp: str,
        properties: dict | None = None,
    ) -> str:
        """Add a temporal edge with timestamp baked into properties.

        Concrete default that delegates to add_kg_edge() with the
        timestamp merged into the properties dict.
        """
        props = dict(properties or {})
        props["timestamp"] = timestamp
        return self.add_kg_edge(
            from_type, from_value, to_type, to_value, relationship, properties=props
        )

    @abstractmethod
    def get_causal_edges(
        self,
        entity_type: str,
        entity_value: str,
        max_depth: int = 3,
        max_visited: int = 50,
        *,
        max_tlp: str | None = None,
    ) -> list[dict]:
        """BFS over outgoing causal edges — traces forward from cause to effects."""
        raise NotImplementedError

    @abstractmethod
    def get_incoming_causal(
        self,
        entity_type: str,
        entity_value: str,
        max_depth: int = 3,
        max_visited: int = 50,
        *,
        max_tlp: str | None = None,
    ) -> list[dict]:
        """BFS over incoming causal edges — traces back to root causes."""
        raise NotImplementedError

    # ── Entity Index Operations ──────────────────────────────────────────

    @abstractmethod
    def add_entity_mapping(self, entity_type: str, entity_value: str, note_id: str) -> None:
        """Map an entity occurrence to a note ID."""
        raise NotImplementedError

    @abstractmethod
    def remove_entity_mappings_for_note(self, note_id: str) -> None:
        """Remove all entity mappings for a given note."""
        raise NotImplementedError

    @abstractmethod
    def get_note_ids_for_entity(self, entity_type: str, entity_value: str) -> list[str]:
        """Get note IDs associated with an entity."""
        raise NotImplementedError

    @abstractmethod
    def search_entities(self, query: str, limit: int = 10) -> dict[str, list[str]]:
        """Prefix search across entity types.  Returns type -> matching values."""
        raise NotImplementedError

    # ── Lifecycle ────────────────────────────────────────────────────────

    @abstractmethod
    def initialize(self) -> None:
        """Perform any one-time setup (create tables, warm caches, etc.)."""
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        """Flush pending writes and release resources."""
        raise NotImplementedError

    def health_check(self) -> dict[str, Any]:
        """Return backend health status.  Override for richer diagnostics."""
        return {"status": "ok", "backend": self.__class__.__name__}

    @abstractmethod
    def export_snapshot(self, output_path: str) -> None:
        """Export full state for backup / cold storage."""
        raise NotImplementedError
