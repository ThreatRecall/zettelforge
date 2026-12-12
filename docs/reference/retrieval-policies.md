---
title: "Retrieval Policies Reference"
description: "Intent classification, policy weight mapping, scoring formulas, and merge algorithm for the BlendedRetriever pipeline."
diataxis_type: "reference"
audience: "Senior CTI Practitioner"
tags:
  - retrieval
  - intent-classification
  - vector-search
  - graph-traversal
  - blended-retriever
last_updated: "2026-12-11"
version: "2.10.0"
---

# Retrieval Policies Reference

Modules: `zettelforge.intent_classifier`, `zettelforge.vector_retriever`, `zettelforge.graph_retriever`, `zettelforge.blended_retriever`

---

## Intent Types

```python
from zettelforge.intent_classifier import QueryIntent

class QueryIntent(Enum):
    FACTUAL = "factual"
    TEMPORAL = "temporal"
    RELATIONAL = "relational"
    CAUSAL = "causal"
    EXPLORATORY = "exploratory"
    UNKNOWN = "unknown"
```

| Intent | Description | Example Query |
|:-------|:------------|:--------------|
| `FACTUAL` | Entity lookup, direct fact retrieval | "What CVE was used in the SolarWinds attack?" |
| `TEMPORAL` | Time-based queries, timeline reconstruction | "What changed since the last incident?" |
| `RELATIONAL` | Graph traversal, relationship mapping | "Who uses Cobalt Strike?" |
| `CAUSAL` | Cause-effect chains | "Why did the attacker pivot to the domain controller?" |
| `EXPLORATORY` | General exploration, broad context | "Tell me about APT28" |
| `UNKNOWN` | Ambiguous or unclassifiable | Fallback when classification confidence is low |

---

## Intent Classification

### Keyword Matching (Primary)

The classifier scores each intent by counting keyword matches against the query.

| Intent | Keywords |
|:-------|:---------|
| `FACTUAL` | `cve-`, `cve `, `vulnerability`, `exploit`, `malware`, `tool`, `actor`, `apt`, `threat`, `what is`, `what was`, `which` |
| `TEMPORAL` | `when`, `timeline`, `since`, `before`, `after`, `changed`, `history`, `previously`, `earlier`, `latest`, `recent` |
| `RELATIONAL` | `who uses`, `who targets`, `who conducts`, `related to`, `connected to`, `associated with`, `linked to`, `uses tool` |
| `CAUSAL` | `why`, `because`, `caused by`, `enables`, `leads to`, `results in`, `due to`, `reason for` |
| `EXPLORATORY` | `tell me about`, `explain`, `describe`, `overview`, `information on`, `details about`, `context` |

**Classification logic:**
1. Count keyword hits per intent.
2. If best score >= 2: return intent with confidence = `min(1.0, score / 4)`. Method: `keyword`.
3. If best score < 2 and LLM fallback enabled: classify via LLM. Method: `llm`. Confidence: `0.8`.
4. If LLM fallback disabled or fails: return `EXPLORATORY` with confidence `0.3`. Method: `default`.

### LLM Fallback

Model: configured via `llm.model` (default `qwen3.5:9b`). Temperature: `0.1`. Max tokens: `20`.

---

## Policy Weights

Each intent maps to a retrieval policy that controls how results from different retrievers are weighted and merged.

| Intent | `vector` | `entity_index` | `graph` | `temporal` | `top_k` |
|:-------|:---------|:----------------|:--------|:-----------|:--------|
| `FACTUAL` | 0.3 | 0.7 | 0.2 | 0.0 | 3 |
| `TEMPORAL` | 0.2 | 0.1 | 0.2 | 0.5 | 5 |
| `RELATIONAL` | 0.2 | 0.2 | 0.5 | 0.1 | 10 |
| `CAUSAL` | 0.1 | 0.1 | 0.6 | 0.2 | 10 |
| `EXPLORATORY` | 0.5 | 0.2 | 0.2 | 0.1 | 10 |
| `UNKNOWN` | 0.4 | 0.2 | 0.2 | 0.2 | 5 |

**Weight semantics:** Weights control the contribution of each retrieval source to the final blended score. They do not need to sum to 1.0 (the BlendedRetriever normalizes implicitly through score combination). `top_k` is the suggested number of results to return.

