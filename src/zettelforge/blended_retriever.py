"""
Blended Retriever - Combines vector and graph retrieval results.

Merges results from VectorRetriever and GraphRetriever using
normalized score fusion (RRF-inspired). Notes found by both
sources get combined scores and rank higher.

v2.3.1: Replaced broken position-rank scoring with actual
similarity scores from VectorRetriever. Uses min-max normalization
per signal before weighted fusion.
"""

from collections.abc import Callable

from zettelforge.graph_retriever import ScoredResult
from zettelforge.note_schema import MemoryNote


def _normalize_scores(scored_list: list[tuple]) -> list[tuple]:
    """Min-max normalize scores to [0, 1] range.

    If all scores are equal or list is empty, returns uniform scores.
    """
    if not scored_list:
        return scored_list

    scores = [s for _, s in scored_list]
    min_s = min(scores)
    max_s = max(scores)

    if max_s - min_s < 1e-9:
        # All scores equal — give uniform 0.5
        return [(note, 0.5) for note, _ in scored_list]

    return [(note, (s - min_s) / (max_s - min_s)) for note, s in scored_list]


DEFAULT_SALIENCE_WEIGHT = 0.5
DEFAULT_TIER_MULTIPLIERS: dict[str, float] = {
    "hot": 1.0,
    "warm": 0.5,
    "cold": 0.1,
    "frozen": 0.0,
}


def _apply_salience_and_tier_boosts(
    scores: dict[str, tuple],
    salience_scores: dict[str, float] | None = None,
    tier_multipliers: dict[str, float] | None = None,
    salience_weight: float = DEFAULT_SALIENCE_WEIGHT,
    spacing_strengths: dict[str, float] | None = None,
) -> list[tuple[float, MemoryNote]]:
    """Apply RFC-008 Phase 3 salience boost, tier multiplier, and spacing strength post-fusion.

    Excludes notes whose tier multiplier is 0.0 (e.g. ``frozen``).
    """
    active_multipliers = (
        tier_multipliers if tier_multipliers is not None else DEFAULT_TIER_MULTIPLIERS
    )
    active_salience = salience_scores if salience_scores is not None else {}
    active_spacing = spacing_strengths if spacing_strengths is not None else {}

    final_scored: list[tuple[float, MemoryNote]] = []
    for note_id, (base_score, note) in scores.items():
        tier = getattr(note.metadata, "memory_tier", None) or "warm"
        tier_mult = active_multipliers.get(tier, 0.5)
        if tier_mult == 0.0:
            continue

        salience = active_salience.get(note_id, getattr(note.metadata, "salience_score", 0.5))
        salience_boost = (salience - 0.5) * salience_weight
        spacing_mult = active_spacing.get(note_id, 1.0)
        final_score = base_score * (1.0 + salience_boost) * tier_mult * spacing_mult
        final_scored.append((final_score, note))

    return sorted(final_scored, key=lambda x: x[0], reverse=True)


