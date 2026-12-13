---
title: "Module Inventory"
description: "Complete inventory of all ZettelForge modules with purpose, key functions, and relationships."
diataxis_type: "reference"
audience: "Senior CTI Practitioner"
tags: [reference, modules, inventory]
last_updated: "2026-12-12"
version: "2.9.0"
---

# Module Inventory

Complete reference of the module layout in ZettelForge v2.9.0 (95 non-`__init__` Python modules across 112 files in `src/zettelforge/`, plus bundled CTI alias data, the web UI, and npm MCP wrapper).

## Core API Layer

### `memory_manager.py`
**Purpose:** Primary interface for all memory operations.

**Key Classes:**
- `MemoryManager` — Main entry point
- `_EnrichmentJob` — Background work items

**Key Methods:**
- `remember()` — Store content with governance, non-mutating IOC refanging, 24-type entity extraction, FTS5 sync, and graph updates
- `recall()` — Retrieve via 3-way hybrid search (vector + graph + SQLite FTS5 BM25) with local FTS5 fallback and `max_tlp` filtering
- `recall_actor()` / `recall_entity()` — Alias-aware, TLP-filtered entity-based retrieval
- `synthesize()` — TLP-guarded RAG answer generation (`max_tlp`, high-water-mark `metadata["tlp"]`, synthesis cloud egress guard)
- `validate_synthesis()` — Opt-in schema, confidence, and citation grounding verification
- `replay_orphaned_enrichment_jobs()` — Crash-safe startup replay of abandoned background enrichment jobs
- `get_stats()` — System statistics including `enrichment_ledger` and `enrichment_queue_depth`

**Dependencies:** All other modules

### `__init__.py`
**Purpose:** Public API exports.

**Exports:** 24 items in `__all__` including:
- Core: `MemoryManager`, `MemoryNote`
- Retrieval: `VectorRetriever`, `BlendedRetriever`
- Knowledge Graph: `KnowledgeGraph`, `ENTITY_TYPES`
- Synthesis: `SynthesisGenerator`, `SynthesisValidator`

## Storage Layer

### `storage_backend.py`
**Purpose:** Abstract base class for all storage backends.

**Key Class:** `StorageBackend` (ABC)

**Methods:** 25 abstract methods including:
- Note operations: `write_note()`, `get_note_by_id()`, `iterate_notes()`
- KG operations: `add_kg_node()`, `add_kg_edge()`, `traverse_kg()`
- Entity operations: `add_entity_mapping()`, `search_entities()`

### `sqlite_backend.py`
**Purpose:** Default community SQLite implementation with WAL mode, synchronized FTS5 lexical search, and crash-safe enrichment job claiming.

**Key Features:**
- WAL mode for concurrent reads and ACID transactions
- 35-column `notes` table with automatic schema/column backfill on open
- Synchronized CTI-friendly FTS5 BM25 virtual table (`notes_fts`) with O(1) `notes_fts_map` rowid mapping, sentence-delimiter normalization, and `search_lexical()`
- Temporal (`valid_from`, `valid_until`, `revoked`) and `max_tlp` filtering in `traverse_kg()`
- Durable `owner_id` atomic claiming and oldest-first paged recovery for `enrichment_jobs`

**Tables:**
- `notes` — Primary storage
- `notes_fts` & `notes_fts_map` — Synchronized FTS5 lexical index + O(1) rowid map
- `kg_nodes` — Knowledge graph entities
- `kg_edges` — Knowledge graph relationships (with temporal validity and TLP/note provenance)
- `enrichment_jobs` — Durable crash-safe enrichment ledger

### `memory_store.py` (14K lines)
**Purpose:** JSONL + LanceDB hybrid storage.

**Key Class:** `MemoryStore`

**Features:**
- JSONL persistence for notes
- LanceDB vector indexing
- Lazy connection handling
- Access count tracking

### `vector_memory.py`
**Purpose:** Cross-session semantic memory.

**Key Functions:**
- `get_embedding()` — Generate embeddings (fastembed/Ollama)
- `get_embedding_batch()` — Batch processing

**Key Class:** `VectorMemory`
- Chunking: 512 tokens, 128 overlap
- Deduplication: SHA256 content hash

## Retrieval Layer

### `vector_retriever.py` (14K lines)
**Purpose:** Vector similarity search.

**Key Class:** `VectorRetriever`