---

## VectorRetriever Scoring

Module: `zettelforge.vector_retriever`

### Base Similarity

```python
score = cosine_similarity(query_vector, note_vector)
```

Where `cosine_similarity(a, b) = dot(a, b) / (norm(a) * norm(b))`.

The default fastembed model is `nomic-ai/nomic-embed-text-v1.5-Q` (768 dimensions). The configured model and `embedding.dimensions` must agree. Changing models requires an offline rebuild, even when the dimensions match.

### Entity Boost

Applied when query entities overlap with note entities:

```python
boosted_score = base_score * (entity_boost ** overlap_count)
```

| `VectorRetriever` constructor parameter | Default |
|:----------------------------------------|:--------|
| `entity_boost` | `2.5` |
| `exact_match_boost` | `1.0` |

Exact match boost is applied multiplicatively when a query entity string appears verbatim in the note's raw content.

### Similarity Threshold

In-memory scoring keeps candidates with a boosted score at or above
`VectorRetriever.similarity_threshold` (default `0.15`). `MemoryManager` uses
the constructor defaults for the threshold and entity boost. The configured
`retrieval.similarity_threshold` default of `0.25` does not set this cutoff.
LanceDB candidates are ranked by cosine similarity and the top `k` receive
the entity boost without a similarity cutoff.

### Embedding Validation

Valid embeddings have the configured dimensions, finite numeric components
and at least one nonzero component. In-memory scoring can regenerate a
missing or invalid note vector when `regenerate_invalid_embeddings` is enabled
and the note's marking permits the configured provider. A note without a
usable vector is skipped for that scan.

If the provider fails, `get_embedding()` logs `embedding_unavailable` and
returns an empty list. A later request can retry. An invalid query vector
skips vector retrieval while graph and lexical retrieval remain available.

### LanceDB vs. In-Memory

| Mode | Trigger | Score Calculation |
|:-----|:--------|:------------------|
| LanceDB | `use_lancedb=True` and LanceDB returns usable candidates | `similarity = 1.0 - cosine_distance` |
| In-memory | LanceDB disabled, unavailable or returns no usable candidates | Direct cosine similarity |

With the SQLite backend, `MemoryManager` resolves candidate IDs against
SQLite and supplies the notes for in-memory scans. LanceDB searches up to
`2 * k` rows per domain, then checks each candidate's stored content prefix
against the current note before ranking.

Exact cosine search is the default. An [offline rebuild](../how-to/maintain-lancedb.md)
with `--ann-min-rows N` creates a cosine IVF_FLAT index only for domains with
at least `N` rows at rebuild time. IVF_FLAT uses `round(sqrt(rows))` partitions
and may miss neighbors outside the partitions searched. Crossing the
threshold on a later write does not create an index.

---

## GraphRetriever Scoring

Module: `zettelforge.graph_retriever`

### BFS Traversal

Starting from each query entity, BFS traverses the knowledge graph up to `max_depth` hops.

```python
max_depth = retrieval.max_graph_depth  # default: 2
```

### Score Formula

```python
score = 1.0 / (1.0 + hop_distance)
```

| Hops | Score |
|:-----|:------|
| 0 | 1.000 |
| 1 | 0.500 |
| 2 | 0.333 |
| 3 | 0.250 |

When multiple paths reach the same note, the path with the highest score (fewest hops) wins.

### ScoredResult

```python
@dataclass
class ScoredResult:
    note_id: str
    score: float
    hops: int
    path: List[str]  # e.g., ["actor:APT28", "tool:Mimikatz", "note:note_20240315_..."]
```

---

## BlendedRetriever Merge Algorithm

Module: `zettelforge.blended_retriever`

### Input

