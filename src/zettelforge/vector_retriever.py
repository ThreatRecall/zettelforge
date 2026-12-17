"""
Vector Retrieval - Memory Note Search
A-MEM Agentic Memory Architecture V1.0

Retrieves relevant notes based on embedding similarity with domain filtering.
"""

import re
from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import Literal, overload

import numpy as np

from zettelforge.alias_resolver import AliasResolver
from zettelforge.entity_indexer import EntityExtractor, mention_type
from zettelforge.log import get_logger
from zettelforge.memory_store import MemoryStore, lance_table_names
from zettelforge.note_schema import MemoryNote
from zettelforge.prompt_injection_guard import inspect_prompt_injection
from zettelforge.vector_memory import get_embedding, is_valid_embedding

_logger = get_logger("zettelforge.retriever")


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    a_arr = np.array(a)
    b_arr = np.array(b)
    dot = np.dot(a_arr, b_arr)
    norm_a = np.linalg.norm(a_arr)
    norm_b = np.linalg.norm(b_arr)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(dot / (norm_a * norm_b))


class VectorRetriever:
    """Retrieve notes by embedding similarity with domain filtering"""

    def __init__(
        self,
        similarity_threshold: float = 0.15,  # Lowered from 0.25 - was too strict
        entity_boost: float = 2.5,
        exact_match_boost: float = 1.0,
        regenerate_invalid_embeddings: bool = True,  # NEW: Regenerate if missing/invalid
        memory_store: MemoryStore | None = None,
        note_lookup: Callable[[str], MemoryNote | None] | None = None,
        note_iterator: Callable[[], Iterator[MemoryNote]] | None = None,
    ) -> None:
        self.similarity_threshold = similarity_threshold
        self.entity_boost = entity_boost
        self.exact_match_boost = exact_match_boost
        self.regenerate_invalid_embeddings = regenerate_invalid_embeddings
        self.store = memory_store or MemoryStore()
        self._note_lookup = note_lookup
        self._note_iterator = note_iterator or self.store.iterate_notes
        self.extractor = EntityExtractor()
        self.resolver = AliasResolver()

    def _get_note(self, note_id: str) -> MemoryNote | None:
        """Look up a note, preferring the cross-backend lookup if available."""
        if self._note_lookup:
            return self._note_lookup(note_id)
        return self.store.get_note_by_id(note_id)

    def _is_valid_embedding(self, vector: list[float] | None) -> bool:
        """Check if embedding vector is valid (non-None, correct dims, non-zero)."""
        return is_valid_embedding(vector)

    def _ensure_note_embedding(self, note: MemoryNote) -> list[float] | None:
        """Ensure note has valid embedding, regenerating if necessary."""
        if self._is_valid_embedding(note.embedding.vector):
            return note.embedding.vector

        if not self.regenerate_invalid_embeddings:
            return None

        # Regenerate embedding from content
        try:
            from zettelforge.governance_validator import assert_embedding_egress_allowed, source_tlp

            assert_embedding_egress_allowed(source_tlp(note.content.raw, note.metadata.tlp))
            new_vector = get_embedding(note.content.raw[:1000])
            if self._is_valid_embedding(new_vector):
                return new_vector
        except Exception as e:
            _logger.warning("embedding_regeneration_failed", note_id=note.id, error=str(e))

        return None

    def _get_candidates(self, domain: str | None = None) -> Iterator[MemoryNote]:
        """Get candidate notes, optionally filtered by domain."""
        return (n for n in self._note_iterator() if not domain or n.metadata.domain == domain)

    @overload
    def retrieve(
        self,
        query: str,
        domain: str | None = None,
        k: int = 10,
        include_links: bool = True,
        use_lancedb: bool = True,
        return_scores: Literal[False] = False,
        *,
        max_tlp: str | None = None,
        include_expired: bool = False,
        exclude_superseded: bool = True,
    ) -> list[MemoryNote]:
        """Retrieve notes with the default ordering."""

    @overload
    def retrieve(
        self,
        query: str,
        domain: str | None = None,
        k: int = 10,
        include_links: bool = True,
        use_lancedb: bool = True,
        *,
        return_scores: Literal[True],
        max_tlp: str | None = None,
        include_expired: bool = False,
        exclude_superseded: bool = True,
    ) -> list[tuple[MemoryNote, float]]:
        """Retrieve each note paired with its similarity score."""

    @overload
    def retrieve(
        self,
        query: str,
        domain: str | None = None,
        k: int = 10,
        include_links: bool = True,
        use_lancedb: bool = True,
        return_scores: bool = False,
        *,
        max_tlp: str | None = None,
        include_expired: bool = False,
        exclude_superseded: bool = True,
    ) -> list[MemoryNote] | list[tuple[MemoryNote, float]]:
        """Select the result shape at runtime."""

    def retrieve(
        self,
        query: str,
        domain: str | None = None,
        k: int = 10,
        include_links: bool = True,
        use_lancedb: bool = True,
        return_scores: bool = False,
        *,
        max_tlp: str | None = None,
        include_expired: bool = False,
        exclude_superseded: bool = True,
    ) -> list[MemoryNote] | list[tuple[MemoryNote, float]]:
        """
        Retrieve notes relevant to query using LanceDB vector search.
        Falls back to in-memory search if LanceDB unavailable.

        Args:
            return_scores: If True, returns List[Tuple[MemoryNote, float]] with
                similarity scores. Enables proper score fusion in BlendedRetriever
                instead of broken position-rank scoring.
        """
        if k <= 0:
            return []

        def allowed(note: MemoryNote) -> bool:
            return note.eligible(
                domain=domain,
                max_tlp=max_tlp,
                include_expired=include_expired,
                exclude_superseded=exclude_superseded,
            )

        query_vector = get_embedding(query)
        if not self._is_valid_embedding(query_vector):
            return []

        if use_lancedb and self.store.lancedb is not None:
            try:
                results = self._retrieve_via_lancedb(
                    query, domain, k, include_links, query_vector, allowed
                )
                if results:
                    if return_scores:
                        return results  # Already (note, score) tuples
                    return [note for note, _ in results]
            except Exception:
                _logger.warning("lancedb_retrieval_failed_fallback_memory", exc_info=True)

        # Fallback: In-memory cosine similarity (always works)
        results = self._retrieve_via_memory(query, domain, k, include_links, query_vector, allowed)
        if return_scores:
            return results  # Already (note, score) tuples
        return [note for note, _ in results]

    def _retrieve_via_lancedb(
        self,
        query: str,
        domain: str | None,
        k: int,
        include_links: bool,
        query_vector: list[float],
        allowed: Callable[[MemoryNote], bool],
    ) -> list[tuple[MemoryNote, float]]:
        """Retrieve using LanceDB vector similarity search."""

        db = self.store.lancedb
        if db is None:
            return []

        # Get all domain tables to search
        if domain:
            table_names = [f"notes_{domain}"]
        else:
            table_names = [t for t in lance_table_names(db) if t.startswith("notes_")]

        all_results = []

        for table_name in table_names:
            try:
                table = db.open_table(table_name)

                # Refill after filtering stale or unauthorized matches. Hydrate
                # only the new IDs on each round and stop when the index is exhausted.
                depth = 2 * k
                seen: set[str] = set()
                matched = 0
                while True:
                    search = table.search(query_vector)
                    if not hasattr(search, "distance_type"):
                        raise TypeError("LanceDB did not return a vector query builder")
                    rows = (
                        search.distance_type("cosine")
                        .select(["id", "content"])
                        .limit(depth)
                        .to_list()
                    )
                    before = len(seen)
                    for row in rows:
                        nid = row["id"]
                        if nid in seen:
                            continue
                        seen.add(nid)
                        note = self._get_note(nid)
                        if note and allowed(note) and row.get("content") == note.content.raw[:500]:
                            all_results.append((note, 1.0 - row["_distance"]))
                            matched += 1
                            if matched >= k:
                                break
                    if matched >= k or len(rows) < depth or len(seen) == before:
                        break
                    depth *= 2

            except Exception as e:
                _logger.error(
                    "lancedb_search_failed", table_name=table_name, error=str(e), exc_info=True
                )
                continue

        # Sort by similarity score (higher is better)
        all_results.sort(key=lambda x: x[1], reverse=True)
        results = all_results[:k]  # Keep (note, score) tuples

        # Apply entity boost post-retrieval
        results = self._apply_entity_boost_scored(results, query)

        if include_links and results:
            results = self._expand_via_links_scored(results, k * 2, allowed)

        for note, _ in results:
            note.increment_access()

        return results  # List[Tuple[MemoryNote, float]]

    def _entity_multiplier(self, query: str) -> Callable[[MemoryNote], float]:
        """Compare actor identities once per group, regardless of alias spelling."""
        actor_types = ("actor", "intrusion_set", "threat_actor")
        actors: dict[str, str] = {}
        other_keys: set[str] = set()
        for kind, terms in self.extractor.extract_all(query).items():
            for term in terms:
                if kind in actor_types:
                    actors[term] = self.resolver.actor_match_key(kind, term)
                else:
                    other_keys.add(self.resolver.resolve(kind, term))

        keys = other_keys.union(actors.values())
        if not keys:
            return lambda note: 1.0

        # Exact matches use the query spellings, not a historical graph key.
        # Group by identity so repeated aliases cannot multiply the bonus.
        exact_actors: dict[str, list[re.Pattern[str]]] = {}
        if self.exact_match_boost != 1.0:
            for term, key in actors.items():
                words = re.split(r"[\s-]+", term)
                pattern = r"[\s-]+".join(map(re.escape, words))
                exact_actors.setdefault(key, []).append(re.compile(rf"(?<!\w){pattern}(?!\w)"))

        @lru_cache(maxsize=1024)
        def note_key(term: str) -> str:
            # Semantic entities are untyped extractor spellings. Only normalize
            # recognized actors, without sending candidate note terms to TypeDB.
            if term in actors:
                return actors[term]
            kind = mention_type(term.replace("-", " "))
            if kind in actor_types:
                return self.resolver.actor_match_key(kind, term, local_only=True)
            return term

        def multiplier(note: MemoryNote) -> float:
            terms = note.semantic.entities
            matches = keys.intersection(map(note_key, terms) if actors else terms)
            boost = self.entity_boost ** len(matches)
            if self.exact_match_boost != 1.0:
                text = note.content.raw.lower()
                exact = {key for key in other_keys if key.lower() in text}
                for key, patterns in exact_actors.items():
                    if any(pattern.search(text) for pattern in patterns):
                        exact.add(key)
                boost *= self.exact_match_boost ** len(exact)
            return boost

        return multiplier

    def _apply_entity_boost_scored(
        self, results: list[tuple[MemoryNote, float]], query: str
    ) -> list[tuple[MemoryNote, float]]:
        """Apply entity boost to (note, score) tuples, multiplying score by boost factor."""
        multiplier = self._entity_multiplier(query)
        boosted = [(note, score * multiplier(note)) for note, score in results]

        boosted.sort(key=lambda x: x[1], reverse=True)
        return boosted

    def _expand_via_links_scored(
        self,
        initial_results: list[tuple[MemoryNote, float]],
        max_results: int,
        allowed: Callable[[MemoryNote], bool],
    ) -> list[tuple[MemoryNote, float]]:
        """Expand (note, score) results by including directly linked notes with decayed score."""
        all_ids = set(n.id for n, _ in initial_results)
        expanded = list(initial_results)

        for note, score in initial_results:
            for linked_id in note.links.related:
                if len(expanded) >= max_results:
                    break
                linked_note = self._get_note(linked_id)
                if linked_note and linked_note.id not in all_ids and allowed(linked_note):
                    # Linked notes get half the parent's score (hop decay)
                    expanded.append((linked_note, score * 0.5))
                    all_ids.add(linked_note.id)

        return expanded[:max_results]

    def _apply_entity_boost(self, results: list[MemoryNote], query: str) -> list[MemoryNote]:
        """Apply entity boost to retrieved results."""
        return sorted(results, key=self._entity_multiplier(query), reverse=True)

    def _retrieve_via_memory(
        self,
        query: str,
        domain: str | None,
        k: int,
        include_links: bool,
        query_vector: list[float],
        allowed: Callable[[MemoryNote], bool],
    ) -> list[tuple[MemoryNote, float]]:
        """Fallback: In-memory cosine similarity. Returns List[Tuple[MemoryNote, float]]."""
        candidates = self._get_candidates(domain)

        multiplier = self._entity_multiplier(query)

        scored = []
        invalid_embeddings = 0
        for note in candidates:
            if not allowed(note):
                continue
            # Ensure valid embedding before comparison
            note_vector = self._ensure_note_embedding(note)

            if note_vector is None or not self._is_valid_embedding(note_vector):
                invalid_embeddings += 1
                continue

            sim = cosine_similarity(query_vector, note_vector) * multiplier(note)

            if sim >= self.similarity_threshold:
                scored.append((note, sim))

        # Log debug info
        if invalid_embeddings > 0:
            _logger.warning("invalid_embeddings_skipped", count=invalid_embeddings)

        scored.sort(key=lambda x: x[1], reverse=True)
        results = scored[:k]  # Keep (note, score) tuples

        if include_links and results:
            results = self._expand_via_links_scored(results, k * 2, allowed)

        for note, _ in results:
            note.increment_access()

        return results  # List[Tuple[MemoryNote, float]]

    def _expand_via_links(
        self, initial_results: list[MemoryNote], max_results: int
    ) -> list[MemoryNote]:
        """Expand results by including directly linked notes"""
        all_ids = set(n.id for n in initial_results)
        expanded = list(initial_results)

        for note in initial_results:
            for linked_id in note.links.related:
                if len(expanded) >= max_results:
                    break
                linked_note = self._get_note(linked_id)
                if linked_note and linked_note.id not in all_ids:
                    expanded.append(linked_note)
                    all_ids.add(linked_note.id)

        return expanded[:max_results]

    def get_memory_context(
        self,
        query: str,
        domain: str | None = None,
        k: int = 10,
        token_budget: int = 4000,
        max_tlp: str | None = None,
    ) -> str:
        """
        Format retrieved notes for injection into agent prompt.
        """
        notes = self.retrieve(query=query, domain=domain, k=k, max_tlp=max_tlp)[:k]

        if not notes:
            return "No relevant memories found."

        safe_notes = []
        unsafe_count = 0
        for note in notes:
            finding = inspect_prompt_injection(
                f"{note.semantic.context or ''}\n{note.content.raw or ''}"
            )
            if finding is not None:
                unsafe_count += 1
                _logger.warning(
                    "unsafe_memory_context_filtered",
                    note_id=note.id,
                    guard_code=finding.code,
                )
                continue
            safe_notes.append(note)

        if not safe_notes:
            if unsafe_count:
                return "No relevant memories passed safety filtering."
            return "No relevant memories found."

        context_parts = [f"## Relevant Memories ({len(safe_notes)} notes)\n"]

        safe_ids = {n.id for n in safe_notes}
        for i, note in enumerate(safe_notes, 1):
            confidence = note.metadata.confidence
            recency = note.created_at[:10]

            context_parts.append(f"\n### [{i}] {note.id} (confidence: {confidence:.2f}, {recency})")
            context_parts.append(f"Context: {note.semantic.context}")
            context_parts.append(f"Content: {note.content.raw[:300]}...")

            related = [nid for nid in note.links.related if nid in safe_ids]
            if related:
                context_parts.append(f"Related: {', '.join(related)}")

        context = "\n".join(context_parts)
        if len(context) > token_budget * 4:
            context = context[: token_budget * 4] + "\n\n[truncated...]"

        return context
