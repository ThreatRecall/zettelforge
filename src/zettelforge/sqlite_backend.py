"""
SQLite Storage Backend — WAL mode, full StorageBackend ABC implementation.

Replaces JSONL persistence with SQLite for notes, knowledge graph, and entity
index.  WAL mode provides concurrent reads during writes.  Each MemoryNote is
stored as individual columns (not a JSON blob) for direct SQL queryability.

WARNING-3: synchronous=NORMAL means the last transaction before an OS crash
(power failure, kernel panic) may be lost.  Application-level crashes are safe.
"""

import contextlib
import json
import os
import re
import sqlite3
import threading
import uuid
from collections import defaultdict, deque
from collections.abc import Iterator
from dataclasses import asdict
from datetime import UTC, datetime
from operator import itemgetter
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from zettelforge.enrichment_ledger import EnrichmentJobRecord
from zettelforge.note_schema import (
    Content,
    DetectionMeta,
    Embedding,
    Links,
    MemoryNote,
    Metadata,
    Semantic,
    VulnerabilityMeta,
    is_note_expired,
)
from zettelforge.ocsf import log_file_activity
from zettelforge.storage_backend import BackendClosedError, StorageBackend

# ---------------------------------------------------------------------------
# Schema DDL
# ---------------------------------------------------------------------------

_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    content_raw TEXT NOT NULL,
    content_source_type TEXT DEFAULT 'conversation',
    content_source_ref TEXT DEFAULT '',
    content_previous_raw TEXT,
    context TEXT DEFAULT '',
    keywords TEXT DEFAULT '[]',
    tags TEXT DEFAULT '[]',
    entities TEXT DEFAULT '[]',
    embedding_vector TEXT DEFAULT '[]',
    embedding_model TEXT DEFAULT '',
    embedding_hash TEXT DEFAULT '',
    embedding_dimensions INTEGER DEFAULT 768,
    domain TEXT DEFAULT 'general',
    tier TEXT DEFAULT 'B',
    importance REAL DEFAULT 5,
    confidence REAL DEFAULT 1.0,
    access_count INTEGER DEFAULT 0,
    last_accessed TEXT,
    tlp TEXT DEFAULT '',
    stix_confidence INTEGER DEFAULT -1,
    persistence_semantics TEXT DEFAULT 'memory',
    ttl_anchor TEXT,
    ttl INTEGER,
    evolution_count INTEGER DEFAULT 0,
    superseded_by TEXT DEFAULT '',
    supersedes TEXT DEFAULT '[]',
    related TEXT DEFAULT '[]',
    causal_chain TEXT DEFAULT '[]',
    version INTEGER DEFAULT 1,
    evolved_from TEXT,
    evolved_by TEXT DEFAULT '[]',
    vuln_meta TEXT DEFAULT NULL,
    detection_meta TEXT DEFAULT NULL,
    salience_score REAL DEFAULT 0.5,
    salience_breakdown TEXT DEFAULT '{}',
    last_salience_update TEXT DEFAULT NULL,
    reinforcement_counter INTEGER DEFAULT 0,
    memory_tier TEXT DEFAULT 'warm'
);