**Features:**
- LanceDB vector search (IVF_FLAT)
- In-memory cosine similarity fallback
- Entity boost (2.5x)
- Similarity threshold: 0.15
- Embedding validation & regeneration

### `graph_retriever.py`
**Purpose:** Knowledge graph traversal.

**Key Classes:**
- `GraphRetriever` — BFS traversal
- `ScoredResult` — Result with score, hops, path

**Algorithm:**
```python
score = 1.0 / (1.0 + hop_distance)
max_depth = 2
```

### `blended_retriever.py`
**Purpose:** 3-way fusion across vector similarity, graph proximity, and SQLite FTS5 BM25 lexical hits with RFC-008 salience, spacing strength, and lifecycle tier multipliers.

**Key Class:** `BlendedRetriever`

**Fusion Methods:**
- `blend()` — Normalized 3-way score fusion (default; accepts `vector_results`, `graph_results`, optional `lexical_results`, `salience_scores`, `tier_multipliers`, `spacing_strengths`)
- `blend_rrf()` — 3-way Reciprocal Rank Fusion

**Formula:**
```python
combined = (vector_norm * w_v) + (graph_norm * w_g) + (lexical_norm * w_l)
final    = combined * (1.0 + (salience - 0.5) * salience_weight) * tier_multiplier * spacing_strength
```

## Knowledge Graph Layer

### `knowledge_graph.py` (18K lines)
**Purpose:** In-memory / JSONL-backed knowledge graph with temporal edge validity and TLP filtering.

**Key Class & Helpers:** `KnowledgeGraph`, `is_edge_temporally_valid()`

**Features:**
- Node/edge storage in JSONL (`kg_nodes.jsonl`, `kg_edges.jsonl`)
- Temporal indexing (`TEMPORAL_BEFORE`, `TEMPORAL_AFTER`, `SUPERSEDES`)
- Temporal edge validity enforcement (`valid_from`, `valid_until`, `revoked`, `include_expired`, `at_time`) across standard and causal traversals
- Optional `max_tlp` edge filtering and in-memory caching

### `ontology.py` (20K lines)
**Purpose:** STIX 2.1 ontology definitions.

**Key Constants:**
- `ENTITY_TYPES` — 15+ entity type schemas
- `RELATION_TYPES` — 8 relationship types

**Key Classes:**
- `OntologyValidator` — Schema validation
- `TypedEntityStore` — Type-aware storage

### `entity_indexer.py`
**Purpose:** Entity extraction, non-mutating IOC refanging, non-routable IP/CIDR filtering, and O(1) entity indexing.

**Key Class:** `EntityExtractor`

**Features:**
- 18 regex patterns for CTI entities and IOCs
- 6 LLM NER conversational entity types
- **24 total entity types** (`EntityExtractor.ENTITY_TYPES`)
- Non-mutating IOC refanging (`EntityExtractor.refang_text()` for `hxxp://`, `[.]`, `[@]`, `[:]`)
- Non-routable IP/CIDR hub suppression (`EntityExtractor.is_non_routable_ip()`)
- Code context filtering for hash extraction

**Entity Types:**
- CTI (8): `cve`, `intrusion_set`, `actor`, `tool`, `campaign`, `attack_pattern`, `sigma_rule`, `yara_rule`
- IOCs (10): `ipv4`, `ipv6`, `cidr`, `asn`, `domain`, `url`, `md5`, `sha1`, `sha256`, `email`
- Conversational (6): `person`, `location`, `organization`, `event`, `activity`, `temporal`

### `alias_resolver.py` & `data/cti_aliases.json`
**Purpose:** Resolve threat actor and tool aliases to canonical names.

**Key Class:** `AliasResolver`

**Features:**
- 106 bundled MITRE ATT&CK / MISP mappings (`85` actor + `21` tool) in `src/zettelforge/data/cti_aliases.json` loaded automatically in SQLite/offline mode (`apt38` kept distinct from `lazarus`)
- User overrides in `~/.amem/entity_aliases.json` and optional TypeDB `alias-of` resolution
- Case-insensitive space/hyphen normalization (e.g. `Fancy Bear` / `fancy-bear` / `STRONTIUM` -> `apt28`)

## Synthesis Layer

### `synthesis_generator.py`
**Purpose:** TLP-guarded RAG answer generation.

**Key Class:** `SynthesisGenerator`

**Formats:**
- `direct_answer` — Quick facts
- `synthesized_brief` — Executive summary
- `timeline_analysis` — Chronological events
- `relationship_map` — Entity connections