| Source | Type | Content |
|:-------|:-----|:--------|
| `vector_results` | `list[tuple[MemoryNote, float]]` | Notes paired with actual similarity scores from `VectorRetriever` |
| `graph_results` | `list[ScoredResult]` | Scored notes from `GraphRetriever` |
| `policy` | `dict[str, float]` | Intent-based weight dictionary (`vector`, `graph`) |
| `salience_scores` | `dict[str, float] \| None` | Optional per-note salience overrides (falls back to `note.metadata.salience_score`, default `0.5`) |
| `tier_multipliers` | `dict[str, float] \| None` | Optional tier multiplier map (defaults: `hot=1.0`, `warm=0.5`, `cold=0.1`, `frozen=0.0`) |
| `salience_weight` | `float` | Scaling weight for `(salience - 0.5)` boost (default `0.5`, configured via `retrieval_weights.salience_weight`) |
| `spacing_strengths` | `dict[str, float] \| None` | Optional per-note RFC-008 spacing strength multipliers from `memory_strength()` (defaults to `1.0` per note when omitted; populated by `MemoryManager.recall()` when `spacing.enabled` is true) |
| `lexical_results` | `list[tuple[MemoryNote, float]] \| None` | Optional SQLite FTS5 BM25 lexical hits (`SQLiteBackend.search_lexical()`) preserving exact CTI tokens (mutexes, registry paths, flags, hashes) |

### Normalized Score Fusion (`blend()`)

```
1. Filter out ineligible notes whose tier multiplier is 0.0 (e.g. memory_tier == "frozen")
   BEFORE min-max normalization so excluded hits cannot distort active scores.

2. Min-max normalize active vector similarity scores, graph BFS scores,
   and optional FTS5 BM25 lexical scores independently to [0.0, 1.0]
   (if all scores in a channel are equal, assign uniform 0.5).

3. Combine weighted signals:
     vector_contrib  = norm_vector_score  * policy["vector"]
     graph_contrib   = norm_graph_score   * policy["graph"]
     lexical_contrib = norm_lexical_score * policy.get("lexical", 0.3)
   Notes found by multiple channels receive additive scores.

4. Apply RFC-008 post-fusion salience boost, tier multiplier, and spacing strength:
     salience_boost = (salience_score - 0.5) * salience_weight
     final_score    = base_score * (1.0 + salience_boost) * tier_multiplier * spacing_strength

5. Sort descending by final_score and return top k notes.
```

> **Protected CTI decay floor:** Authoritative and durable CTI notes (`metadata.tier == "A"`, `metadata.persistence_semantics == "knowledge"`, `metadata.vuln.cisa_kev == True`, or `metadata.detection is not None`) are capped at `MemoryTier.COLD` (`0.1` multiplier) by `tiered_decay.compute_tier()` and never auto-freeze to `FROZEN` (`0.0`).

### Reciprocal Rank Fusion (`blend_rrf()`)

`BlendedRetriever.blend_rrf()` provides rank-based fusion (`1 / (rrf_k + rank)`, default `rrf_k=60`) across eligible vector, graph, and optional lexical BM25 hits, followed by the same RFC-008 salience boost, tier multiplier, and spacing strength pass.

### Method Signatures

```python
class BlendedRetriever:
    def blend(
        self,
        vector_results: list[tuple],
        graph_results: list[ScoredResult],
        policy: dict[str, float],
        note_lookup: Callable[[str], MemoryNote | None],
        k: int = 10,
        salience_scores: dict[str, float] | None = None,
        tier_multipliers: dict[str, float] | None = None,
        salience_weight: float = 0.5,
        spacing_strengths: dict[str, float] | None = None,
        lexical_results: list[tuple] | None = None,
    ) -> list[MemoryNote]

    def blend_rrf(
        self,
        vector_results: list[tuple],
        graph_results: list[ScoredResult],
        note_lookup: Callable[[str], MemoryNote | None],
        k: int = 10,
        rrf_k: int = 60,
        salience_scores: dict[str, float] | None = None,
        tier_multipliers: dict[str, float] | None = None,
        salience_weight: float = 0.5,
        spacing_strengths: dict[str, float] | None = None,
        lexical_results: list[tuple] | None = None,
    ) -> list[MemoryNote]
```

---

## Cross-Encoder Reranking & Fanout Guard

After blending, `MemoryManager.recall()` optionally reranks top candidates using an ONNX cross-encoder (`retrieval.rerank_model`, default `Xenova/ms-marco-MiniLM-L-6-v2`):

