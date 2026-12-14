#!/usr/bin/env python3
"""
vector_memory.py — Cross-session semantic memory using LanceDB + Nomic embeddings

Stores memory entries as vectors for semantic search across ALL sessions.
No external API calls. Everything local.

Usage:
    from zettelforge.vector_memory import VectorMemory
    vm = VectorMemory()
    vm.init()                                    # Init DB
    vm.add('something worth remembering', tags=['decision'])
    results = vm.search('what did we decide about x?')  # Returns top-k matches
"""

import hashlib
import json
import math
import os
import random
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from zettelforge.config import get_config
from zettelforge.log import get_logger

if TYPE_CHECKING:
    from fastembed import TextEmbedding
    from lancedb.db import DBConnection
    from lancedb.table import Table
    from pyarrow import Schema

    from zettelforge.cache import SmartCache

_logger = get_logger("zettelforge.vector_memory")


def _sanitize_filter_value(value: str) -> str:
    """Sanitize a value for use in LanceDB WHERE clauses.
    Only allows alphanumeric, hyphen, underscore, dot, colon, and forward slash.
    """
    if not re.match(r"^[a-zA-Z0-9_\-\.:/]+$", value):
        raise ValueError(f"Invalid filter value: {value!r}")
    return value


# ── Configuration ─────────────────────────────────────────────────────────────


def get_embedding_provider() -> str:
    """Get embedding provider from environment or configuration."""
    return os.environ.get("ZETTELFORGE_EMBEDDING_PROVIDER", get_config().embedding.provider)


def get_embedding_model() -> str:
    """Get embedding model from environment or default."""
    return os.environ.get("AMEM_EMBEDDING_MODEL", get_config().embedding.model)


def get_embedding_url() -> str:
    """Get embedding server URL (only used when provider=ollama)."""
    return os.environ.get("AMEM_EMBEDDING_URL", get_config().embedding.url)


# ── fastembed singleton ──────────────────────────────────────────────────────

_embed_model: "tuple[str, TextEmbedding] | None" = None
_embed_lock = threading.Lock()


def _get_embed_model(model: str | None = None) -> "TextEmbedding":
    """Get or create the fastembed TextEmbedding model (singleton)."""
    global _embed_model
    name = model or get_embedding_model()
    with _embed_lock:
        if _embed_model is None or _embed_model[0] != name:
            from fastembed import TextEmbedding

            threads = get_config().embedding.threads or None
            _embed_model = (name, TextEmbedding(name, threads=threads))
        return _embed_model[1]


def preload_embedding_model() -> None:
    """Force the embedding model to load synchronously.

    [RFC-009 Phase 0.5 / task #39] Without this, the model lazy-loads on the
    first ``get_embedding()`` call, which on Vigil added ~800ms of
    ``construct`` phase time to the first ``remember()`` after process start.
    Calling this once at ``MemoryManager.__init__`` moves the cost off the
    user-visible path. Idempotent; the underlying singleton check is unchanged.
    No-op when the configured provider is not fastembed. Failures are logged
    and swallowed — preload is best-effort, not a hard dependency.
    """
    if get_embedding_provider() != "fastembed":
        return
    try:
        _get_embed_model()
    except Exception:
        _logger.warning("fastembed_preload_failed", exc_info=True)


# ── Embedding ────────────────────────────────────────────────────────────────

# (model, text)-keyed LRU+TTL cache in front of embedding compute. Agents
# re-ask the same queries; recomputing the vector each time is pure waste.
_embedding_cache: "SmartCache[list[float]] | None" = None
_embedding_cache_lock = threading.Lock()


def _get_embedding_cache() -> "SmartCache[list[float]]":
    global _embedding_cache
    if _embedding_cache is None:
        with _embedding_cache_lock:
            if _embedding_cache is None:
                from zettelforge.cache import SmartCache

                cache_cfg = get_config().cache
                _embedding_cache = SmartCache(
                    maxsize=cache_cfg.max_entries,
                    ttl_seconds=cache_cfg.ttl_seconds,
                )
    return _embedding_cache


def reset_embedding_cache_for_tests() -> None:
    """Drop the embedding cache so tests see a cold state."""
    global _embedding_cache
    with _embedding_cache_lock:
        _embedding_cache = None


def get_embedding(text: str, model: str | None = None) -> list[float]:
    """Return a valid vector, or an uncached empty list during an outage."""
    cache = _get_embedding_cache()
    provider = get_embedding_provider()
    endpoint = get_embedding_url() if provider == "ollama" else ""
    key = json.dumps(
        [
            provider,
            endpoint,
            model or get_embedding_model(),
            get_config().embedding.dimensions,
            hashlib.sha256(text.encode()).hexdigest(),
        ]
    )
    with _embedding_cache_lock:
        cached: list[float] | None = cache.get(key)
    if cached is not None:
        return cached
    embedding = _compute_embedding(text, model)
    if not is_valid_embedding(embedding):
        _logger.warning("embedding_unavailable", provider=provider, fallback="graph_and_lexical")
        return []
    with _embedding_cache_lock:
        cached = cache.get(key)
        if cached is not None:
            return cached
        cache.set(key, embedding)
    return embedding