**Safety & Context:**
- Max 10 notes, 500 chars per note, 3000 tokens total
- Computes high-water-mark `metadata["tlp"]` across source notes
- Enforces fail-closed cloud-LLM egress guard (`assert_tlp_cloud_egress_allowed()` / `TLPEgressViolationError`) before dispatching to cloud providers

### `synthesis_validator.py`
**Purpose:** Opt-in validation of synthesis outputs (`MemoryManager.validate_synthesis()`).

**Key Methods & Checks:**
- `validate_response()` — Schema, confidence threshold, source bounds, and citation grounding
- `verify_citations()` — Checks both structured source lists and inline `[note_...]` text citations against retrieved source note IDs
- `check_quality()` — Composite quality score and grade

## LLM Integration Layer

### `llm_client.py` (10K lines)
**Purpose:** Unified LLM interface.

**Key Functions:**
- `generate()` — Text generation
- `generate_structured()` — JSON output

**Providers:** local, ollama, mock

### `llm_providers/` (directory)
**Files:**
- `base.py` — Provider ABC
- `local_provider.py` — llama-cpp-python
- `ollama_provider.py` — Ollama HTTP
- `mock_provider.py` — Test responses
- `registry.py` — Provider registration

### `intent_classifier.py`
**Purpose:** Classify query intent.

**Key Class:** `IntentClassifier`

**Intents:**
- `FACTUAL` — Entity lookup
- `TEMPORAL` — Time-based
- `RELATIONAL` — Graph traversal
- `CAUSAL` — Cause-effect
- `EXPLORATORY` — General research

**Method:** Keyword matching + LLM fallback

## Processing Layer

### `note_constructor.py`
**Purpose:** Build MemoryNote objects.

**Key Class:** `NoteConstructor`

**Features:**
- ID generation
- Timestamp management
- Content hashing
- Entity extraction delegation

### `note_schema.py`
**Purpose:** Pydantic schemas for notes.

**Key Classes:**
- `MemoryNote` — Complete note schema
- `Content` — Raw content + source
- `Semantic` — LLM enrichment
- `Embedding` — Vector metadata
- `Metadata` — Lifecycle + access
- `Links` — Relationships
- `VulnerabilityMeta` — CVE scoring

### `fact_extractor.py`
**Purpose:** Extract facts for two-phase pipeline.

**Key Classes:**
- `FactExtractor`
- `ExtractedFact`

### `memory_updater.py`
**Purpose:** Update existing notes.

**Key Classes:**
- `MemoryUpdater`
- `UpdateOperation` (ADD, UPDATE, DELETE, NOOP)

### `memory_evolver.py` (9K lines)
**Purpose:** Evolve memory over time.

**Key Class:** `MemoryEvolver`

**Features:**
- Compare new intel to existing
- Decide ADD/UPDATE/DELETE/NOOP
- Handle contradictions
- Supersession tracking

## Detection Rules Layer

### `sigma/` (directory)
**Files:**
- `__init__.py` — Package exports
- `parser.py` — Rule parsing
- `ingest.py` — Rule ingestion
- `entities.py` — Entity extraction
- `tags.py` — Tag handling
- `cli.py` — Command-line interface
- `schemas/` — Sigma JSON schemas

### `yara/` (directory)
**Files:**
- `__init__.py` — Package exports
- `parser.py` — plyara integration
- `ingest.py` — Rule ingestion
- `entities.py` — Entity extraction
- `tags.py` — Tag handling
- `cli.py` — Command-line interface
- `cccs_metadata.py` — CCCS metadata handling

### `detection/` (directory)
**Files:**
- `base.py` — DetectionRule superclass
- `explainer.py` — LLM rule explanation
- `consumers.py` — Rule consumers

## Utility Modules

### `config.py` (15K lines)
**Purpose:** Configuration management.

**Key Classes:**
- `StorageConfig`, `TypeDBConfig`
- `EmbeddingConfig`, `LLMConfig`

**Resolution Order:**
1. Environment variables
2. config.yaml (working dir)
3. config.yaml (project root)
4. config.default.yaml
5. Hardcoded defaults

### `log.py`
**Purpose:** Structured logging.

**Key Function:** `get_logger()`

**Most imported module** (19 imports)

### `ocsf.py` (10K lines)
**Purpose:** OCSF-compliant audit logging.

**Key Functions:**
- `log_api_activity()`
- `log_authorization()`
- `log_file_activity()`