class BlendedRetriever:
    """Blend vector, graph, and optional lexical (BM25) retrieval results."""

    def blend(
        self,
        vector_results: list[tuple],  # List[Tuple[MemoryNote, float]] - actual similarity scores
        graph_results: list[ScoredResult],
        policy: dict[str, float],
        note_lookup: Callable[[str], MemoryNote | None],
        k: int = 10,
        salience_scores: dict[str, float] | None = None,
        tier_multipliers: dict[str, float] | None = None,
        salience_weight: float = DEFAULT_SALIENCE_WEIGHT,
        spacing_strengths: dict[str, float] | None = None,
        lexical_results: list[tuple] | None = None,
    ) -> list[MemoryNote]:
        """
        Blend vector, graph, and optional lexical (FTS5 BM25) results with
        normalized score fusion.

        Scoring:
        1. Normalize vector scores to [0,1] via min-max
        2. Normalize graph scores to [0,1] via min-max
        3. Normalize optional lexical BM25 scores to [0,1] via min-max
        4. Combine with policy weights (multi-source hits receive additive bonus)
        5. Apply RFC-008 salience boost, tier multiplier, and spacing strength (excluding FROZEN notes)
        6. Sort by combined score, return top-k
        """
        vector_weight = policy.get("vector", 0.5)
        graph_weight = policy.get("graph", 0.5)
        lexical_weight = policy.get("lexical", 0.3)

        active_multipliers = (
            tier_multipliers if tier_multipliers is not None else DEFAULT_TIER_MULTIPLIERS
        )

        def _is_eligible(note: MemoryNote) -> bool:
            tier = getattr(note.metadata, "memory_tier", None) or "warm"
            return active_multipliers.get(tier, 0.5) != 0.0

        vector_by_id: dict[str, MemoryNote] = {note.id: note for note, _ in vector_results}
        lookup_cache: dict[str, MemoryNote | None] = {}

        def _resolve_note(note_id: str) -> MemoryNote | None:
            if note_id in vector_by_id:
                return vector_by_id[note_id]
            if note_id not in lookup_cache:
                lookup_cache[note_id] = note_lookup(note_id)
            return lookup_cache[note_id]

        active_vector = [(note, score) for note, score in vector_results if _is_eligible(note)]

        # Resolve and filter graph candidates BEFORE min-max normalization so
        # frozen/excluded graph hits cannot crush active graph scores to 0.
        active_graph_items: list[tuple[MemoryNote, float]] = []
        for gr in graph_results:
            note = _resolve_note(gr.note_id)
            if note is not None and _is_eligible(note):
                active_graph_items.append((note, gr.score))

        active_lexical: list[tuple[MemoryNote, float]] = [
            (note, score)
            for note, score in (lexical_results or [])
            if note is not None and _is_eligible(note)
        ]

        # Normalize active signals
        norm_vector = _normalize_scores(active_vector)
        norm_graph = _normalize_scores(active_graph_items)
        norm_lexical = _normalize_scores(active_lexical)

        # Build combined score map: note_id -> (blended_score, MemoryNote)
        scores: dict[str, tuple] = {}

        # Vector signal
        for note, norm_score in norm_vector:
            blended = norm_score * vector_weight
            scores[note.id] = (blended, note)

        # Graph signal
        for note, norm_score in norm_graph:
            graph_score = norm_score * graph_weight
            if note.id in scores:
                existing_score, existing_note = scores[note.id]
                scores[note.id] = (existing_score + graph_score, existing_note)
            else:
                scores[note.id] = (graph_score, note)

        # Lexical BM25 signal (3rd channel for exact CTI artifacts)
        for note, norm_score in norm_lexical:
            lex_score = norm_score * lexical_weight
            if note.id in scores:
                existing_score, existing_note = scores[note.id]
                scores[note.id] = (existing_score + lex_score, existing_note)
            else:
                scores[note.id] = (lex_score, note)

        ranked = _apply_salience_and_tier_boosts(
            scores,
            salience_scores=salience_scores,
            tier_multipliers=tier_multipliers,
            salience_weight=salience_weight,
            spacing_strengths=spacing_strengths,
        )
        return [note for _, note in ranked[:k]]

    def blend_rrf(
        self,
        vector_results: list[tuple],  # List[Tuple[MemoryNote, float]]
        graph_results: list[ScoredResult],
        note_lookup: Callable[[str], MemoryNote | None],
        k: int = 10,
        rrf_k: int = 60,
        salience_scores: dict[str, float] | None = None,
        tier_multipliers: dict[str, float] | None = None,
        salience_weight: float = DEFAULT_SALIENCE_WEIGHT,
        spacing_strengths: dict[str, float] | None = None,
        lexical_results: list[tuple] | None = None,
    ) -> list[MemoryNote]:
        """
        Reciprocal Rank Fusion (RRF) — rank-based fusion that is robust
        to score scale differences across vector, graph, and lexical signals.

        RRF score = sum(1 / (k + rank)) across all signals.
        Salience, tier, and spacing boosts are applied post-fusion as in blend().
        """
        active_multipliers = (
            tier_multipliers if tier_multipliers is not None else DEFAULT_TIER_MULTIPLIERS
        )

        def _is_eligible(note: MemoryNote) -> bool:
            tier = getattr(note.metadata, "memory_tier", None) or "warm"
            return active_multipliers.get(tier, 0.5) != 0.0

        vector_by_id: dict[str, MemoryNote] = {note.id: note for note, _ in vector_results}
        lookup_cache: dict[str, MemoryNote | None] = {}

        def _resolve_note(note_id: str) -> MemoryNote | None:
            if note_id in vector_by_id:
                return vector_by_id[note_id]
            if note_id not in lookup_cache:
                lookup_cache[note_id] = note_lookup(note_id)
            return lookup_cache[note_id]

        scores: dict[str, tuple] = {}

        # Vector signal — rank eligible candidates by original similarity score
        sorted_vector = sorted(
            [(note, sc) for note, sc in vector_results if _is_eligible(note)],
            key=lambda x: x[1],
            reverse=True,
        )
        for rank, (note, _) in enumerate(sorted_vector, 1):
            rrf_score = 1.0 / (rrf_k + rank)
            scores[note.id] = (rrf_score, note)

        # Graph signal — rank eligible graph hits without frozen rank distortion
        eligible_graph_rank = 0
        for gr in graph_results:
            note = _resolve_note(gr.note_id)
            if note is None or not _is_eligible(note):
                continue
            eligible_graph_rank += 1
            rrf_score = 1.0 / (rrf_k + eligible_graph_rank)
            if note.id in scores:
                existing_score, existing_note = scores[note.id]
                scores[note.id] = (existing_score + rrf_score, existing_note)
            else:
                scores[note.id] = (rrf_score, note)

        # Lexical BM25 signal
        sorted_lexical = sorted(
            [
                (note, sc)
                for note, sc in (lexical_results or [])
                if note is not None and _is_eligible(note)
            ],
            key=lambda x: x[1],
            reverse=True,
        )
        for rank, (note, _) in enumerate(sorted_lexical, 1):
            rrf_score = 1.0 / (rrf_k + rank)
            if note.id in scores:
                existing_score, existing_note = scores[note.id]
                scores[note.id] = (existing_score + rrf_score, existing_note)
            else:
                scores[note.id] = (rrf_score, note)

        ranked = _apply_salience_and_tier_boosts(
            scores,
            salience_scores=salience_scores,
            tier_multipliers=tier_multipliers,
            salience_weight=salience_weight,
            spacing_strengths=spacing_strengths,
        )
        return [note for _, note in ranked[:k]]