def is_valid_embedding(vector: list[float] | None) -> bool:
    """Check dimensions and reject invalid provider output before caching or indexing."""
    return bool(
        vector
        and len(vector) == get_config().embedding.dimensions
        and any(vector)
        and all(isinstance(v, (float, int)) and math.isfinite(v) for v in vector)
    )


def _compute_embedding(text: str, model: str | None = None) -> list[float]:
    """Only the explicitly selected provider may receive the text."""
    provider = get_embedding_provider()

    if provider == "mock":
        rng = random.Random(hashlib.sha256(text.encode()).digest())  # noqa: S311
        return [rng.random() for _ in range(get_config().embedding.dimensions)]

    if provider == "fastembed":
        try:
            m = _get_embed_model(model) if model else _get_embed_model()
            results = list(m.embed([text]))
            vector: list[float] = results[0].tolist()
            return vector
        except Exception:
            _logger.warning("fastembed_embedding_failed", exc_info=True)
            return []

    if provider != "ollama":
        _logger.error("unsupported_embedding_provider", provider=provider)
        return []
    # Explicit HTTP provider (Ollama or compatible server).
    from zettelforge.governance_validator import assert_embedding_egress_allowed, source_tlp

    assert_embedding_egress_allowed(source_tlp(text))
    try:
        import requests

        url = get_embedding_url()
        model = model or get_embedding_model()
        resp = requests.post(
            f"{url}/v1/embeddings",
            json={"input": text, "model": model},
            timeout=30,
            allow_redirects=False,
        )
        resp.raise_for_status()
        data = resp.json()
        embedding = data["data"][0]["embedding"]
        if isinstance(embedding, list):
            return embedding
    except Exception:
        _logger.warning("http_embedding_failed", exc_info=True)

    return []


def get_embedding_batch(texts: list[str], model: str | None = None) -> list[list[float]]:
    """Batch embed. Native batch with fastembed, sequential with ollama."""
    provider = get_embedding_provider()

    if provider == "fastembed":
        try:
            m = _get_embed_model(model) if model else _get_embed_model()
            results = list(m.embed(texts))
            vectors = [r.tolist() for r in results]
            if len(vectors) == len(texts) and all(is_valid_embedding(v) for v in vectors):
                return vectors
        except Exception:
            _logger.error("embedding_init_failed", exc_info=True)

    return [get_embedding(text, model) for text in texts]


# ── LanceDB Schema ───────────────────────────────────────────────────────────


def _build_schema() -> "Schema":
    import pyarrow as pa

    return pa.schema(
        [
            ("id", pa.string()),
            ("text", pa.string()),
            ("embedding", pa.list_(pa.float32(), get_config().embedding.dimensions)),
            ("content_hash", pa.string()),
            ("timestamp", pa.string()),
            ("source", pa.string()),
            ("session_key", pa.string()),
            ("tags", pa.list_(pa.string())),
            ("metadata", pa.string()),
        ]
    )


# ── VectorMemory ──────────────────────────────────────────────────────────────