CREATE INDEX IF NOT EXISTS idx_notes_domain_recent ON notes(domain, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notes_source_ref ON notes(content_source_ref)
    WHERE content_source_ref != '';
CREATE INDEX IF NOT EXISTS idx_notes_created_at ON notes(created_at);

CREATE TABLE IF NOT EXISTS kg_nodes (
    node_id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_value TEXT NOT NULL,
    properties TEXT DEFAULT '{}',
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(entity_type, entity_value)
);
CREATE INDEX IF NOT EXISTS idx_kg_nodes_type_value
    ON kg_nodes(entity_type, entity_value);

CREATE TABLE IF NOT EXISTS kg_edges (
    edge_id TEXT PRIMARY KEY,
    from_node_id TEXT NOT NULL,
    to_node_id TEXT NOT NULL,
    relationship TEXT NOT NULL,
    edge_type TEXT DEFAULT 'heuristic',
    note_id TEXT DEFAULT '',
    properties TEXT DEFAULT '{}',
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(from_node_id, to_node_id, relationship, note_id)
);
CREATE INDEX IF NOT EXISTS idx_kg_edges_from ON kg_edges(from_node_id);
CREATE INDEX IF NOT EXISTS idx_kg_edges_to ON kg_edges(to_node_id);
CREATE INDEX IF NOT EXISTS idx_kg_edges_rel ON kg_edges(relationship);
CREATE INDEX IF NOT EXISTS idx_kg_edges_type ON kg_edges(edge_type);
CREATE INDEX IF NOT EXISTS idx_kg_candidate_note ON kg_edges(note_id) WHERE edge_type='candidate';

-- A suggestion points into one exact document. A metadata-only update
-- preserves it, but new evidence requires fresh extraction and review.
CREATE TRIGGER IF NOT EXISTS invalidate_relationship_candidates
AFTER UPDATE OF content_raw, content_source_ref, content_source_type, domain ON notes
WHEN OLD.content_raw IS NOT NEW.content_raw OR OLD.domain IS NOT NEW.domain
    OR OLD.content_source_ref IS NOT NEW.content_source_ref
    OR OLD.content_source_type IS NOT NEW.content_source_type
BEGIN
    DELETE FROM kg_edges WHERE note_id=OLD.id AND edge_type='candidate';
END;

CREATE TABLE IF NOT EXISTS entity_index (
    entity_type TEXT NOT NULL,
    entity_value TEXT NOT NULL,
    note_id TEXT NOT NULL,
    PRIMARY KEY(entity_type, entity_value, note_id)
);
CREATE INDEX IF NOT EXISTS idx_entity_lookup
    ON entity_index(entity_type, entity_value);
CREATE INDEX IF NOT EXISTS idx_entity_note ON entity_index(note_id);

CREATE TABLE IF NOT EXISTS enrichment_jobs (
    job_id TEXT PRIMARY KEY,
    note_id TEXT NOT NULL,
    job_type TEXT NOT NULL,
    state TEXT NOT NULL,
    attempt_count INTEGER DEFAULT 0,
    last_error_code TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    domain TEXT DEFAULT '',
    content_len INTEGER DEFAULT 0,
    owner_id TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_enrichment_jobs_state
    ON enrichment_jobs(state);
CREATE INDEX IF NOT EXISTS idx_enrichment_jobs_note
    ON enrichment_jobs(note_id);
CREATE INDEX IF NOT EXISTS idx_enrichment_jobs_created
    ON enrichment_jobs(created_at);
"""


# ---------------------------------------------------------------------------
# Helpers: MemoryNote <-> row
# ---------------------------------------------------------------------------


def _note_to_row(note: MemoryNote) -> dict:
    """Serialize a MemoryNote into a flat dict suitable for INSERT."""
    return {
        "id": note.id,
        "created_at": note.created_at,
        "updated_at": note.updated_at,
        "content_raw": note.content.raw,
        "content_source_type": note.content.source_type,
        "content_source_ref": note.content.source_ref or "",
        "content_previous_raw": note.content.previous_raw,
        "context": note.semantic.context,
        "keywords": json.dumps(note.semantic.keywords),
        "tags": json.dumps(note.semantic.tags),
        "entities": json.dumps(note.semantic.entities),
        "embedding_vector": json.dumps(note.embedding.vector),
        "embedding_model": note.embedding.model,
        "embedding_hash": note.embedding.input_hash,
        "embedding_dimensions": note.embedding.dimensions,
        "domain": note.metadata.domain,
        "tier": note.metadata.tier,
        "importance": float(note.metadata.importance),
        "confidence": note.metadata.confidence,
        "access_count": note.metadata.access_count,
        "last_accessed": note.metadata.last_accessed,
        "tlp": note.metadata.tlp,
        "stix_confidence": note.metadata.stix_confidence,
        "persistence_semantics": note.metadata.persistence_semantics,
        "ttl_anchor": note.metadata.ttl_anchor,
        "ttl": note.metadata.ttl,
        "evolution_count": note.metadata.evolution_count,
        "superseded_by": note.links.superseded_by or "",
        "supersedes": json.dumps(note.links.supersedes),
        "related": json.dumps(note.links.related),
        "causal_chain": json.dumps(note.links.causal_chain),
        "version": note.version,
        "evolved_from": note.evolved_from,
        "evolved_by": json.dumps(note.evolved_by),
        "vuln_meta": json.dumps(note.metadata.vuln.model_dump()) if note.metadata.vuln else None,
        "detection_meta": (
            json.dumps(asdict(note.metadata.detection))
            if note.metadata.detection is not None
            else None
        ),
        "salience_score": note.metadata.salience_score,
        "salience_breakdown": json.dumps(note.metadata.salience_breakdown),
        "last_salience_update": note.metadata.last_salience_update,
        "reinforcement_counter": note.metadata.reinforcement_counter,
        "memory_tier": note.metadata.memory_tier,
    }


# Reuse the compiled float parser for every hydration, including recent-note
# calibration windows. No reference text or vector data is retained by it.
_VECTOR_JSON = TypeAdapter(list[float])


def _row_to_note(row: sqlite3.Row) -> MemoryNote:
    """Deserialize a sqlite3.Row into a MemoryNote."""
    r = dict(row)
    superseded_by = r.get("superseded_by") or None
    if superseded_by == "":
        superseded_by = None

    return MemoryNote(
        id=r["id"],
        version=r.get("version", 1),
        created_at=r["created_at"],
        updated_at=r.get("updated_at") or r["created_at"],
        evolved_from=r.get("evolved_from"),
        evolved_by=json.loads(r.get("evolved_by") or "[]"),
        content=Content(
            raw=r["content_raw"] or "",
            source_type=r.get("content_source_type") or "conversation",
            source_ref=r.get("content_source_ref") or "",
            previous_raw=r.get("content_previous_raw"),
        ),
        semantic=Semantic(
            context=r.get("context") or "",
            keywords=json.loads(r.get("keywords") or "[]"),
            tags=json.loads(r.get("tags") or "[]"),
            entities=json.loads(r.get("entities") or "[]"),
        ),
        embedding=Embedding(
            model=r.get("embedding_model") or "nomic-ai/nomic-embed-text-v1.5-Q",
            vector=_VECTOR_JSON.validate_json(r.get("embedding_vector") or "[]"),
            dimensions=r.get("embedding_dimensions") or 768,
            input_hash=r.get("embedding_hash") or "",
        ),
        links=Links(
            related=json.loads(r.get("related") or "[]"),
            superseded_by=superseded_by,
            supersedes=json.loads(r.get("supersedes") or "[]"),
            causal_chain=json.loads(r.get("causal_chain") or "[]"),
        ),
        metadata=Metadata(
            access_count=r.get("access_count") or 0,
            last_accessed=r.get("last_accessed"),
            evolution_count=r.get("evolution_count") or 0,
            confidence=r["confidence"] if r.get("confidence") is not None else 1.0,
            ttl=r.get("ttl"),
            domain=r.get("domain") or "general",
            persistence_semantics=r.get("persistence_semantics") or "memory",
            ttl_anchor=r.get("ttl_anchor"),
            tier=r.get("tier") or "B",
            importance=int(r.get("importance") or 5),
            tlp=r.get("tlp") or "",
            stix_confidence=r["stix_confidence"] if r.get("stix_confidence") is not None else -1,
            vuln=VulnerabilityMeta(**json.loads(r["vuln_meta"])) if r.get("vuln_meta") else None,
            detection=(
                DetectionMeta(**json.loads(r["detection_meta"]))
                if r.get("detection_meta")
                else None
            ),
            salience_score=(
                float(r["salience_score"]) if r.get("salience_score") is not None else 0.5
            ),
            salience_breakdown=json.loads(r.get("salience_breakdown") or "{}"),
            last_salience_update=r.get("last_salience_update"),
            reinforcement_counter=(
                int(r["reinforcement_counter"]) if r.get("reinforcement_counter") is not None else 0
            ),
            memory_tier=r.get("memory_tier") or "warm",
        ),
    )


# ---------------------------------------------------------------------------
# SQLiteBackend
# ---------------------------------------------------------------------------

# Column names for INSERT (must match _note_to_row keys)
_NOTE_COLUMNS = [
    "id",
    "created_at",
    "updated_at",
    "content_raw",
    "content_source_type",
    "content_source_ref",
    "content_previous_raw",
    "context",
    "keywords",
    "tags",
    "entities",
    "embedding_vector",
    "embedding_model",
    "embedding_hash",
    "embedding_dimensions",
    "domain",
    "tier",
    "importance",
    "confidence",
    "access_count",
    "last_accessed",
    "tlp",
    "stix_confidence",
    "persistence_semantics",
    "ttl_anchor",
    "ttl",
    "evolution_count",
    "superseded_by",
    "supersedes",
    "related",
    "causal_chain",
    "version",
    "evolved_from",
    "evolved_by",
    "vuln_meta",
    "detection_meta",
    "salience_score",
    "salience_breakdown",
    "last_salience_update",
    "reinforcement_counter",
    "memory_tier",
]

# SQL names come from the static column list. Values use named parameters.
_INSERT_NOTE_SQL = (
    f"INSERT INTO notes ({', '.join(_NOTE_COLUMNS)}) "  # noqa: S608
    f"VALUES ({', '.join(':' + name for name in _NOTE_COLUMNS)})"
)
_CREATE_NOTE_SQL = _INSERT_NOTE_SQL + " ON CONFLICT(id) DO NOTHING"
_UPSERT_NOTE_SQL = (
    _INSERT_NOTE_SQL
    + " ON CONFLICT(id) DO UPDATE SET "
    + ", ".join(f"{name} = excluded.{name}" for name in _NOTE_COLUMNS if name != "id")
)


_CANDIDATE_NODE = json.dumps({"_candidate_only": True})


class SQLiteBackend(StorageBackend):
    """SQLite-backed storage with WAL mode for ZettelForge."""

    def __init__(
        self,
        db_path: str | None = None,
        data_dir: str | Path | None = None,
    ) -> None:
        from zettelforge.memory_store import get_default_data_dir

        if data_dir is not None:
            self.db_path = str(Path(data_dir) / "zettelforge.db")
        else:
            self.db_path = db_path or str(get_default_data_dir() / "zettelforge.db")
        self._conn: sqlite3.Connection | None = None
        self._fts_available: bool = False
        self._write_lock = threading.RLock()
        self._writing = False

    def _check_open(self) -> sqlite3.Connection:
        # Call inside _write_lock. Surfaces close()/never-initialized as a
        # clean BackendClosedError instead of AttributeError on None.
        if self._conn is None:
            raise BackendClosedError(f"SQLiteBackend({self.db_path}) is closed")
        return self._conn

    _FTS_SCHEMA_VERSION = "2"
    # Strip trailing prose delimiters (e.g., sentence-ending periods or single
    # colons) while preserving internal artifact punctuation (e.g., svchost.exe,
    # 185.220.101.4, Global\Mutex_1, --silent-boot, 2001:db8::).
    _FTS_TRAILING_DELIM_RE = re.compile(r"""(?<!:):(?=\s|$|[)\]}"'])|[.,;!?]+(?=\s|$|[)\]}"'])""")

    @classmethod
    def _normalize_fts_text(cls, text: str) -> str:
        """Normalize prose boundary delimiters consistently for FTS5 index & query."""
        if not text:
            return ""
        return cls._FTS_TRAILING_DELIM_RE.sub("", text)

    def _init_fts(self, conn: sqlite3.Connection) -> bool:
        """Create and backfill the CTI-friendly FTS5 virtual table if supported."""
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
                    note_id UNINDEXED,
                    content_raw,
                    context,
                    keywords,
                    entities,
                    tokenize="unicode61 tokenchars '._-:/\\\\'"
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes_fts_map (
                    note_id TEXT PRIMARY KEY,
                    fts_rowid INTEGER UNIQUE NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes_fts_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            meta_row = conn.execute(
                "SELECT value FROM notes_fts_meta WHERE key = 'schema_version'"
            ).fetchone()
            current_ver = meta_row[0] if meta_row is not None else ""
            note_count = conn.execute("SELECT count(*) FROM notes").fetchone()[0]
            fts_count = conn.execute("SELECT count(*) FROM notes_fts").fetchone()[0]
            map_count = conn.execute("SELECT count(*) FROM notes_fts_map").fetchone()[0]

            needs_rebuild = (
                current_ver != self._FTS_SCHEMA_VERSION
                or fts_count != note_count
                or map_count != note_count
            )
            if needs_rebuild:
                conn.execute("DELETE FROM notes_fts")
                conn.execute("DELETE FROM notes_fts_map")
                if note_count > 0:
                    rows = conn.execute(
                        "SELECT id, content_raw, context, keywords, entities FROM notes"
                    ).fetchall()
                    for r in rows:
                        cur = conn.execute(
                            "INSERT INTO notes_fts "
                            "(note_id, content_raw, context, keywords, entities) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (
                                r[0],
                                self._normalize_fts_text(r[1] or ""),
                                self._normalize_fts_text(r[2] or ""),
                                self._normalize_fts_text(r[3] or ""),
                                self._normalize_fts_text(r[4] or ""),
                            ),
                        )
                        conn.execute(
                            "INSERT OR REPLACE INTO notes_fts_map (note_id, fts_rowid) "
                            "VALUES (?, ?)",
                            (r[0], cur.lastrowid),
                        )
                conn.execute(
                    "INSERT OR REPLACE INTO notes_fts_meta (key, value) "
                    "VALUES ('schema_version', ?)",
                    (self._FTS_SCHEMA_VERSION,),
                )
            return True
        except sqlite3.OperationalError:
            return False

    def _sync_fts_row(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        """Upsert a note's lexical index row in O(1) via notes_fts_map."""
        if not self._fts_available:
            return
        note_id = row["id"]
        norm_values = (
            self._normalize_fts_text(str(row["content_raw"] or "")),
            self._normalize_fts_text(str(row["context"] or "")),
            self._normalize_fts_text(str(row["keywords"] or "")),
            self._normalize_fts_text(str(row["entities"] or "")),
        )
        existing = conn.execute(
            "SELECT fts_rowid FROM notes_fts_map WHERE note_id = ?",
            (note_id,),
        ).fetchone()
        if existing is not None:
            fts_rowid = existing[0]
            conn.execute("DELETE FROM notes_fts WHERE rowid = ?", (fts_rowid,))
            conn.execute(
                "INSERT INTO notes_fts "
                "(rowid, note_id, content_raw, context, keywords, entities) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (fts_rowid, note_id, *norm_values),
            )
        else:
            cur = conn.execute(
                "INSERT INTO notes_fts "
                "(note_id, content_raw, context, keywords, entities) "
                "VALUES (?, ?, ?, ?, ?)",
                (note_id, *norm_values),
            )
            conn.execute(
                "INSERT OR REPLACE INTO notes_fts_map (note_id, fts_rowid) VALUES (?, ?)",
                (note_id, cur.lastrowid),
            )

    def _delete_fts_row(self, conn: sqlite3.Connection, note_id: str) -> None:
        """Delete a note's lexical index row in O(1) via notes_fts_map."""
        if not self._fts_available:
            return
        existing = conn.execute(
            "SELECT fts_rowid FROM notes_fts_map WHERE note_id = ?",
            (note_id,),
        ).fetchone()
        if existing is not None:
            conn.execute("DELETE FROM notes_fts WHERE rowid = ?", (existing[0],))
            conn.execute("DELETE FROM notes_fts_map WHERE note_id = ?", (note_id,))

    # ── Lifecycle ───────────────────────────────────────────────────────

    def initialize(self) -> None:
        """Create connection, enable WAL, create tables. Idempotent."""
        with self._write_lock:
            if self._conn is not None:
                return
            os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            from zettelforge.governance_validator import tlp_allowed

            conn.row_factory = sqlite3.Row
            conn.create_function("tlp_allowed", 2, tlp_allowed, deterministic=True)
            # Wall time is an input to TTL validity.
            conn.create_function("is_note_expired", 4, is_note_expired)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.executescript(_SCHEMA_DDL)
            existing_columns = {row[1] for row in conn.execute("PRAGMA table_info(notes)")}
            migrations = (
                ("detection_meta", "TEXT DEFAULT NULL"),
                ("salience_score", "REAL DEFAULT 0.5"),
                ("salience_breakdown", "TEXT DEFAULT '{}'"),
                ("last_salience_update", "TEXT DEFAULT NULL"),
                ("reinforcement_counter", "INTEGER DEFAULT 0"),
                ("memory_tier", "TEXT DEFAULT 'warm'"),
            )
            for col_name, col_def in migrations:
                if col_name not in existing_columns:
                    conn.execute(f"ALTER TABLE notes ADD COLUMN {col_name} {col_def}")
            ej_columns = {row[1] for row in conn.execute("PRAGMA table_info(enrichment_jobs)")}
            if "owner_id" not in ej_columns:
                conn.execute("ALTER TABLE enrichment_jobs ADD COLUMN owner_id TEXT DEFAULT ''")
            self._fts_available = self._init_fts(conn)
            conn.commit()
            self._conn = conn

    def close(self) -> None:
        """Checkpoint WAL and close. Idempotent; safe to call from atexit."""
        with self._write_lock:
            conn = self._conn
            if conn is None:
                return
            self._conn = None
            with contextlib.suppress(Exception):
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.close()

    def health_check(self) -> dict[str, Any]:
        if self._conn is None:
            return {
                "status": "closed",
                "backend": "SQLiteBackend",
                "db_path": self.db_path,
                "note_count": -1,
            }
        return {
            "status": "ok",
            "backend": "SQLiteBackend",
            "db_path": self.db_path,
            "note_count": self.count_notes(),
            "fts5_enabled": self._fts_available,
        }

    # ── Note Operations ─────────────────────────────────────────────────

    @contextlib.contextmanager
    def write_transaction(self) -> Iterator[None]:
        """Serialize writers and roll back the whole batch if any projection fails."""
        with self._write_lock:
            conn = self._check_open()
            if self._writing:
                yield
                return
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                self._writing = True
                try:
                    yield
                finally:
                    self._writing = False

    def write_note(self, note: MemoryNote) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        now_utc = now.isoformat()
        if not note.created_at:
            note.created_at = now_utc
        if not note.updated_at:
            note.updated_at = now_utc

        row = _note_to_row(note)
        with self.write_transaction():
            conn = self._check_open()
            if note.id:
                # Explicit IDs are used for imports and intentional updates.
                conn.execute(_UPSERT_NOTE_SQL, row)
            else:
                # Never allow a generated ID to overwrite another observation.
                for _ in range(5):
                    row["id"] = f"note_{now:%Y%m%d_%H%M%S}_{uuid.uuid4().hex}"
                    if conn.execute(_CREATE_NOTE_SQL, row).rowcount == 1:
                        break
                else:
                    raise sqlite3.IntegrityError("Unable to allocate a unique note ID")
            self._sync_fts_row(conn, row)
        note.id = row["id"]
        log_file_activity(self.db_path, "Create", actor="SQLiteBackend.write_note", note_id=note.id)

    def rewrite_note(self, note: MemoryNote) -> None:
        note.updated_at = datetime.now(UTC).replace(tzinfo=None).isoformat()
        row = _note_to_row(note)
        with self.write_transaction():
            conn = self._check_open()
            conn.execute(_UPSERT_NOTE_SQL, row)
            self._sync_fts_row(conn, row)
        log_file_activity(
            self.db_path, "Update", actor="SQLiteBackend.rewrite_note", note_id=note.id
        )

    def get_note_by_id(self, note_id: str) -> MemoryNote | None:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,))
            row = cur.fetchone()
        if row is None:
            return None
        return _row_to_note(row)

    def get_note_by_source_ref(self, source_ref: str) -> MemoryNote | None:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT * FROM notes WHERE content_source_ref = ? LIMIT 1",
                (source_ref,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return _row_to_note(row)

    def iterate_notes(self) -> Iterator[MemoryNote]:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute("SELECT * FROM notes")
        while True:
            with self._write_lock:
                self._check_open()
                rows = cur.fetchmany(100)
            if not rows:
                break
            for row in rows:
                yield _row_to_note(row)

    def get_notes_by_domain(self, domain: str) -> list[MemoryNote]:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute("SELECT * FROM notes WHERE domain = ?", (domain,))
            rows = cur.fetchall()
        return [_row_to_note(r) for r in rows]

    def get_recent_notes(self, limit: int = 10) -> list[MemoryNote]:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute("SELECT * FROM notes ORDER BY created_at DESC LIMIT ?", (limit,))
            rows = cur.fetchall()
        return [_row_to_note(r) for r in rows]

    def get_recent_notes_by_domain(self, domain: str, limit: int) -> list[MemoryNote]:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT * FROM notes WHERE domain = ? ORDER BY created_at DESC LIMIT ?",
                (domain, limit),
            )
            rows = cur.fetchall()
        return [_row_to_note(r) for r in rows]

    def count_notes(self) -> int:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute("SELECT COUNT(*) FROM notes")
            return int(cur.fetchone()[0])

    def search_lexical(
        self,
        query: str,
        *,
        domain: str | None = None,
        k: int = 10,
        exclude_superseded: bool = False,
        max_tlp: str | None = None,
        include_expired: bool = False,
    ) -> list[tuple[MemoryNote, float]]:
        """BM25 lexical search over ``notes_fts`` preserving CTI tokens.

        Returns ``list[(MemoryNote, positive_bm25_score)]`` sorted descending.
        Safely quotes query tokens so CTI artifacts (``CVE-2024-3094``,
        ``HKLM\\Software\\Run``, ``Global\\Mutex_1``, flags) never cause FTS5
        syntax errors.
        """
        if not self._fts_available or not query or not query.strip():
            return []

        normalized_query = self._normalize_fts_text(query)
        raw_tokens = [tok.strip(" ,;()[]{}\"'") for tok in normalized_query.split()]
        tokens = [t for t in raw_tokens if len(t) >= 2]
        if not tokens:
            return []

        fts_expr = " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens[:24])
        safe_k = max(1, int(k))

        with self._write_lock:
            conn = self._check_open()
            try:
                cur = conn.execute(
                    """
                    SELECT n.*, bm25(notes_fts) AS rank_score
                    FROM notes_fts
                    JOIN notes n ON n.id = notes_fts.note_id
                    WHERE notes_fts MATCH :query
                      AND (:domain IS NULL OR n.domain = :domain)
                      AND (:history OR COALESCE(n.superseded_by, '') = '')
                      AND (:ceiling IS NULL OR tlp_allowed(n.tlp, :ceiling))
                      AND (:expired OR n.persistence_semantics = 'knowledge' OR NOT
                           is_note_expired(n.persistence_semantics, n.ttl_anchor, n.created_at, n.updated_at))
                    ORDER BY notes_fts.rank ASC
                    LIMIT :limit
                    """,
                    {
                        "query": fts_expr,
                        "domain": domain or None,
                        "history": not exclude_superseded,
                        "expired": include_expired,
                        "ceiling": max_tlp or None,
                        "limit": safe_k,
                    },
                )
                rows = cur.fetchall()
            except sqlite3.OperationalError:
                return []

        results: list[tuple[MemoryNote, float]] = []
        for row in rows:
            raw_rank = float(row["rank_score"])
            positive_score = max(1e-6, -raw_rank) if raw_rank < 0.0 else 1.0 / (1.0 + raw_rank)
            results.append((_row_to_note(row), positive_score))
        results.sort(key=lambda pair: pair[1], reverse=True)
        return results

    def delete_note(self, note_id: str) -> bool:
        with self.write_transaction():
            conn = self._check_open()
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            if not cur.rowcount:
                # Structured claims may refer to an external source identifier
                # with no corresponding local note.
                return False
            conn.execute(
                "WITH target AS (SELECT node_id FROM kg_nodes "
                "WHERE entity_type = 'note' AND entity_value = :note_id) "
                "DELETE FROM kg_edges WHERE note_id = :note_id "
                "OR from_node_id IN target OR to_node_id IN target",
                {"note_id": note_id},
            )
            conn.execute(
                "DELETE FROM kg_nodes WHERE entity_type = 'note' AND entity_value = ?",
                (note_id,),
            )
            self.remove_entity_mappings_for_note(note_id)
            self._delete_fts_row(conn, note_id)
        log_file_activity(
            self.db_path, "Delete", actor="SQLiteBackend.delete_note", note_id=note_id
        )
        return True

    def promote_consolidated(self, candidate: MemoryNote) -> bool:
        """Set only the epistemic tier if the evidence and its eligibility still match.

        An explicit-ID edit can retain both the version and the update timestamp.
        Compare the actual eligibility fields in the same statement as the write.
        """
        meta = candidate.metadata
        with self.write_transaction():
            conn = self._check_open()
            changed = conn.execute(
                """UPDATE notes SET tier = 'A'
                   WHERE id = ? AND version = ? AND created_at = ? AND updated_at IS ?
                   AND content_raw = ? AND domain = ? AND tlp IS ? AND tier = ?
                   AND persistence_semantics IS ? AND ttl_anchor IS ? AND ttl IS ?
                   AND COALESCE(superseded_by, '') = ''""",
                (
                    candidate.id,
                    candidate.version,
                    candidate.created_at,
                    candidate.updated_at,
                    candidate.content.raw,
                    meta.domain,
                    meta.tlp,
                    meta.tier,
                    meta.persistence_semantics,
                    meta.ttl_anchor,
                    meta.ttl,
                ),
            )
            return changed.rowcount == 1

    def update_memory_tier(self, note_id: str, tier: str) -> None:
        with self.write_transaction():
            conn = self._check_open()
            conn.execute("UPDATE notes SET memory_tier = ? WHERE id = ?", (tier, note_id))

    def mark_access_dirty(self, note_id: str) -> None:
        """Targeted UPDATE for access tracking — avoids full note rewrite."""
        now = datetime.now(UTC).replace(tzinfo=None).isoformat()
        with self.write_transaction():
            conn = self._check_open()
            conn.execute(
                "UPDATE notes SET access_count = access_count + 1, last_accessed = ? WHERE id = ?",
                (now, note_id),
            )

    # ── Enrichment Job Ledger ────────────────────────────────────────────

    def create_enrichment_job(
        self,
        record: EnrichmentJobRecord,
        *,
        owner_id: str = "",
    ) -> None:
        """Persist a queued deferred-enrichment job record.

        The ledger stores bounded metadata only.  Job payloads remain in the
        in-process queue for this RFC-018 foundation slice.
        """
        with self._write_lock:
            conn = self._check_open()
            conn.execute(
                """
                INSERT INTO enrichment_jobs
                (job_id, note_id, job_type, state, attempt_count, last_error_code,
                 created_at, started_at, finished_at, domain, content_len, owner_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO NOTHING
                """,
                (
                    record.job_id,
                    record.note_id,
                    record.job_type,
                    record.state,
                    record.attempt_count,
                    record.last_error_code,
                    record.created_at,
                    record.started_at,
                    record.finished_at,
                    record.domain,
                    record.content_len,
                    owner_id,
                ),
            )
            conn.commit()

    @staticmethod
    def _is_owner_alive(owner_id: str, active_owners: set[str] | None = None) -> bool:
        """Return True if ``owner_id`` belongs to a live worker/process."""
        if not owner_id:
            return False
        if active_owners is not None and owner_id in active_owners:
            return True
        if owner_id.startswith(f"pid:{os.getpid()}:"):
            # Same process, not in active_owners -> manager was closed/dropped
            return False
        if owner_id.startswith("pid:"):
            parts = owner_id.split(":", 2)
            try:
                pid = int(parts[1])
                os.kill(pid, 0)
                return True
            except ProcessLookupError:
                return False
            except (PermissionError, OSError):
                return True
            except (IndexError, ValueError):
                return False
        return False

    def claim_enrichment_jobs(
        self,
        owner_id: str,
        *,
        active_owners: set[str] | None = None,
        limit: int = 200,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Atomically claim abandoned ``queued``/``running`` jobs oldest-first.

        Returns ``(claimed_rows, has_more)``. Jobs currently owned by an active
        manager in ``active_owners`` (or another live PID) are skipped so
        concurrent managers on the same database never execute a job twice.
        """
        safe_limit = max(1, min(int(limit), 1000))
        claimed: list[dict[str, Any]] = []
        has_more = False
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                """
                SELECT * FROM enrichment_jobs
                WHERE state IN ('queued', 'running')
                ORDER BY created_at ASC, rowid ASC
                """
            )
            rows = cur.fetchall()
            for row in rows:
                current_owner = str(row["owner_id"] or "")
                if current_owner == owner_id or self._is_owner_alive(current_owner, active_owners):
                    continue
                if len(claimed) >= safe_limit:
                    has_more = True
                    break
                upd = conn.execute(
                    """
                    UPDATE enrichment_jobs
                    SET owner_id = ?
                    WHERE job_id = ?
                      AND state IN ('queued', 'running')
                      AND COALESCE(owner_id, '') = ?
                    """,
                    (owner_id, row["job_id"], current_owner),
                )
                if upd.rowcount == 1:
                    row_dict = dict(row)
                    row_dict["owner_id"] = owner_id
                    claimed.append(row_dict)
            if claimed:
                conn.commit()
        return claimed, has_more

    def release_enrichment_job_claim(self, job_id: str, *, owner_id: str) -> None:
        """Release a claimed job back to unclaimed when the local queue is full."""
        with self._write_lock:
            conn = self._check_open()
            conn.execute(
                """
                UPDATE enrichment_jobs
                SET owner_id = ''
                WHERE job_id = ? AND owner_id = ? AND state IN ('queued', 'running')
                """,
                (job_id, owner_id),
            )
            conn.commit()

    def mark_enrichment_job_running(
        self,
        job_id: str,
        *,
        owner_id: str | None = None,
    ) -> bool:
        """Mark a job as running and increment its attempt count if owned/present.

        Returns ``False`` only when a ledger row exists for ``job_id`` and is
        either already terminal or owned by a different worker. When no ledger
        row exists (e.g., direct in-memory queue injection), returns ``True``.
        """
        now = datetime.now(UTC).isoformat()
        with self._write_lock:
            conn = self._check_open()
            if owner_id is not None:
                exists = conn.execute(
                    "SELECT 1 FROM enrichment_jobs WHERE job_id = ?",
                    (job_id,),
                ).fetchone()
                if exists is None:
                    return True
                cur = conn.execute(
                    """
                    UPDATE enrichment_jobs
                    SET state = 'running', started_at = COALESCE(started_at, ?),
                        attempt_count = attempt_count + 1, owner_id = ?
                    WHERE job_id = ?
                      AND state IN ('queued', 'running')
                      AND (owner_id = ? OR owner_id = '' OR owner_id IS NULL)
                    """,
                    (now, owner_id, job_id, owner_id),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE enrichment_jobs
                    SET state = 'running', started_at = COALESCE(started_at, ?),
                        attempt_count = attempt_count + 1
                    WHERE job_id = ?
                    """,
                    (now, job_id),
                )
            conn.commit()
            return cur.rowcount > 0

    def mark_enrichment_job_terminal(
        self,
        job_id: str,
        state: str,
        *,
        error_code: str = "",
    ) -> None:
        """Mark a job terminal if present.

        ``state`` is intentionally accepted as a string to keep callers simple;
        the SQL layer constrains no enum so old databases remain migration-free.
        """
        if state not in {"succeeded", "failed", "dead_lettered", "cancelled"}:
            raise ValueError(f"Invalid terminal enrichment job state: {state}")
        now = datetime.now(UTC).isoformat()
        with self._write_lock:
            conn = self._check_open()
            conn.execute(
                """
                UPDATE enrichment_jobs
                SET state = ?, finished_at = ?, last_error_code = ?
                WHERE job_id = ?
                """,
                (state, now, error_code, job_id),
            )
            conn.commit()

    def list_enrichment_jobs(
        self,
        *,
        state: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Return recent enrichment job metadata, newest first."""
        safe_limit = max(1, min(int(limit), 1000))
        with self._write_lock:
            conn = self._check_open()
            if state is None:
                cur = conn.execute(
                    """
                    SELECT * FROM enrichment_jobs
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (safe_limit,),
                )
            else:
                cur = conn.execute(
                    """
                    SELECT * FROM enrichment_jobs
                    WHERE state = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (state, safe_limit),
                )
            rows = cur.fetchall()
        return [dict(row) for row in rows]

    def count_enrichment_jobs_by_state(self) -> dict[str, int]:
        """Return ledger counts grouped by state."""
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT state, COUNT(*) AS count FROM enrichment_jobs GROUP BY state"
            )
            rows = cur.fetchall()
        return {row["state"]: int(row["count"]) for row in rows}

    # ── Vector Index Sync ───────────────────────────────────────────────

    def reindex_vector(self, note_id: str, vector: list[float]) -> None:
        """Update embedding vector in SQLite.  LanceDB sync is external.

        Targeted UPDATE inside a single lock acquisition — avoids the
        read-modify-write race where a concurrent mark_access_dirty /
        rewrite_note edit would be clobbered by the full-row rewrite.
        """
        vec_json = json.dumps(vector)
        now = datetime.now().isoformat()
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "UPDATE notes SET embedding_vector = ?, updated_at = ? WHERE id = ?",
                (vec_json, now, note_id),
            )
            conn.commit()
            rowcount = cur.rowcount
        if rowcount == 0:
            raise ValueError(f"Note {note_id} not found")

    # ── Knowledge Graph: Nodes ──────────────────────────────────────────

    def add_kg_node(
        self,
        entity_type: str,
        entity_value: str,
        properties: dict | None = None,
        *,
        _candidate_only: bool = False,
    ) -> str:
        now = datetime.now().isoformat()
        props_json = _CANDIDATE_NODE if _candidate_only else json.dumps(properties or {})

        with self.write_transaction():
            conn = self._check_open()
            # Try to find existing node
            cur = conn.execute(
                "SELECT node_id, properties FROM kg_nodes WHERE entity_type = ? AND entity_value = ?",
                (entity_type, entity_value),
            )
            existing = cur.fetchone()
            if existing:
                node_id: str = existing["node_id"]
                # A candidate never changes an established node. An independent
                # mention, assertion or explicit node write permits normal export.
                if properties or (
                    not _candidate_only and existing["properties"] == _CANDIDATE_NODE
                ):
                    conn.execute(
                        "UPDATE kg_nodes SET properties = ?, updated_at = ? WHERE node_id = ?",
                        (props_json, now, node_id),
                    )
                return node_id

            node_id = f"node_{uuid.uuid4().hex[:12]}"
            conn.execute(
                "INSERT INTO kg_nodes (node_id, entity_type, entity_value, properties, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (node_id, entity_type, entity_value, props_json, now, now),
            )
        return node_id

    def get_kg_node(self, entity_type: str, entity_value: str) -> dict | None:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT * FROM kg_nodes WHERE entity_type = ? AND entity_value = ?",
                (entity_type, entity_value),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return {
            "node_id": row["node_id"],
            "entity_type": row["entity_type"],
            "entity_value": row["entity_value"],
            "properties": json.loads(row["properties"] or "{}"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # ── Knowledge Graph: Edges ──────────────────────────────────────────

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
        with self.write_transaction():
            conn = self._check_open()
            suggestion = (properties or {}).get("edge_type") == "candidate"
            from_node_id = self.add_kg_node(from_type, from_value, _candidate_only=suggestion)
            to_node_id = self.add_kg_node(to_type, to_value, _candidate_only=suggestion)
            now = datetime.now().isoformat()

            props = dict(properties or {})
            edge_type = props.pop("edge_type", "heuristic")
            embedded_note_id = props.pop("note_id", "")
            effective_note_id = note_id or embedded_note_id or ""

            # Check for existing edge with same provenance
            cur = conn.execute(
                "SELECT edge_id, edge_type, properties FROM kg_edges "
                "WHERE from_node_id = ? AND to_node_id = ? AND relationship = ? AND note_id = ?",
                (from_node_id, to_node_id, relationship, effective_note_id),
            )
            existing = cur.fetchone()
            if existing:
                edge_id: str = existing["edge_id"]
                # A suggestion must not rewrite another edge's provenance. If an
                # importer asserts the same triple, replace the suggestion in full.
                if edge_type == "candidate" and existing["edge_type"] != "candidate":
                    return edge_id
                if existing["edge_type"] == "candidate":
                    if edge_type not in {"candidate", "asserted"}:
                        raise ValueError(
                            "A conflicting candidate requires a separate source or an explicit assertion"
                        )
                    merged = props
                else:
                    merged = json.loads(existing["properties"] or "{}")
                    merged.update(props)
                    if existing["edge_type"] != "heuristic":
                        edge_type = existing["edge_type"]
                if props or edge_type != existing["edge_type"]:
                    conn.execute(
                        "UPDATE kg_edges SET properties = ?, edge_type = ?, updated_at = ? WHERE edge_id = ?",
                        (json.dumps(merged), edge_type, now, edge_id),
                    )
                return edge_id

            edge_id = f"edge_{uuid.uuid4().hex[:12]}"
            conn.execute(
                "INSERT INTO kg_edges "
                "(edge_id, from_node_id, to_node_id, relationship, edge_type, note_id, properties, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    edge_id,
                    from_node_id,
                    to_node_id,
                    relationship,
                    edge_type,
                    effective_note_id,
                    json.dumps(props),
                    now,
                    now,
                ),
            )
        return edge_id

    def get_kg_edges_from(
        self,
        node_id: str,
        *,
        domain: str | None = None,
        include_expired: bool = False,
        exclude_superseded: bool = True,
        max_tlp: str | None = None,
    ) -> list[dict]:
        """Outgoing KG edges from a node (scoped graph traversal read path)."""
        from zettelforge.governance_validator import max_tlp_marking, tlp_allowed

        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT edge_id, from_node_id, to_node_id, relationship, edge_type, "
                "note_id, properties, n.tlp AS source_tlp FROM kg_edges "
                "LEFT JOIN notes n ON n.id = kg_edges.note_id WHERE from_node_id = :node_id "
                "AND (edge_type != 'candidate' OR n.id IS NOT NULL) "
                "AND (n.id IS NULL OR ("
                "(:domain IS NULL OR n.domain = :domain) "
                "AND (:history OR COALESCE(n.superseded_by, '') = '') "
                "AND (:expired OR n.persistence_semantics = 'knowledge' OR NOT "
                "is_note_expired(n.persistence_semantics, n.ttl_anchor, n.created_at, n.updated_at))))",
                {
                    "node_id": node_id,
                    "domain": domain or None,
                    "history": not exclude_superseded,
                    "expired": include_expired,
                },
            )
            rows = cur.fetchall()
        edges = []
        for row in rows:
            properties = json.loads(row["properties"] or "{}")
            if row["source_tlp"]:
                properties["tlp"] = max_tlp_marking([properties.get("tlp"), row["source_tlp"]])
            if max_tlp is not None and not tlp_allowed(str(properties.get("tlp") or ""), max_tlp):
                continue
            edges.append(
                {
                    "edge_id": row["edge_id"],
                    "from_node_id": row["from_node_id"],
                    "to_node_id": row["to_node_id"],
                    "relationship": row["relationship"],
                    "edge_type": row["edge_type"],
                    "note_id": row["note_id"],
                    "properties": properties,
                }
            )
        return edges

    def get_all_kg_nodes(self) -> list[dict]:
        """Every KG node (full-graph export for the Neo4j sync job).

        Materializes the whole ``kg_nodes`` table. Used by the standalone
        ``scripts.neo4j_sync`` population job, not the recall hot path.
        """
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT node_id, entity_type, entity_value, properties, "
                "created_at, updated_at FROM kg_nodes"
            )
            rows = cur.fetchall()
        return [
            {
                "node_id": row["node_id"],
                "entity_type": row["entity_type"],
                "entity_value": row["entity_value"],
                "properties": json.loads(row["properties"] or "{}"),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def get_all_kg_edges(self, *, current_only: bool = False) -> list[dict]:
        """Every KG edge with resolved endpoint identities (Neo4j sync export).

        Joins ``kg_edges`` to ``kg_nodes`` on both endpoints so each edge
        carries ``(from_type, from_value, to_type, to_value)`` — the identity
        the Neo4j backend MERGEs on. An INNER JOIN intentionally drops edges
        whose endpoints are missing from ``kg_nodes`` (orphans cannot be
        MERGEd by type/value); the sync job reports any such gap.
        """
        from zettelforge.knowledge_graph import is_edge_temporally_valid

        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT e.edge_id, e.relationship, e.edge_type, e.note_id, e.properties, "
                "nf.entity_type AS from_type, nf.entity_value AS from_value, "
                "nt.entity_type AS to_type, nt.entity_value AS to_value "
                "FROM kg_edges e "
                "JOIN kg_nodes nf ON e.from_node_id = nf.node_id "
                "JOIN kg_nodes nt ON e.to_node_id = nt.node_id "
                "LEFT JOIN notes n ON n.id = e.note_id "
                "WHERE ? OR n.id IS NULL OR (COALESCE(n.superseded_by, '') = '' AND "
                "NOT is_note_expired(n.persistence_semantics, n.ttl_anchor, n.created_at, n.updated_at))",
                (not current_only,),
            )
            rows = cur.fetchall()
        edges = [
            {
                "edge_id": row["edge_id"],
                "from_type": row["from_type"],
                "from_value": row["from_value"],
                "to_type": row["to_type"],
                "to_value": row["to_value"],
                "relationship": row["relationship"],
                "edge_type": row["edge_type"],
                "note_id": row["note_id"],
                "properties": json.loads(row["properties"] or "{}"),
            }
            for row in rows
        ]
        if current_only:
            return [e for e in edges if is_edge_temporally_valid(e["properties"])]
        return edges

    def count_kg(self) -> tuple[int, int]:
        """Return ``(node_count, edge_count)`` for the KG (sync parity check)."""
        with self._write_lock:
            conn = self._check_open()
            n = conn.execute("SELECT count(*) AS c FROM kg_nodes").fetchone()["c"]
            e = conn.execute("SELECT count(*) AS c FROM kg_edges").fetchone()["c"]
        return int(n), int(e)

    def _edge_source_allowed(
        self,
        edge_props: dict,
        max_tlp: str | None,
        note_id: str = "",
        to_type: str = "",
        to_value: str = "",
        include_expired: bool = False,
        at_time: datetime | str | None = None,
        relationship: str = "",
        candidate_id: str | None = None,
    ) -> bool:
        from zettelforge.governance_validator import max_tlp_marking, tlp_allowed
        from zettelforge.knowledge_graph import _parse_utc_naive_ts, is_edge_temporally_valid

        # A cutoff still constrains the edge when source TTLs are bypassed.
        cutoff = _parse_utc_naive_ts(at_time) if at_time is not None else None
        if (cutoff is not None or not include_expired) and not is_edge_temporally_valid(
            edge_props, at_time=cutoff
        ):
            return False
        edge_tlp = str(edge_props.get("tlp") or "")
        if max_tlp is not None and not tlp_allowed(edge_tlp, max_tlp):
            return False
        # A source or destination can expire or acquire a stricter marking
        # after the edge was created. External identifiers have no local row.
        if candidate_id is not None and not note_id:
            return False
        ids = {note_id}
        if to_type == "note":
            ids.add(to_value)
        for ref_note_id in ids - {""}:
            with self._write_lock:
                conn = self._check_open()
                # A source edit can invalidate a selected candidate between path
                # expansion and this access check. A candidate is always local.
                row = conn.execute(
                    "SELECT tlp, superseded_by, persistence_semantics, ttl_anchor, created_at, updated_at "
                    "FROM notes WHERE id = ? AND (? IS NULL OR EXISTS ("
                    "SELECT 1 FROM kg_edges WHERE edge_id = ? AND note_id = notes.id "
                    "AND edge_type = 'candidate'))",
                    (ref_note_id, candidate_id, candidate_id),
                ).fetchone()
            if row is None:
                if candidate_id is not None:
                    return False
                continue
            if max_tlp is not None and not tlp_allowed(row["tlp"], max_tlp):
                return False
            if row["tlp"] and (
                not edge_props.get("tlp") or not tlp_allowed(row["tlp"], edge_props["tlp"])
            ):
                # The caller serializes this per-read copy. Never label a
                # returned step below its current source or destination.
                edge_props["tlp"] = max_tlp_marking([edge_props.get("tlp"), row["tlp"]])
            if cutoff is not None:
                try:
                    if _parse_utc_naive_ts(row["created_at"]) > cutoff:
                        return False
                except (TypeError, ValueError):
                    # Local observations require a verifiable creation date.
                    return False
            # SUPERSEDES cites the previous revision by definition. Its
            # target remains visible as a link, subject to its current TLP.
            if relationship == "SUPERSEDES" and ref_note_id == to_value and ref_note_id != note_id:
                continue
            if not include_expired and (
                row["superseded_by"]
                or is_note_expired(
                    row["persistence_semantics"],
                    row["ttl_anchor"],
                    row["created_at"],
                    row["updated_at"],
                    at_time=cutoff,
                )
            ):
                return False
        return True

    def get_kg_neighbors(
        self,
        entity_type: str,
        entity_value: str,
        relationship: str | None = None,
        *,
        include_expired: bool = False,
        at_time: datetime | str | None = None,
        max_tlp: str | None = None,
    ) -> list[dict]:
        with self._write_lock:
            conn = self._check_open()
            # Resolve node_id
            cur = conn.execute(
                "SELECT node_id FROM kg_nodes WHERE entity_type = ? AND entity_value = ?",
                (entity_type, entity_value),
            )
            row = cur.fetchone()
            if row is None:
                return []
            node_id = row["node_id"]

            if relationship:
                edges_cur = conn.execute(
                    "SELECT e.*, n.entity_type AS to_type, n.entity_value AS to_value, n.properties AS to_props "
                    "FROM kg_edges e JOIN kg_nodes n ON e.to_node_id = n.node_id "
                    "WHERE e.from_node_id = ? AND e.relationship = ?",
                    (node_id, relationship),
                )
            else:
                edges_cur = conn.execute(
                    "SELECT e.*, n.entity_type AS to_type, n.entity_value AS to_value, n.properties AS to_props "
                    "FROM kg_edges e JOIN kg_nodes n ON e.to_node_id = n.node_id "
                    "WHERE e.from_node_id = ?",
                    (node_id,),
                )
            erows = edges_cur.fetchall()

        neighbors = []
        for erow in erows:
            edge_props = json.loads(erow["properties"] or "{}")
            if not self._edge_source_allowed(
                edge_props,
                max_tlp,
                include_expired=include_expired,
                at_time=at_time,
                note_id=erow["note_id"] or "",
                candidate_id=erow["edge_id"] if erow["edge_type"] == "candidate" else None,
                relationship=erow["relationship"],
                to_type=erow["to_type"],
                to_value=erow["to_value"],
            ):
                continue
            # A current revision may cite its predecessor's ID. Only a
            # historical read should expose the superseded note's preview.
            hide_preview = (
                erow["relationship"] == "SUPERSEDES"
                and erow["to_type"] == "note"
                and not include_expired
            )
            neighbors.append(
                {
                    "node": {
                        "node_id": erow["to_node_id"],
                        "entity_type": erow["to_type"],
                        "entity_value": erow["to_value"],
                        "properties": {} if hide_preview else json.loads(erow["to_props"] or "{}"),
                    },
                    "relationship": erow["relationship"],
                    "edge_type": erow["edge_type"],
                    "edge_properties": edge_props,
                    "note_id": erow["note_id"],
                }
            )
        return neighbors

    def traverse_kg(
        self,
        start_type: str,
        start_value: str,
        max_depth: int = 2,
        *,
        include_expired: bool = False,
        at_time: datetime | str | None = None,
        max_tlp: str | None = None,
    ) -> list[list[dict]]:
        """BFS/DFS traversal up to max_depth.  Returns list of paths."""

        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT node_id FROM kg_nodes WHERE entity_type = ? AND entity_value = ?",
                (start_type, start_value),
            )
            row = cur.fetchone()
        if row is None:
            return []

        start_node_id = row["node_id"]
        visited: set = set()
        results: list[list[dict]] = []

        def _dfs(current_id: str, depth: int, path: list[dict]) -> None:
            if depth > max_depth or current_id in visited:
                return
            visited.add(current_id)

            with self._write_lock:
                conn = self._check_open()
                edges_cur = conn.execute(
                    "SELECT e.edge_id, e.to_node_id, e.relationship, e.edge_type, e.note_id, e.properties, "
                    "nf.entity_type AS from_type, nf.entity_value AS from_value, "
                    "nt.entity_type AS to_type, nt.entity_value AS to_value "
                    "FROM kg_edges e "
                    "JOIN kg_nodes nf ON e.from_node_id = nf.node_id "
                    "JOIN kg_nodes nt ON e.to_node_id = nt.node_id "
                    "WHERE e.from_node_id = ?",
                    (current_id,),
                )
                erows = edges_cur.fetchall()
            seen_steps: set[tuple[str, str, str, str, str, str]] = set()
            for erow in erows:
                edge_props = json.loads(erow["properties"] or "{}")
                if not self._edge_source_allowed(
                    edge_props,
                    max_tlp,
                    include_expired=include_expired,
                    at_time=at_time,
                    note_id=erow["note_id"] or "",
                    candidate_id=erow["edge_id"] if erow["edge_type"] == "candidate" else None,
                    relationship=erow["relationship"],
                    to_type=erow["to_type"],
                    to_value=erow["to_value"],
                ):
                    continue
                step_key = (
                    erow["from_type"],
                    erow["from_value"],
                    erow["relationship"],
                    erow["to_type"],
                    erow["to_value"],
                    erow["note_id"],
                )
                if step_key in seen_steps:
                    continue
                seen_steps.add(step_key)
                step = {
                    "from_type": erow["from_type"],
                    "from_value": erow["from_value"],
                    "relationship": erow["relationship"],
                    "edge_type": erow["edge_type"],
                    "to_type": erow["to_type"],
                    "to_value": erow["to_value"],
                    "note_id": erow["note_id"],
                    "edge_properties": {
                        key: edge_props[key]
                        for key in (
                            "tlp",
                            "valid_from",
                            "valid_until",
                            "revoked",
                            "first_observed",
                            "evidence",
                            "method",
                            "evidence_start",
                            "evidence_end",
                            "source_sha256",
                        )
                        if key in edge_props
                    },
                }
                new_path = [*path, step]
                results.append(new_path)
                if erow["edge_type"] != "candidate":
                    _dfs(erow["to_node_id"], depth + 1, new_path)

        _dfs(start_node_id, 1, [])
        return results

    # ── Temporal KG ─────────────────────────────────────────────────────

    def get_entity_timeline(self, entity_type: str, entity_value: str) -> list[dict]:
        """Get temporal timeline of states for an entity via temporal edges."""
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT node_id FROM kg_nodes WHERE entity_type = ? AND entity_value = ?",
                (entity_type, entity_value),
            )
            row = cur.fetchone()
            if row is None:
                return []
            node_id = row["node_id"]

            edges_cur = conn.execute(
                "SELECT e.*, nt.entity_type AS to_type, nt.entity_value AS to_value "
                "FROM kg_edges e JOIN kg_nodes nt ON e.to_node_id = nt.node_id "
                "WHERE e.from_node_id = ? AND "
                "(e.relationship LIKE 'TEMPORAL_%' OR e.relationship = 'SUPERSEDES') "
                "ORDER BY e.created_at",
                (node_id,),
            )
            erows = edges_cur.fetchall()
        timeline = []
        for erow in erows:
            props = json.loads(erow["properties"] or "{}")
            ts = props.get("timestamp") or erow["created_at"] or ""
            timeline.append(
                {
                    "edge": dict(erow),
                    "timestamp": ts,
                    "to_entity": f"{erow['to_type']}:{erow['to_value']}",
                }
            )
        timeline.sort(key=itemgetter("timestamp"))
        return timeline

    def get_changes_since(self, timestamp: str) -> list[dict]:
        """Get all temporal edge changes since a given ISO-8601 timestamp."""
        with self._write_lock:
            conn = self._check_open()
            edges_cur = conn.execute(
                "SELECT e.*, "
                "nf.entity_type AS from_type, nf.entity_value AS from_value, "
                "nt.entity_type AS to_type, nt.entity_value AS to_value "
                "FROM kg_edges e "
                "JOIN kg_nodes nf ON e.from_node_id = nf.node_id "
                "JOIN kg_nodes nt ON e.to_node_id = nt.node_id "
                "WHERE (e.relationship LIKE 'TEMPORAL_%' OR e.relationship = 'SUPERSEDES') "
                "AND e.created_at >= ? "
                "ORDER BY e.created_at",
                (timestamp,),
            )
            erows = edges_cur.fetchall()
        changes = []
        for erow in erows:
            changes.append(
                {
                    "timestamp": erow["created_at"],
                    "from": f"{erow['from_type']}:{erow['from_value']}",
                    "relationship": erow["relationship"],
                    "to": f"{erow['to_type']}:{erow['to_value']}",
                }
            )
        return changes

    def get_kg_node_by_id(self, node_id: str) -> dict | None:
        """Lookup a KG node by its internal node_id."""
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute("SELECT * FROM kg_nodes WHERE node_id = ?", (node_id,))
            row = cur.fetchone()
        if row is None:
            return None
        return {
            "node_id": row["node_id"],
            "entity_type": row["entity_type"],
            "entity_value": row["entity_value"],
            "properties": json.loads(row["properties"] or "{}"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def get_causal_edges(
        self,
        entity_type: str,
        entity_value: str,
        max_depth: int = 3,
        max_visited: int = 50,
        *,
        include_expired: bool = False,
        at_time: datetime | str | None = None,
        max_tlp: str | None = None,
    ) -> list[dict]:
        """BFS over outgoing causal edges — traces forward from cause to effects."""

        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT node_id FROM kg_nodes WHERE entity_type = ? AND entity_value = ?",
                (entity_type, entity_value),
            )
            row = cur.fetchone()
        if row is None:
            return []

        start_id = row["node_id"]
        visited: set = set()
        bfs_queue: deque = deque([(start_id, 0)])
        causal_edges: list[dict] = []

        while bfs_queue and len(visited) < max_visited:
            current_id, depth = bfs_queue.popleft()
            if depth > max_depth or current_id in visited:
                continue
            visited.add(current_id)

            with self._write_lock:
                conn = self._check_open()
                edges_cur = conn.execute(
                    "SELECT * FROM kg_edges WHERE from_node_id = ? AND edge_type = 'causal'",
                    (current_id,),
                )
                erows = edges_cur.fetchall()
            for erow in erows:
                edge = dict(erow)
                edge_props = json.loads(edge.get("properties") or "{}")
                if not self._edge_source_allowed(
                    edge_props,
                    max_tlp,
                    include_expired=include_expired,
                    at_time=at_time,
                    note_id=str(edge.get("note_id") or edge_props.get("note_id") or ""),
                ):
                    continue
                edge["properties"] = edge_props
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
        max_tlp: str | None = None,
    ) -> list[dict]:
        """BFS over incoming causal edges — traces back to root causes."""

        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT node_id FROM kg_nodes WHERE entity_type = ? AND entity_value = ?",
                (entity_type, entity_value),
            )
            row = cur.fetchone()
        if row is None:
            return []

        start_id = row["node_id"]
        visited: set = set()
        bfs_queue: deque = deque([(start_id, 0)])
        causal_edges: list[dict] = []

        while bfs_queue and len(visited) < max_visited:
            current_id, depth = bfs_queue.popleft()
            if depth > max_depth or current_id in visited:
                continue
            visited.add(current_id)

            with self._write_lock:
                conn = self._check_open()
                edges_cur = conn.execute(
                    "SELECT * FROM kg_edges WHERE to_node_id = ? AND edge_type = 'causal'",
                    (current_id,),
                )
                erows = edges_cur.fetchall()
            for erow in erows:
                edge = dict(erow)
                edge_props = json.loads(edge.get("properties") or "{}")
                if not self._edge_source_allowed(
                    edge_props,
                    max_tlp,
                    include_expired=include_expired,
                    at_time=at_time,
                    note_id=str(edge.get("note_id") or edge_props.get("note_id") or ""),
                ):
                    continue
                edge["properties"] = edge_props
                causal_edges.append(edge)
                from_id = edge["from_node_id"]
                if from_id not in visited:
                    bfs_queue.append((from_id, depth + 1))

        return causal_edges

    # ── Entity Index ────────────────────────────────────────────────────

    def add_entity_mapping(self, entity_type: str, entity_value: str, note_id: str) -> None:
        with self.write_transaction():
            conn = self._check_open()
            conn.execute(
                "INSERT OR IGNORE INTO entity_index (entity_type, entity_value, note_id) "
                "VALUES (?, ?, ?)",
                (entity_type, entity_value, note_id),
            )

    def remove_entity_mappings_for_note(self, note_id: str) -> None:
        with self.write_transaction():
            conn = self._check_open()
            conn.execute("DELETE FROM entity_index WHERE note_id = ?", (note_id,))

    def existing_note_ids(self, ids: list[str]) -> set[str]:
        """Resolve legacy index entries in batches against this store."""
        found: set[str] = set()
        with self._write_lock:
            conn = self._check_open()
            for offset in range(0, len(ids), 500):
                batch = ids[offset : offset + 500]
                placeholders = ",".join("?" for _ in batch)
                rows = conn.execute(
                    f"SELECT id FROM notes WHERE id IN ({placeholders})",  # noqa: S608
                    batch,
                )
                found.update(row[0] for row in rows)
        return found

    def get_note_ids_for_entity(self, entity_type: str, entity_value: str) -> list[str]:
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT note_id FROM entity_index WHERE entity_type = ? AND entity_value = ?",
                (entity_type, entity_value),
            )
            rows = cur.fetchall()
        return [r["note_id"] for r in rows]

    def search_entities(self, query: str, limit: int = 10) -> dict[str, list[str]]:
        """Prefix search across entity types."""
        with self._write_lock:
            conn = self._check_open()
            cur = conn.execute(
                "SELECT DISTINCT entity_type, entity_value FROM entity_index "
                "WHERE entity_value LIKE ? LIMIT ?",
                (f"{query}%", limit),
            )
            rows = cur.fetchall()
        result: dict[str, list[str]] = defaultdict(list)
        for row in rows:
            result[row["entity_type"]].append(row["entity_value"])
        return dict(result)

    # ── Export ──────────────────────────────────────────────────────────

    def export_snapshot(self, output_path: str) -> None:
        """Export full SQLite database via the online backup API.

        Uses sqlite3.Connection.backup() for a page-consistent snapshot
        that correctly handles WAL + sidecar files — shutil.copy2 of a
        live WAL database can produce a torn copy missing -wal / -shm.
        """
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = f"{output_path}/zettelforge_{ts}.db"
        with self._write_lock:
            conn = self._check_open()
            dst = sqlite3.connect(dest)
            try:
                conn.backup(dst)
            finally:
                dst.close()
        log_file_activity(dest, "Create", actor="SQLiteBackend.export_snapshot")
