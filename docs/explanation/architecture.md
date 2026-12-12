---
title: "Why SQLite + LanceDB"
description: "ZettelForge architecture: SQLite + LanceDB hybrid storage, dual-stream write pipeline, blended retrieval with intent classification, and the data model for CTI memory."
diataxis_type: explanation
audience: "Senior CTI Practitioner"
tags: [architecture, sqlite, lancedb, design-decisions]
last_updated: "2026-12-02"
version: "2.9.0"
---

# Why SQLite + LanceDB (Not One or the Other)

ZettelForge uses two storage engines where most systems use one. SQLite (WAL mode) handles structured data (notes, synchronized FTS5 BM25 lexical index, knowledge graph, entity index, crash-safe enrichment ledger) with ACID guarantees. LanceDB handles dense vector search. This is a deliberate architectural choice, not accidental complexity.

> **Note:** The optional `zettelforge-enterprise` extension replaces SQLite with TypeDB for teams needing STIX 2.1 schema enforcement and inference rules. The architecture rationale below applies to both backends — only the ontology layer implementation differs.

## Where reviewed decisions belong

A mutable graph edge can answer whether an exception is valid on Wednesday.
Replacing that edge on Friday can erase what a reviewer knew on Wednesday.
The optional [decision journal](../reference/decision-memory.md) in v2.12.0
source keeps both versions. It separates when an assertion applied from
when the store received it. A case revision links to the exact evidence
the reviewer used. Automatic relationship extraction never grants an exception.

A reviewer can [compare the two answers](../how-to/replay-a-decision.md) without
a vector search or a model call. The journal checks current permissions before
returning any past record. It remains local SQLite storage even when ordinary
graph queries use another backend.

In v2.13.0 the [decision reader](../how-to/review-decisions-over-mcp.md)
binds a tenant and scope at process startup. It opens the journal read-only
and checks linked note eligibility in the sibling SQLite store. It never
constructs the ordinary manager or exposes the seven note tools. A client
cannot override the binding through tool arguments.

[Relationship suggestions](../how-to/review-relationships.md) travel through
the ordinary ingestion pipeline. The manager resolves endpoint aliases before
the SQLite write transaction. A candidate is stored with its note, evidence
range and source digest. Inspection can end at that edge. Ranked graph
retrieval, shortest paths and the Neo4j edge projection skip it. A reviewer
who accepts the evidence records a separate fact in the journal.

## The Problem with One Database

CTI analysis operates on two fundamentally different data types:

1. **Structured intelligence** — entities with typed relationships, confidence scores, temporal validity, and ontological constraints. "APT28 uses Cobalt Strike" is a typed relationship between a `threat-actor` and a `malware` entity, with confidence 0.85, valid from January 2024.

2. **Unstructured context** — raw text, analyst notes, news articles, conversation logs. "The ransomware encrypted all files on the domain controller using AES-256" is a passage that should be retrievable by semantic similarity but doesn't decompose cleanly into typed entities.

No single database handles both well:

| Capability | Graph DB alone | Vector DB alone |
|:-----------|:---------------|:----------------|
| Typed relationships | Strong | None |
| Multi-hop traversal | Strong | None |
| Inference rules | Strong (TypeDB) | None |
| Semantic search | None | Strong |
| Unstructured text | Poor fit | Natural fit |
| Schema enforcement | Strong | None |
| Temporal validity | Via edge properties | Via metadata only |
| Alias resolution | Via inference | Manual lookup |

## The Hybrid Decision

```mermaid
graph LR
    subgraph "TypeDB — Ontology Layer"
        A[threat-actor: APT28]
        B[malware: Cobalt Strike]
        C[vulnerability: CVE-2024-1111]
        A -->|uses| B
        A -->|targets| C
    end

    subgraph "LanceDB — Conversational Layer"
        N1["note_001: 'APT28 uses Cobalt Strike<br/>for lateral movement...'<br/>vector: [0.12, 0.34, ...]"]
        N2["note_002: 'Cobalt Strike beacon<br/>detected on 10.0.0.15...'<br/>vector: [0.56, 0.78, ...]"]
    end

    A -.->|mentioned-in| N1
    B -.->|mentioned-in| N2

    style A fill:#1a472a,color:#fff
    style B fill:#1a472a,color:#fff
    style C fill:#1a472a,color:#fff
    style N1 fill:#1a2a47,color:#fff
    style N2 fill:#1a2a47,color:#fff
```