class VectorMemory:
    """
    Local cross-session semantic memory store.
    Stores entries in LanceDB with Nomic embeddings.
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        from zettelforge.memory_store import get_default_data_dir

        if db_path is None:
            db_path = get_default_data_dir() / "vector_memory.lance"
        self.db_path = Path(db_path)
        self.db: DBConnection | None = None
        self.table: Table | None = None
        self.embedding_model = get_embedding_model()

    def init(self) -> None:
        """Connect to or create the LanceDB database."""
        self._ensure_table()

    def _ensure_table(self) -> "Table":
        """Open the table on first use and reuse it for subsequent operations."""
        if self.table is not None:
            return self.table

        import lancedb

        self.db = lancedb.connect(str(self.db_path))
        if "memories" not in self.db.list_tables():
            self.db.create_table("memories", schema=_build_schema())
        self.table = self.db.open_table("memories")
        return self.table

    def _content_hash(self, text: str) -> str:
        """Stable hash of text content for dedup."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]

    def _chunk_text(self, text: str, max_tokens: int = 512, overlap: int = 128) -> list[str]:
        """
        Simple token-aware text chunker.
        Splits on sentence boundaries, groups up to max_tokens.
        """
        max_chars = max_tokens * 4
        overlap_chars = overlap * 4

        sentences = re.split(r"(?<=[.!?])\s+", text)
        chunks, current = [], ""

        for sent in sentences:
            if len(current) + len(sent) < max_chars:
                current += " " + sent
            else:
                if current.strip():
                    chunks.append(current.strip())
                current = current[-overlap_chars:].strip() + " " + sent

        if current.strip():
            chunks.append(current.strip())

        return [c for c in chunks if len(c) > 50]

    def add(
        self,
        text: str,
        tags: list[str] | None = None,
        session_key: str = "default",
        source: str = "session",
        metadata: dict | None = None,
        chunk: bool = True,
        overwrite: bool = False,
    ) -> list[str]:
        """
        Add a memory entry. Returns list of chunk IDs added.
        """
        table = self._ensure_table()

        from zettelforge.governance_validator import assert_embedding_egress_allowed, source_tlp

        assert_embedding_egress_allowed(source_tlp(text, (metadata or {}).get("tlp")))
        tags = tags or []
        content_hash = self._content_hash(text)
        timestamp = datetime.now().isoformat()

        # Check dedup
        if not overwrite:
            existing = table.search().where(f"content_hash = '{content_hash}'").to_list()
            if existing:
                return []

        chunks = self._chunk_text(text) if chunk and len(text) > 2000 else [text]

        ids = []
        for chunk_text in chunks:
            chunk_hash = self._content_hash(chunk_text)
            chunk_id = str(uuid.uuid4())

            embedding = get_embedding(chunk_text)
            if not embedding:
                continue

            row = {
                "id": chunk_id,
                "text": chunk_text,
                "embedding": embedding,
                "content_hash": chunk_hash,
                "timestamp": timestamp,
                "source": source,
                "session_key": session_key,
                "tags": tags,
                "metadata": json.dumps(metadata or {}),
            }
            table.add([row])
            ids.append(chunk_id)

        return ids

    def search(
        self,
        query: str,
        top_k: int = 5,
        source_filter: str | None = None,
        session_filter: str | None = None,
    ) -> list[dict]:
        """
        Semantic search across all memory entries.
        """
        table = self._ensure_table()

        query_emb = get_embedding(query)
        if not query_emb:
            return []

        # Build where clause filters
        where_clauses = []
        if source_filter:
            where_clauses.append(f"source = '{_sanitize_filter_value(source_filter)}'")
        if session_filter:
            where_clauses.append(f"session_key = '{_sanitize_filter_value(session_filter)}'")

        search = table.search(query_emb, vector_column_name="embedding")
        if where_clauses:
            search = search.where(" AND ".join(where_clauses))

        results = search.limit(top_k).to_list()

        return [
            {
                "id": r["id"],
                "text": r["text"],
                "source": r["source"],
                "session_key": r["session_key"],
                "tags": r.get("tags", []),
                "timestamp": r["timestamp"],
                "score": r.get("_score", 0),
            }
            for r in results
        ]

    def get_recent(self, session_key: str | None = None, limit: int = 20) -> list[dict]:
        """Get most recent memory entries."""
        table = self._ensure_table()

        q = table.search().order_by(("timestamp", "desc")).limit(limit)
        if session_key:
            q = q.where(f"session_key = '{_sanitize_filter_value(session_key)}'")

        return q.to_list()

    def delete(self, content_hash: str | None = None, entry_id: str | None = None) -> None:
        """Delete by content_hash or entry ID."""
        table = self._ensure_table()

        if content_hash:
            table.delete(f"content_hash = '{_sanitize_filter_value(content_hash)}'")
        elif entry_id:
            table.delete(f"id = '{_sanitize_filter_value(entry_id)}'")

    def count(self) -> int:
        """Total entry count."""
        return self._ensure_table().count_rows()

    def stats(self) -> dict:
        """Return memory store statistics."""
        all_entries = self._ensure_table().search().select(["source"]).limit(None).to_list()
        sources: dict[str, int] = {}
        for e in all_entries:
            s = e.get("source", "unknown")
            sources[s] = sources.get(s, 0) + 1

        return {
            "total_entries": len(all_entries),
            "by_source": sources,
            "db_path": str(self.db_path),
            "embedding_model": self.embedding_model,
        }


# ── CLI for testing ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Cross-session vector memory")
    parser.add_argument("--init", action="store_true", help="Init the database")
    parser.add_argument("--stats", action="store_true", help="Show stats")
    parser.add_argument("--search", type=str, help="Search query")
    parser.add_argument("--add", type=str, help="Add a memory entry")
    args = parser.parse_args()

    vm = VectorMemory()

    if args.init:
        vm.init()
        print(f"Initialized at {vm.db_path}")

    if args.stats:
        print(json.dumps(vm.stats(), indent=2))

    if args.search:
        results = vm.search(args.search, top_k=5)
        for r in results:
            print(f"\n[{r['source']} | score:{r['score']:.3f}]")
            print(r["text"][:300])

    if args.add:
        ids = vm.add(args.add, source="cli", session_key="cli-test")
        print(f"Added {len(ids)} chunk(s)")
