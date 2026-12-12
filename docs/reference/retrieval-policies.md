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
version: "2.11.0"
---

# Retrieval Policies Reference

This page covers **v2.11.0 source**. The published **v2.10.0** release predates the technique expansion, chunk selection and passage ranking described here. For the measured effect on each workload and open limitations, see [qualification](qualification.md).

## Choosing a lookup

```python
from zettelforge.memory_manager import MemoryManager

mm = MemoryManager()
reports = mm.recall("T1059.001", domain="cti", k=5, max_tlp="TLP:AMBER")
indexed = mm.recall_entity(
    "attack_pattern", "T1059.001", domain="cti", k=5, max_tlp="TLP:AMBER",
)
```

- `recall()` searches reports by meaning, graph connections and text. A recognized technique ID can also find reports containing its title.
- `recall_entity()` looks up indexed mentions and checks each matched note before counting it toward `k`. Use it when the entity itself matters.
- `get_context()` formats vector hits for a prompt. It can return no context during an embedding outage even when hybrid recall finds lexical hits.

These methods exclude expired and superseded notes by default. Set `domain` and `max_tlp` explicitly when results need those boundaries. See the [MemoryManager API](memory-manager-api.md#read-methods) for historical options.

## ATT&CK queries and report chunks

The offline Enterprise ATT&CK 20.1 vocabulary maps active technique IDs to names. A complete ID in `cti`, `threat_intel` or an unscoped search triggers two lexical lookups. The first preserves literal ID matches, and the second adds title hits. The title also drives the vector query and cross-encoder. Literal IDs in the selected pool retain priority after reranking. A parent ID does not count as a literal match inside a dotted sub-technique ID.

A complete technique title in an explicit `cti` or `threat_intel` search also puts lexical hits first. Ordinary questions, partial titles and other domains use regular blending. A title hit is a search lead and requires source review before attaching a technique label.

For chunked reports, provide a nonempty, distinct `source_ref` to `remember_chunked()`. The manager recognizes the resulting `report-id#c0`, `report-id#c1` pattern. It takes one passage per domain and report first, then uses additional passages to fill the available slots. This preference applies within the candidate pool. It can still return several chunks from the same report. The separate `remember_report()` fact extraction path uses a different naming convention.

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

The classifier counts matching substrings in the lowercased query. The table lists examples.

| Intent | Keywords |
|:-------|:---------|
| `FACTUAL` | `cve-`, `cve `, `vulnerability`, `exploit`, `threat`, `what is`, `who is`, `identify` |
| `TEMPORAL` | `when`, `timeline`, `since`, `before`, `after`, `changed`, `history`, `previously`, `earlier`, `latest`, `recent` |
| `RELATIONAL` | `who uses`, `who targets`, `who conducts`, `related to`, `connected to`, `associated with`, `linked to`, `uses tool` |
| `CAUSAL` | `why`, `because`, `caused by`, `enables`, `leads to`, `results in`, `due to`, `reason for` |
| `EXPLORATORY` | `tell me about`, `explain`, `describe`, `overview`, `information on`, `details about`, `context` |

For two or more hits on the highest-scoring intent, the classifier returns that intent with confidence `min(1.0, score / 4)`. One hit with no competing intent yields confidence `0.6`. Otherwise the default classifier returns `EXPLORATORY` with confidence `0.3`.

### LLM Fallback

The default manager uses keyword classification only. An explicitly constructed `IntentClassifier(use_llm_fallback=True)` can ask the configured model to resolve ambiguous queries with up to 20 tokens at temperature 0.1. A recognized answer gets confidence `0.8`. If the call fails or returns an unrecognized intent, the classifier returns `EXPLORATORY` at `0.5`.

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

The table shows the policy returned by `get_traversal_policy()`. The default blender consumes `vector`, `graph` and a lexical weight of `0.3`. It adds weighted channel scores without renormalizing their weights. The manager handles entity and temporal logic separately. The caller's `k` controls the final result limit.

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

With SQLite, the manager resolves LanceDB IDs against the current note store. For a vector request of size `k`, LanceDB starts with up to `2 * k` rows per domain. It checks the stored prefix against the first 500 characters of the current note and applies the domain, TLP and lifecycle filters. When excluded rows leave too few hits, the search doubles its depth until it has sufficient matches, exhausts the table or finds no new IDs. A prefix match alone cannot detect edits beyond character 500.

Exact cosine search is the default. An [offline rebuild](../how-to/maintain-lancedb.md)
with `--ann-min-rows N` creates a cosine IVF_FLAT index only for domains with
at least `N` rows at rebuild time. IVF_FLAT uses `round(sqrt(rows))` partitions
and may miss neighbors outside the partitions searched. Crossing the
threshold on a later write does not create an index.

---

## SQLite FTS5 lexical search

The SQLite backend normalizes query text, quotes up to 24 tokens of at least two characters and joins them with `OR`. It ranks matching notes using FTS5's `rank` column and returns positive BM25 scores for fusion. Domain, supersession, TLP and TTL predicates run before the SQL limit. Strong token overlap can match a report even when the exact phrase is absent.

If vector retrieval fails, graph and lexical retrieval can still contribute. If the entire recall pipeline exceeds `governance.limits.recall_timeout_seconds`, the manager runs a separate filtered lexical search. That fallback keeps technique expansion and chunk selection but skips the cross-encoder. If FTS5 is unavailable or the search fails it returns an empty list.

---

## GraphRetriever Scoring

Module: `zettelforge.graph_retriever`

### BFS Traversal

The manager searches the graph of the current store breadth-first, starting from alias-resolved query entities. Hybrid recall requests two hops. The manager skips query entities whose note fanout exceeds `retrieval.entity_max_fanout` (default 25). A nonpositive value disables that guard.

By default, traversal skips revoked and out-of-window edges. Stored source notes are checked against the requested filters. Use `include_expired=True` in `recall()` only for historical retrieval. For edge validity at a specific time, use the [graph methods](memory-manager-api.md#graph-methods).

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

Before applying the final `k` limit, `MemoryManager.recall()` can reorder up to `rerank_max_candidates` eligible notes with an ONNX cross-encoder (`retrieval.rerank_model`, default `Xenova/ms-marco-MiniLM-L-6-v2`). Even `k=1` can compare several notes. It skips reranking for fewer than two eligible candidates and keeps the previous order if reranking fails.

For a long note the cross-encoder sees a bounded verbatim passage. The selector prefers a complete query phrase, then the most distinct query terms within the character budget. It breaks ties by proximity and then earliest occurrence. With no match it uses the prefix. The character limit bounds model input. Finding the passage can still require a scan of the full note.

| Parameter | Config Key | Default | Description |
|:----------|:-----------|:--------|:------------|
| `rerank_enabled` | `retrieval.rerank_enabled` | `true` | Set `ZETTELFORGE_RERANK_ENABLED=false` to skip cross-encoder inference. |
| `rerank_max_candidates` | `retrieval.rerank_max_candidates` | `8` | Maximum selected notes passed to the cross-encoder |
| `rerank_doc_chars` | `retrieval.rerank_doc_chars` | `256` | Max characters per candidate document passed to cross-encoder |
| `rerank_threads` | `retrieval.rerank_threads` | `8` | ONNX intra-op thread count for cross-encoder |
| `entity_max_fanout` | `retrieval.entity_max_fanout` | `25` | Entities mapped to more notes than this are skipped in graph/entity augmentation |

---

## Full Retrieval Pipeline

```text
Query guard, keyword intent and entity resolution
  |
  +-- Vector search with optional link expansion
  +-- Graph traversal with fanout and validity checks
  +-- SQLite FTS5 with optional technique title expansion
  |
  v
Eligible channel hits -> tier filter -> score normalization and fusion
  |
  v
Salience, lifecycle and spacing adjustments
  |
  v
Entity and causal additions, lexical priority for recognized CTI queries
  |
  v
Eligibility check -> literal ID priority -> distinct report selection
  |
  v
Optional passage reranking -> restore literal ID priority -> select up to k
  |
  v
Recheck current notes and record access -> list[MemoryNote]
```

## LLM Quick Reference

Use `recall(query, domain=..., k=..., max_tlp=...)` for hybrid search. The manager combines vector, graph and FTS5 signals with lifecycle and salience adjustments. It prioritizes lexical hits for recognized technique queries, prefers distinct reports and optionally reranks the first eight notes using passages of up to 256 characters each. Direct entity lookup, vector context and synthesis use different selection rules. A retrieved note or title match alone cannot establish that a claim is true.
