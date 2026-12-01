# Architecture

Visual diagram: [`docs/architecture-diagram.mmd`](docs/architecture-diagram.mmd)
Deep explanation: [`docs/explanation/architecture.md`](docs/explanation/architecture.md)

## Foundational Model: Two Hemispheres

ZettelForge is modeled on the brain. A symbolic left hemisphere (the typed,
STIX-aligned knowledge graph with schema enforcement and rule-based inference) is
the precise, explainable authority of record. An associative right hemisphere
(blended vector and graph retrieval with GraphRAG and agentic synthesis) explores
and proposes. Underneath both, knowledge is atomic facts connected by directed,
time-stamped, pairwise associations, with time and provenance as first-class
primitives (Cognitive Data Model, Pieris 2025). The components below implement
this model. See [design philosophy](docs/explanation/design-philosophy-dual-hemisphere.md)
for the rationale and research basis, and [GOVERNANCE.md](GOVERNANCE.md) for the
binding design commitment.

## Storage

ZettelForge uses a `StorageBackend` ABC with pluggable implementations. Set
`ZETTELFORGE_BACKEND` to select.

- **SQLite** (default since v2.2.0): WAL mode, ACID, zero-config.
  Notes, knowledge graph, entity index, and durable enrichment job ledger
  (RFC-018 Phase 0) in one database file.
- **LanceDB**: Vector index alongside SQLite. 768-dim embeddings
  via fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, ONNX, in-process).
- **Neo4j (opt-in path-query seam)**: Enabled via `pip install zettelforge[neo4j]`
  and `ZETTELFORGE_NEO4J_PATHFINDING=true`. SQLite remains the system of record
  for storage and recall; only undirected shortest-path queries route to Neo4j,
  populated by the standalone sync job (`python -m zettelforge.scripts.neo4j_sync`).
  See [`docs/how-to/configure-neo4j.md`](docs/how-to/configure-neo4j.md).

## Core Pipeline

1. **Ingestion** — Governance validation (GOV-011, optional Presidio PII scan,
   AGE-127 prompt-injection guard, SEC-011/MemSAD write-time anomaly defense) →
   Note construction (including RFC-008 salience scoring) → Entity extraction
   (regex fast-path + LLM NER, 20 entity types) → Alias resolution → Storage
2. **Enrichment** (background, tracked by SQLite ledger) — Causal triple
   extraction, LLM NER, memory evolution (A-Mem neighbor refinement), HGAM
   consolidation; opt-in RFC-016 OSINT collectors
3. **Retrieval** — Prompt-injection guard → Intent classification → Blended
   vector + graph search → RFC-008 salience boost, spacing reinforcement, and
   HOT/WARM/COLD/FROZEN tier weighting → Cross-encoder reranking
4. **Synthesis** — RAG-as-Answer with prompt hardening and quality validation

## Extension Points

Extensions are optional packages discovered at startup via
`src/zettelforge/extensions.py`. If installed, they provide
alternative backends and integrations.

- Knowledge graph: TypeDB STIX 2.1 ontology with inference rules
- Authentication: Multi-tenant OAuth/JWT
- Integrations: OpenCTI bi-directional sync, Sigma rule generation

## Why These Boundaries

TypeDB requires a running server. OpenCTI is a complex platform.
These dependencies should not be required to try ZettelForge.

The default backends are not toy implementations — they are
production-capable for single-user and small-team deployments.