**TypeDB owns the truth.** When an analyst asks "what tools does APT28 use?", TypeDB answers definitively from its STIX 2.1 typed relationships. The answer includes confidence scores, temporal validity windows, and can traverse multi-hop paths (APT28 → campaign → malware) using inference.

**LanceDB owns the context.** When an analyst asks "what happened with the ransomware incident?", LanceDB finds semantically similar notes via vector search. The answer is grounded in the actual text the analyst stored, not just entity relationships.

**The bridge is `mentioned-in`.** Every time a note is stored, entity extraction identifies STIX entities in the text and creates `mentioned-in` relations in TypeDB. This means a graph query for "all notes about APT28" traverses TypeDB to find note IDs, then LanceDB retrieves the actual content. The `BlendedRetriever` merges vector, graph, and SQLite FTS5 BM25 lexical retrieval paths using intent-based weights.

## Why TypeDB Specifically

The choice of TypeDB over Neo4j, FalkorDB, or ArangoDB was driven by three capabilities:

**1. STIX 2.1 as a native schema.** TypeDB's type system — with abstract entity inheritance, typed relation roles, and attribute constraints — maps naturally to STIX. `threat-actor sub stix-domain-object` inherits 8 shared attributes while adding actor-specific fields. This is schema enforcement, not convention.

**2. Inference functions.** TypeDB can compute relationships that aren't explicitly stored. The `get_aliases` function resolves alias chains transitively — if "Fancy Bear" is aliased to "APT28" and "Strontium" is aliased to "APT28", a query for aliases of "Strontium" returns "Fancy Bear" without a direct edge between them.

**3. Apache-2.0 licensing.** For a CTI platform that may be deployed in government or defense environments, unambiguous open-source licensing matters.

## Why LanceDB Specifically

LanceDB was chosen for the vector layer because:

- **Embedded deployment** — no separate server process, runs in-process via Python
- **IVF_PQ indexing** — balanced performance/accuracy for the 768-dimensional embedding space
- **Columnar storage** — efficient for the append-heavy write pattern of note ingestion
- **Zero external dependencies** — just `pip install lancedb`

## Local-First AI: fastembed + Ollama / In-Process / LiteLLM

ZettelForge runs embeddings in-process by default and supports local or cloud LLM providers:

- **Embeddings**: `fastembed` runs `nomic-ai/nomic-embed-text-v1.5-Q` as an in-process ONNX model (768-dim, ~130 MB, ~7 ms/embed), eliminating the latency and operational overhead of an external embedding server.
- **LLM**: Defaults to local `ollama` (`qwen3.5:9b`, 180 s timeout). Fully air-gapped in-process inference (`provider: local` via `llama-cpp-python` or `onnxruntime-genai`) and cloud routing (`provider: litellm`, 100+ providers, guarded during `synthesize()` by `governance.cloud_max_tlp`) are also supported via `config.yaml`.

## The Cost of Two Databases

The hybrid architecture adds operational complexity:

- Two data stores to back up
- Optional external graph backends (TypeDB for Enterprise, Neo4j for opt-in shortest-path acceleration) require running a server
- The `mentioned-in` bridge can become inconsistent if one database is modified without the other
- Cache invalidation spans both systems

ZettelForge mitigates this with embedded defaults and graceful degradation — Community runs entirely on embedded SQLite WAL + LanceDB, Enterprise TypeDB falls back transparently if unreachable, and if LanceDB vector search times out or errors during `recall()`, ZettelForge automatically degrades to local SQLite FTS5 BM25 lexical search rather than failing.

## Intent-Guided Graph Traversal