### `cache.py`
**Purpose:** In-memory caching.

**Features:**
- TTL support
- Max entry limits
- TypeDB result caching

### `retry.py`
**Purpose:** Retry logic with backoff.

### `json_parse.py`
**Purpose:** Safe JSON extraction.

**Key Function:** `extract_json()`

### `observability.py`
**Purpose:** Metrics and monitoring.

## MCP Server Layer

### `mcp/` (directory)
**Files:**
- `server.py` — MCP stdio JSON-RPC 2.0 server implementation
- `__main__.py` — `python -m zettelforge.mcp` entrypoint
- `__init__.py` — Exports `TOOLS`, `run_stdio`

**npm Wrapper (`packages/npm/`):**
- `bin/cli.mjs` — Launches `uvx --from zettelforge zettelforge-mcp` with `python -m zettelforge.mcp` fallback (`npx --yes zettelforge`)

**Tools (7):**
- `zettelforge_remember`
- `zettelforge_recall`
- `zettelforge_synthesize`
- `zettelforge_entity`
- `zettelforge_graph`
- `zettelforge_stats`
- `zettelforge_sync` (enterprise extension)

## Integration Layer

### `integrations/` (directory)
**Files:**
- `langchain_retriever.py` — LangChain retriever (`pip install zettelforge[langchain]`)
- `crewai.py` — CrewAI `BaseTool` subclasses (`ZettelForgeRecallTool`, `ZettelForgeRememberTool`, `ZettelForgeSynthesizeTool`; `pip install zettelforge[crewai]`)
- `__init__.py`

## Web Frontend Layer

### `web/app.py`

**Purpose:** FastAPI server serving the SPA and all REST API endpoints.

**Endpoints (existing):** recall, remember, synthesize, stats, edition, sync
**Endpoints (RFC-015):** health, config (GET+PUT), graph/nodes, graph/edges, entities, history, ingest, telemetry, storage, logs, logs/stream (SSE), telemetry/stream (SSE)

**Authentication:** API key via `X-API-Key` header or `Authorization: Bearer`, with loopback allowlist for local-only deployments.

### `web/ui/`

The [web interface](../how-to/use-web-interface.md) runs directly from the source checkout. FastAPI serves its HTML, JavaScript and CSS without a build step.

**Library layer**

- `js/lib/state.js` — Reactive pub/sub state store
- `js/lib/api.js` — API requests, shared key prompt and error handling
- `js/lib/ui.js` — Local icons and branding

**Components (7)**

- `header.js` — Mobile menu and keyboard controls
- `sidebar.js` — Navigation, active view and connection status
- `result-card.js` — Note text, provenance and revision status
- `record-table.js` — Expandable rows shared by History, Entities and Logs
- `tabs.js`, `toast.js`, `spinner.js` — Reusable UI primitives

**Views (8)**

- `dashboard.js` — Search, note entry, memory counts, entity types and activity
- `search.js` — Recall, Synthesize and Remember with source review
- `knowledge-graph.js` — Interactive 3D graph with keyboard node inspection
- `logs.js` — Filterable log table with auto-refresh and expandable detail
- `ingest.js` — Single and bulk entry, local file previews and failed-line retries
- `entities.js` — Paginated entity browser with filters and sort
- `history.js` — Searchable query history with Recall and JSON export
- `configuration.js` — Filterable settings, pending changes and YAML editor

## Memory Lifecycle, Defenses, Graph Seam & OSINT (v2.5 – v2.9)

### `memory_salience.py`, `memory_spacing.py`, `tiered_decay.py` (RFC-008)
**Purpose:** Von Restorff salience scoring (`compute_salience_score`), spacing-effect reinforcement (`reinforce`, `memory_strength`), and `hot`/`warm`/`cold`/`frozen` lifecycle tier computation (`compute_tier`, `tier_distribution`).

### `neo4j_knowledge_graph.py` & `scripts/neo4j_sync.py`
**Purpose:** Opt-in Neo4j path-query seam (`pip install zettelforge[neo4j]`) for `find_shortest_path()` and standalone one-way SQLite → Neo4j mirror job (`--dry-run`, incremental upsert, `--rebuild`).

### `enrichment_ledger.py` (RFC-018 Phase 0 + Spec 002 Phase 3)
**Purpose:** Durable SQLite enrichment job-metadata ledger tracking queued, in-flight, completed, and failed background jobs with durable `owner_id` atomic claiming and crash-safe startup replay (`replay_orphaned_enrichment_jobs()`).