| Parameter | Config Key | Default | Description |
|:----------|:-----------|:--------|:------------|
| `rerank_enabled` | `retrieval.rerank_enabled` | `true` | Kill switch (`ZETTELFORGE_RERANK_ENABLED=false`) |
| `rerank_max_candidates` | `retrieval.rerank_max_candidates` | `8` | Max blended candidates passed to cross-encoder |
| `rerank_doc_chars` | `retrieval.rerank_doc_chars` | `256` | Max characters per candidate document passed to cross-encoder |
| `rerank_threads` | `retrieval.rerank_threads` | `8` | ONNX intra-op thread count for cross-encoder |
| `entity_max_fanout` | `retrieval.entity_max_fanout` | `25` | Entities mapped to more notes than this are skipped in graph/entity augmentation |

---

## Full Retrieval Pipeline

```
Query
  |
  v
Prompt-injection guard (AGE-127)
  |
  v
IntentClassifier.classify(query) -> QueryIntent + traversal policy weights
  |
  v
[3-Way Retrieval]
  +--> VectorRetriever.retrieve(query, domain, k)
  |      cosine similarity + entity boost + link expansion
  |      (no usable query vector -> skip this channel)
  |
  +--> GraphRetriever.retrieve_note_ids(query_entities, max_depth)
  |      BFS from resolved entities (skipping high-fanout entities > entity_max_fanout,
  |      enforcing temporal edge validity + optional max_tlp), score = 1/(1+hops)
  |
  +--> SQLiteBackend.search_lexical(query, domain, limit)
         synchronized CTI-friendly FTS5 BM25 (exact mutexes, registry paths, flags, hashes)
  |
  v
BlendedRetriever.blend(...)
  +--> Filter frozen notes -> min-max normalize (vector, graph, lexical) -> weighted additive fusion
       -> RFC-008 salience boost, tier multiplier (hot/warm/cold), & spacing strength -> top-k
  |
  v
Cross-encoder reranking (if retrieval.rerank_enabled)
  |
  v
Filter superseded, expired (note TTL), and above-max_tlp notes
  |
  v
Increment access counts
  |
  v
list[MemoryNote]
```

---

## LLM Quick Reference

ZettelForge's retrieval pipeline validates the query against the AGE-127 prompt-injection guard, classifies query intent, and runs 3-way hybrid retrieval (vector + graph + synchronized SQLite FTS5 BM25) before blending results with intent-specific policy weights, RFC-008 salience/spacing/tier boosts, cross-encoder reranking, and `max_tlp` filtering.

**Intent classification** uses keyword matching first, with LLM fallback for ambiguous low-signal queries. Six intent types exist: `FACTUAL`, `TEMPORAL`, `RELATIONAL`, `CAUSAL`, `EXPLORATORY`, and `UNKNOWN`.

**VectorRetriever** uses cosine similarity and a multiplicative `entity_boost^overlap_count` (default base `2.5`). Only in-memory scoring applies the `0.15` default threshold. LanceDB uses exact search by default and supports opt-in IVF_FLAT.

**GraphRetriever** runs BFS from alias-resolved query entities (`score = 1/(1+hops)`, default `max_depth=2`), skipping high-fanout entities above `retrieval.entity_max_fanout` (`25`), and enforcing temporal edge validity (`valid_from`/`valid_until`/`revoked`) and optional `max_tlp`.

**SQLite FTS5 (`search_lexical()`)** scores exact CTI tokens (mutexes, registry paths, CLI flags, hashes) via BM25 over `notes_fts` and serves as the local fallback when the overall recall pipeline exceeds `governance.limits.recall_timeout_seconds`.

**BlendedRetriever** filters out `frozen` notes (tier multiplier `0.0`) before min-max normalizing vector, graph, and lexical scores to `[0, 1]`, combines signals with policy weights (multi-channel hits receive additive scores), and applies the RFC-008 post-fusion formula `base_score * (1 + (salience - 0.5) * salience_weight) * tier_multiplier * spacing_strength` (`hot=1.0`, `warm=0.5`, `cold=0.1`, `frozen=0.0`; authoritative/durable CTI notes are capped at `cold`). `blend_rrf()` offers 3-way rank-based RRF fusion with the same post-fusion boosts. Final candidates (up to `rerank_max_candidates=8`, truncated to `rerank_doc_chars=256`) are reordered by `Xenova/ms-marco-MiniLM-L-6-v2` when `retrieval.rerank_enabled` is true.