The `BlendedRetriever` does not run the graph retriever at a fixed weight. It consults the `IntentClassifier` first, then applies an intent-specific traversal policy that controls how much each retrieval source contributes to the final blended score.

### The Five Query Intents and Their Traversal Policies

| Intent | Graph weight | Primary source | Typical CTI query |
|:-------|:------------|:---------------|:------------------|
| `FACTUAL` | 0.2 | entity index (0.7) | "What CVE was used in the SolarWinds attack?" |
| `TEMPORAL` | 0.2 | temporal (0.5) | "What changed since the last incident?" |
| `RELATIONAL` | 0.5 | graph (0.5) | "What infrastructure does APT28 use?" |
| `CAUSAL` | 0.6 | graph (0.6) | "Why did the attacker pivot to the domain controller?" |
| `EXPLORATORY` | 0.2 | vector (0.5) | "Tell me about APT28" |

A `graph` weight of `0.0` means the graph retriever runs but its results are multiplied by zero before accumulating into the blended score — effectively silencing it. This is why intent classification accuracy directly determines whether graph traversal contributes to retrieval at all.

### Why FACTUAL Queries Carry a Non-Zero Graph Weight

FACTUAL queries are entity lookups, and a zero graph weight seems intuitive: if you want to know a specific fact, why traverse the graph? In practice, CTI factual queries frequently span a graph hop. "What CVE does APT28 exploit?" is factual in intent but requires an `(APT28) -[targets]-> (CVE)` traversal to answer correctly. Setting `graph=0.2` for FACTUAL allows graph results to contribute without dominating — the entity index (0.7) still provides the primary answer, and the graph supplements it.

### Classification Accuracy as a Retrieval Quality Gate

The classifier uses two-tier classification: keyword matching (primary) and LLM fallback (when keyword score < 2). A misclassification does not produce a wrong answer — it produces a degraded answer, because the wrong retrieval policy routes the query to the wrong combination of retrievers. A CTI relational query misclassified as FACTUAL will return entity index results rather than graph traversal results. The answer may be plausible but incomplete.

For details on keyword lists, policy weights, and the merge algorithm, see the [Retrieval Policies Reference](../reference/retrieval-policies.md).

## LLM Quick Reference

ZettelForge v2.0.0 uses a hybrid two-database architecture. TypeDB (Apache-2.0, STIX 2.1 schema) serves as the ontology layer owning structured threat intelligence: 9 entity types (threat-actor, malware, tool, attack-pattern, vulnerability, campaign, indicator, infrastructure, zettel-note), 8 relation types (uses, targets, attributed-to, indicates, mitigates, mentioned-in, supersedes, alias-of), inference functions for transitive alias resolution and campaign tool attribution, confidence scoring on every relation, and temporal validity via valid-from/valid-until attributes. LanceDB serves as the conversational layer owning unstructured context: Zettelkasten-style atomic notes with 768-dimensional vector embeddings (fastembed nomic-embed-text-v1.5-Q by default, IVF_PQ index with 256 partitions and 16 sub-vectors), raw text, metadata, and links. Embeddings and LLM inference run in-process by default via fastembed (ONNX) and llama-cpp-python (Qwen2.5-3B-Instruct Q4_K_M GGUF). Ollama is available as an optional fallback provider. The bridge between the two layers is the mentioned-in relation in TypeDB which stores (entity → note-id) mappings. During recall(), the BlendedRetriever queries both layers — VectorRetriever computes cosine similarity with entity boost, GraphRetriever runs BFS from query entities with hop-distance scoring — and merges results using intent-based policy weights (factual queries weight entity index 0.7, relational queries weight graph 0.5, exploratory queries weight vector 0.5). The fallback mechanism returns JSONL KnowledgeGraph if TypeDB is unreachable, degrading to vector-only retrieval. This architecture was chosen because CTI analysis requires both typed structured relationships (which TypeDB handles with schema enforcement and inference) and semantic unstructured text retrieval (which LanceDB handles with vector similarity). Neither database alone covers both needs.