### `prompt_injection_guard.py` (AGE-127)
**Purpose:** Deterministic fail-closed prompt-injection and retrieval-poisoning guard wired into remember, recall, synthesis, extraction, and LLM prompt builders (allowing legitimate CTI security-bypass prose and bulleted TTP playbooks).

### `memory_defense.py` (SEC-011 / MemSAD)
**Purpose:** `MemoryAnomalyGate` write-time anomaly detection combining embedding similarity against domain calibration notes and character n-gram Jensen-Shannon divergence (`audit` / `block` / `quarantine`).

### `pii_validator.py` (RFC-013)
**Purpose:** Optional Microsoft Presidio PII scanning/redaction/blocking (`pip install zettelforge[pii]`) with a CTI indicator allowlist (`IP_ADDRESS`, `URL`, `DOMAIN_NAME`).

### `lance_maintenance.py` & `scripts/compact_lance.py`
**Purpose:** Background LanceDB version-pruning daemon and CLI compaction helper.

### `telemetry.py` & `scripts/telemetry_*.py` (RFC-007)
**Purpose:** Operational telemetry event collector, aggregator, and dashboard utilities.

### `llm_providers/litellm_provider.py` (RFC-012)
**Purpose:** Unified LiteLLM routing to 100+ cloud LLM providers (`pip install zettelforge[litellm]`).

### `osint/` (RFC-016)
**Purpose:** Opt-in passive/live OSINT enrichment layer (`pip install zettelforge[osint]`):
- `executor.py`, `entity_resolver.py`, `ontology.py`, `investigation.py`, `transform_registry.py`
- `collectors/infrastructure/` (`dns`, `whois`, `cert`, `bgp`, `port_scanner`)
- `collectors/breach/` (`hibp`, `breach_directory`)
- `collectors/financial/` (`wallet_collector`)
- `collectors/people/` (`holehe`, `hunter`, `namechk`, `maigret` — temporarily disabled in v2.9.0)
- `collectors/social/` & `collectors/tech/`

## Other Modules

### `consolidation.py`
**Purpose:** Memory consolidation (`ConsolidationMiddleware`).

### `governance_validator.py`
**Purpose:** Data governance validation (`GovernanceValidator`) enforcing content limits, FIRST TLP 2.0 helpers (`normalize_tlp`, `tlp_allowed`, `max_tlp_marking`, `assert_tlp_cloud_egress_allowed`, `TLPEgressViolationError`), PII checks, prompt-injection guard, and retention policies.

### `edition.py`
**Purpose:** Edition detection (`is_community()`, `is_enterprise()`, `edition_name()`).

### `demo.py`
**Purpose:** Interactive demonstration.

### `extensions.py`
**Purpose:** Optional extension package discovery (`zettelforge-enterprise`).

### `backend_factory.py`
**Purpose:** Storage backend factory (`get_storage_backend()`).

## Module Dependency Graph

```
memory_manager
├── storage_backend
│   └── sqlite_backend (+ notes_fts FTS5 + enrichment_ledger)
├── governance_validator
│   ├── prompt_injection_guard
│   ├── pii_validator
│   └── memory_defense
├── memory_salience / memory_spacing / tiered_decay
├── vector_retriever
│   ├── vector_memory
│   └── entity_indexer
├── graph_retriever
│   └── knowledge_graph (+ optional neo4j_knowledge_graph path seam)
├── blended_retriever
│   ├── vector_retriever
│   ├── graph_retriever
│   └── sqlite_backend.search_lexical() (FTS5 BM25)
├── synthesis_generator
│   ├── vector_retriever
│   └── llm_client (+ llm_providers: ollama, local, litellm, mock)
├── entity_indexer
│   └── note_schema
├── note_constructor
│   └── entity_indexer
└── intent_classifier
```

## Statistics

| Category | Count |
|----------|-------|
| Python files in `src/zettelforge/` | 112 (95 non-`__init__` modules) |
| Test files (`tests/**/test_*.py`) | 80 |
| Subpackages | 8 (`detection`, `integrations`, `llm_providers`, `mcp`, `osint`, `scripts`, `sigma`, `yara`) |
| LLM provider modules | 6 (`base`, `local`, `ollama`, `litellm`, `mock`, `registry`) |
| Web UI views | 8 |
| Web UI components | 7 |
