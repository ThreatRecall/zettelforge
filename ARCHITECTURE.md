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
  Notes, knowledge graph (with temporal edge validity and TLP provenance),
  entity index, synchronized CTI-friendly FTS5 BM25 index (`notes_fts` with
  O(1) `notes_fts_map` rowid mapping), and durable enrichment job ledger
  (RFC-018 with crash-safe startup replay and atomic worker ownership) in one
  database file.
- **[Decision memory](docs/reference/decision-memory.md)** (v2.12.0 source, opt-in).
  A separate tenant-bound SQLite file holds immutable revisions of reviewed
  facts, source reconciliations and case decisions. The store indexes typed
  endpoints, policy and decision time. Each read selects a transaction
  snapshot, applies the recorded and effective cutoffs, then enforces current
  source access. This journal is independent of the vector index. The
  [v2.13.0 MCP reader](docs/how-to/review-decisions-over-mcp.md) opens only
  existing files read-only and exposes four tools under a fixed scope.
- **[Directed candidates](docs/how-to/review-relationships.md)** live in the
  ordinary note graph. Alias resolution precedes the SQLite writer lock.
  A source change invalidates candidate edges in the same transaction.
  Suggestions are terminal inspection steps and never enter ranked graph
  retrieval, causal chains or the reviewed journal automatically.
- **LanceDB**: Vector index alongside SQLite. 768-dim embeddings
  via fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, ONNX, in-process).
- **Neo4j (opt-in path-query seam)**: Enabled via `pip install zettelforge[neo4j]`
  and `ZETTELFORGE_NEO4J_PATHFINDING=true`. SQLite remains the system of record
  for storage and recall; only undirected shortest-path queries route to Neo4j,
  populated by the standalone sync job (`python -m zettelforge.scripts.neo4j_sync`).
  See [`docs/how-to/configure-neo4j.md`](docs/how-to/configure-neo4j.md).

## Core Pipeline

1. **Ingestion** — Governance validation (GOV-011, optional Presidio PII scan,
   CTI-calibrated AGE-127 prompt-injection guard, SEC-011/MemSAD write-time
   anomaly defense) → Note construction (including RFC-008 salience scoring) →
   Non-mutating IOC refanging & entity extraction (regex fast-path + LLM NER,
   24 entity types) → Alias resolution (106 bundled MITRE/MISP mappings +
   user overrides) → Storage (SQLite WAL + FTS5 + LanceDB + KG with
   non-routable IP/CIDR hub suppression and edge TLP provenance)
2. **Enrichment** (background, tracked by SQLite ledger with crash-safe startup
   replay & durable worker ownership) — Causal triple extraction, LLM NER,
   memory evolution (A-Mem neighbor refinement), HGAM consolidation; opt-in
   RFC-016 OSINT collectors
3. **Retrieval** — Prompt-injection guard → Intent classification → 3-way
   hybrid search (vector + temporally/TLP-filtered graph + SQLite FTS5 BM25,
   with automatic local FTS5 fallback on vector timeout/error) → RFC-008
   salience boost, spacing reinforcement, and HOT/WARM/COLD/FROZEN tier
   weighting (durable CTI notes capped at COLD) → Cross-encoder reranking →
   Superseded & TLP 2.0 (`max_tlp`) filtering
4. **Synthesis** — RAG-as-Answer with prompt hardening, fail-closed cloud-LLM
   TLP egress guard (`TLPEgressViolationError`), high-water-mark TLP
   annotation, and opt-in citation grounding via `validate_synthesis()`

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
