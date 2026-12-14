---
title: Agentic Memory for Cyber Threat Intelligence
description: ZettelForge documentation — tutorials, API reference, and architecture guides for the open-source CTI memory system with STIX knowledge graphs, alias resolution, and agent-native retrieval.
diataxis_type: "navigation"
audience: "all"
tags: [overview, navigation]
last_updated: "2026-12-14"
version: "2.13.1"
---

# ZettelForge Documentation

**Keep the source of an observation alongside the observation.**

Use ZettelForge to store reports and investigation notes, search them by text or entity, and follow a result back to its source. Python applications and MCP clients can share a local store.

The Community backend uses SQLite, FTS5 and LanceDB. You can search locally after downloading the models. Set a handling ceiling when reading marked content and check provider settings before enabling cloud synthesis.

!!! info "ZettelForge 2.13.1"
    The [web dashboard](how-to/use-web-interface.md) requires `ZETTELFORGE_WEB_API_KEY`.
    Record an analyst decision, [replay it over a read-only MCP connection](how-to/review-decisions-over-mcp.md)
    or [inspect a suggested relationship](how-to/review-relationships.md).
    Check the [benchmark limitations](reference/qualification.md) before relying on automated suggestions.

**New here?** Start with the [5-minute Quickstart](tutorials/01-quickstart.md).
Use `python -m pip install zettelforge==2.13.1` for the [Python package](https://pypi.org/project/zettelforge/2.13.1/)
or `npx --yes zettelforge@2.13.1` for the [npm MCP launcher](https://www.npmjs.com/package/zettelforge/v/2.13.1).

**Upgrading from v2.10.0?** Stop writers and back up the entire store.
Use Python **3.11+** and follow the [upgrade guide](how-to/upgrade.md).

**Prefer a browser?** Follow the [illustrated web walkthrough](how-to/use-web-interface.md)
to start the local dashboard, save a report, check its source and explore its
connections. The web app runs from a source checkout. Install the dependencies
with `python -m pip install -e ".[web]"`, set `ZETTELFORGE_WEB_API_KEY` and start it with `python web/app.py`.

**Evaluating relationship quality?** [Spec 008](https://github.com/ThreatRecall/zettelforge/blob/master/specs/008-entity-resolution-precision/spec.md)
proposes better entity recognition, endpoint resolution and a blinded study.
Use the [review guide and worksheet](how-to/judge-relationship-precision.md)
to plan an independent assessment.

## Architecture Overview

For the research foundation and design rationale behind ZettelForge's dual-hemisphere (symbolic ontology plus GraphRAG) memory model, including the Cognitive Data Model basis and the evidence-and-provenance approach, see [Design philosophy: dual-hemisphere CTI memory](explanation/design-philosophy-dual-hemisphere.md).

ZettelForge uses a hybrid storage architecture with in-process AI. SQLite (WAL + FTS5) + LanceDB is the zero-config default (with an opt-in Neo4j path-query seam via `zettelforge[neo4j]`, and an enterprise TypeDB STIX 2.1 ontology extension). LanceDB stores unstructured notes as 768-dimensional vectors with exact cosine search by default and optional IVF_FLAT indexing, while SQLite maintains a synchronized CTI-friendly FTS5 BM25 table (`notes_fts`) for exact artifacts (mutexes, registry paths, CLI flags, filenames, hashes). Embeddings are generated in-process by fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, ONNX runtime, ~7ms/embed). LLM inference runs through one of four backends selected by `llm.provider`: in-process GGUF via `llama-cpp-python`, in-process ONNX via `onnxruntime-genai`, Ollama HTTP, or LiteLLM routing to 100+ cloud providers. No external AI services are required by default. The `BlendedRetriever` fuses results from vector search, temporally/TLP-validated graph traversal, and SQLite FTS5 BM25 lexical search weighted by classified query intent, then applies RFC-008 salience boosts, spacing reinforcement, HOT/WARM/COLD/FROZEN tier multipliers (with durable CTI notes capped at `COLD`), cross-encoder reranking, and `max_tlp` / `exclude_superseded` filtering.

Ingestion follows a two-phase pipeline protected by governance controls (GOV-011, optional Presidio PII detection, CTI-calibrated AGE-127 prompt-injection guardrails, and SEC-011/MemSAD write-time anomaly scoring). The **FactExtractor** distills raw text into scored candidate facts using an LLM. The **MemoryUpdater** compares each fact against existing notes and decides whether to ADD, UPDATE, DELETE, or NOOP -- preventing duplicates and keeping the knowledge base current.

Retrieval is intent-driven. The **IntentClassifier** categorizes each query as factual, temporal, relational, causal, or exploratory, then assigns vector/graph/lexical weight ratios to a traversal policy. The **BlendedRetriever** merges normalized vector similarity, graph BFS scores, and SQLite FTS5 BM25 lexical scores using those weights (with automatic local FTS5 fallback if vector retrieval stalls or errors), applies salience, spacing strength, and lifecycle-tier boosts (excluding frozen notes), and returns a single ranked list of notes.

```mermaid
graph TB
    subgraph Ingestion
        A[Raw Text / Report] --> B[FactExtractor]
        B -->|Scored Facts| C[MemoryUpdater]
        C -->|ADD / UPDATE / DELETE| D[MemoryStore]
    end

    subgraph Storage
        D --> E[(LanceDB<br/>Vector Index<br/>768-dim cosine)]
        D --> F[(SQLite WAL + FTS5 /<br/>Optional Neo4j or TypeDB)]
        F --- G[Offline aliases<br/>APT28, Lazarus, ...]
        F --- H[Knowledge Graph +<br/>Crash-Safe Ledger]
    end

    subgraph Retrieval
        I[Query] --> J[IntentClassifier]
        J -->|Policy Weights| K[BlendedRetriever<br/>Vector + Graph + FTS5<br/>+ Salience & Tiers]
        E --> K
        F --> K
        K --> L[Ranked & TLP-Filtered Notes]
    end

    subgraph Synthesis
        L --> M[SynthesisGenerator<br/>+ TLP Egress Guard]
        M --> N[direct_answer /<br/>synthesized_brief /<br/>timeline_analysis /<br/>relationship_map]
    end

    subgraph Governance
        O[GOV-003 / GOV-007]
        P[GOV-011 / Presidio PII]
        Q[AGE-127 Prompt Guard + TLP 2.0]
        R[SEC-011 MemSAD + GOV-012 OCSF]
    end
```

## LLM Provider Options

ZettelForge offers four LLM provider options, configured via `llm.provider` in `config.yaml`:

| Provider | Installation | Use Case | Configuration |
|:---------|:-------------|:---------|:--------------|
| `local` | `pip install zettelforge[local]` | Fully offline GGUF inference | `provider: local` + `local_backend: llama-cpp-python` |
| `local` (ONNX) | `pip install zettelforge[local-onnx]` | Offline ONNX, AMD ROCm, DirectML | `provider: local` + `local_backend: onnxruntime-genai` |
| `ollama` | core (no extra) | Local Ollama server (default) | `provider: ollama` + `url: http://localhost:11434` |
| `litellm` | `pip install zettelforge[litellm]` | 100+ cloud providers, single interface | `provider: litellm` + `model: gpt-4o` |

See the [Configuration Reference](reference/configuration.md) for full details on all provider options, API key management, and example configurations.

## Documentation Map

This documentation follows the [Diataxis framework](https://diataxis.fr/), organized into four quadrants.

### Tutorials (Learning-Oriented)

Step-by-step guides that walk you through a working example from start to finish.

| Tutorial | Time | Description |
|----------|------|-------------|
| [Quickstart: Your First Memory](tutorials/01-quickstart.md) | 5 min | Store, recall, and synthesize your first threat intelligence. |
| [Ingest Your First CTI Report](tutorials/02-first-cti-report.md) | 10 min | Ingest a threat report end-to-end with two-phase extraction. |

### How-To Guides (Task-Oriented)

Practical recipes for specific tasks you need to accomplish.

| Guide | Description |
|-------|-------------|
| [Store a Threat Actor](how-to/store-threat-actor.md) | Use `remember()` with automatic entity extraction and knowledge graph population. |
| [Query APT Tools](how-to/query-apt-tools.md) | Use `recall()` + `synthesize()` to analyze APT tooling. |
| [Ingest a News Report](how-to/ingest-news-report.md) | Chunk and store a long-form CTI report with `remember_report()`. |
| [Resolve Aliases](how-to/resolve-aliases.md) | Map Fancy Bear to APT28 using the bundled vocabulary and custom overrides. |
| [Run Temporal Queries](how-to/run-temporal-query.md) | Query `valid_from`/`valid_until`/`revoked` edge validity and entity timelines. |
| [Set Up MCP Server](how-to/set-up-mcp-server.md) | Connect Claude Code, Claude Desktop, or other MCP clients via `npx zettelforge` or `python -m zettelforge.mcp`. |
| [Configure Neo4j](how-to/configure-neo4j.md) | Enable the opt-in Neo4j path-query backend and standalone sync job (`zettelforge[neo4j]`). |
| [Passive OSINT Enrichment](how-to/passive-osint-enrichment.md) | Run RFC-016 OSINT collectors into the knowledge graph (`zettelforge[osint]`). |
| [Configure Sigma Ingestion](how-to/configure-sigma-ingestion.md) & [YARA Ingestion](how-to/configure-yara-ingestion.md) | Ingest and validate Sigma and CCCS YARA detection rules as memory notes. |
| [Use Detection Rules](how-to/use-detection-rules.md) | Query and explain ingested Sigma/YARA rules. |
| [Use Web Interface](how-to/use-web-interface.md) | Follow a sample report from entry to source review and graph inspection, with desktop and mobile screenshots. |
| [Configure PII Detection](how-to/configure-pii.md) | Enable Microsoft Presidio PII logging, redaction, or blocking (`zettelforge[pii]`). |
| [Configure LanceDB](how-to/configure-lancedb.md) & [Maintain LanceDB](how-to/maintain-lancedb.md) | Recover vectors, evaluate optional IVF_FLAT, and compact versions. |
| [Integrate with Your LLM Agent](how-to/integrate-llm-agent.md), [LangChain](how-to/integrate-with-langchain.md), & [CrewAI](how-to/integrate-with-crewai.md) | Wire ZettelForge into agent loops, LangChain retrievers, and CrewAI tools. |
| [Configure TypeDB](how-to/configure-typedb.md) & [OpenCTI](how-to/configure-opencti.md) | Optional STIX 2.1 TypeDB backend and bi-directional OpenCTI sync (enterprise extension). |
| [Upgrade](how-to/upgrade.md) & [Troubleshoot](how-to/troubleshoot.md) | Release upgrade paths (including v2.9.0 Python 3.11+ notes) and operational diagnostics. |

### Reference (Information-Oriented)

Exact specifications for every public class, method, and configuration option.

| Reference | Description |
|-----------|-------------|
| [Replay an analyst decision](how-to/replay-a-decision.md) | Compare the evidence an analyst saw with a later correction. |
| [Review decisions over MCP](how-to/review-decisions-over-mcp.md) | Give a reviewer four read-only tools with a fixed scope. |
| [Review extracted relationships](how-to/review-relationships.md) | Verify direction, source offsets and the distinction between a capability and a procedure. |
| [Decision memory API](reference/decision-memory.md) | Record and traverse reviewed facts, reconcile sources and inspect decision history. |
| [Evidence and benchmark results](reference/qualification.md) | Compare v2.13.0 with v2.12.0 and review earlier results back to v2.10.0. |
| [Memory Manager API](reference/memory-manager-api.md) | `MemoryManager` public methods (including `max_tlp`, `replay_orphaned_enrichment_jobs`, `reinforce_note`, `refresh_memory_tiers`, `flush`, `validate_synthesis`) and `MemoryNote` / `DetectionMeta` schemas. |
| [Configuration](reference/configuration.md) | All `config.yaml` sections (including `neo4j`, `salience`, `spacing`, `decay`, `retrieval_weights`, `governance.cloud_max_tlp`, `governance.memory_defense`), defaults, and environment variable overrides. |
| [Retrieval Policies](reference/retrieval-policies.md) | Intent-to-policy weight mapping, 3-way normalized fusion (vector + graph + FTS5 BM25), RFC-008 salience/spacing/tier boosts, and cross-encoder reranking. |
| [MCP Protocol](reference/mcp-protocol.md) | JSON-RPC 2.0 tool schemas (including `max_tlp`, `exclude_superseded`, provenance fields), lifecycle, and error codes for the stdio MCP server. |
| [Detection Rules Schema](reference/detection-rules-schema.md) | `DetectionRule`, `SigmaRule`, `YaraRule`, `DetectionMeta`, `RuleExplanation`, and `sigma_rule` extraction. |
| [STIX 2.1 Schema](reference/stix-schema.md) & [KG Edge Schema](reference/kg-edge-schema.md) | Entity types, relation types, temporal edge validity, TLP provenance, and edge schemas. |
| [Governance Controls](reference/governance-controls.md) | GOV-003/007/011/012, AGE-127 prompt-injection guard, TLP 2.0 enforcement & synthesis egress guard, and opt-in citation grounding. |
| [Web API Reference](reference/web-api.md) & [Module Inventory](reference/module-inventory.md) | REST/SSE endpoints and complete module map. |
| [Security Update 2.9.0](security-update-2.9.0.md) | Python 3.11+ requirement, dependency minimums, and temporary Maigret collector restriction. |

### Explanation (Understanding-Oriented)

Background context and design rationale for the system's architecture.

| Topic | Description |
|-------|-------------|
| [Dual-Hemisphere Design Philosophy](explanation/design-philosophy-dual-hemisphere.md) | Brain-inspired symbolic + associative CTI memory doctrine and research basis. |
| [Architecture](explanation/architecture.md) | Architectural rationale for SQLite + LanceDB defaults and optional graph backends. |
| [Zettelkasten Philosophy](explanation/zettelkasten-philosophy.md) | How Luhmann's note-taking method shapes ZettelForge's memory. |
| [Two-Phase Pipeline](explanation/two-phase-pipeline.md) | FactExtractor + MemoryUpdater design and deduplication logic. |
| [STIX in ZettelForge](explanation/stix-in-zettelforge.md) | How STIX 2.1 maps to ZettelForge entities and relations. |
| [Epistemic Tiers](explanation/epistemic-tiers.md) | Source-authority tiers (A/B/C), confidence decay, and relationship to RFC-008 lifecycle tiers. |
| [LLM Budgets & Timeouts](explanation/llm-budgets-and-timeouts.md) | Sizing `max_tokens` and timeouts for reasoning models. |

## Key Capabilities

- **3-way hybrid retrieval with salience, spacing & tiered decay (RFC-008 + Spec 002)** -- `BlendedRetriever` fuses vector similarity (LanceDB), temporally/TLP-filtered graph traversal, and CTI-friendly SQLite FTS5 BM25 lexical search (with automatic local FTS5 fallback on vector timeout/error) weighted by query intent, then applies Von Restorff salience boosts, spacing reinforcement (`reinforce_note()`), HOT/WARM/COLD/FROZEN lifecycle tier multipliers (`refresh_memory_tiers()`, durable CTI notes capped at `COLD`), and cross-encoder reranking.
- **TLP 2.0 governance & fail-closed synthesis egress guard** -- Enforces `max_tlp` across `recall()`, `recall_entity()`, `recall_actor()`, `get_context()`, `synthesize()`, `traverse_graph()`, `get_entity_relationships()`, `provenance_chain()`, and MCP tools; annotates synthesis responses with high-water-mark TLP markings; raises `TLPEgressViolationError` before sending `TLP:AMBER+STRICT` / `TLP:RED` notes to cloud LLM providers during `synthesize()`.
- **Two-phase ingestion & crash-safe enrichment ledger** -- `FactExtractor` scores candidate facts; `MemoryUpdater` deduplicates against existing notes before storage; RFC-018 SQLite ledger tracks background enrichment jobs with atomic durable worker ownership and automatic startup orphan replay (`replay_orphaned_enrichment_jobs()`).
- **STIX 2.1 knowledge graph, temporal validity & opt-in Neo4j path-finding** -- Zero-config SQLite graph by default with temporal edge validity (`valid_from`/`valid_until`/`revoked`), edge-level TLP provenance, and non-routable IP/CIDR hub suppression; opt-in Neo4j path-query seam (`zettelforge[neo4j]` + `python -m zettelforge.scripts.neo4j_sync`) for ~20x faster undirected shortest-path queries; optional TypeDB 3.x STIX ontology (enterprise extension).
- **24 entity types, IOC refanging & 106 bundled CTI aliases** -- Non-mutating IOC refanging (`hxxp://`, `[.]`, `[@]`, `[:]`) plus 18 regex CTI/IOC types (`cve`, `intrusion_set`, `actor`, `tool`, `campaign`, `attack_pattern`, `sigma_rule`, `yara_rule`, `ipv4`, `ipv6`, `cidr`, `asn`, `domain`, `url`, `md5`, `sha1`, `sha256`, `email`) and 6 LLM NER conversational types; resolves aliases automatically against 106 bundled MITRE ATT&CK / MISP mappings (`src/zettelforge/data/cti_aliases.json`) beneath `~/.amem/entity_aliases.json` overrides.
- **First-class Sigma & YARA detection rules** -- Typed `DetectionMeta` metadata, SigmaHQ schema validation, CCCS YARA metadata tiers, and LLM rule explainer.
- **Security, governance & citation defenses** -- GOV-003/007/011/012 enforcement, OCSF audit logs, CTI-calibrated AGE-127 prompt-injection guardrails, SEC-011/MemSAD write-time anomaly defense (`audit`/`block`/`quarantine`), optional Presidio PII detection, and opt-in synthesis citation grounding (`validate_synthesis()` / `SynthesisValidator.verify_citations()`).
- **OSINT enrichment layer (RFC-016)** -- Passive and live opt-in collectors (`zettelforge[osint]`) persisting canonicalized nodes and edges into the knowledge graph.
- **MCP server (Python + npm)** -- Launch via `npx --yes zettelforge` or `python -m zettelforge.mcp` for Claude Code, Claude Desktop, Cline, and OpenClaw.
- **Multi-backend LLM & agent integrations** -- Four LLM providers (`ollama`, `local` GGUF/ONNX, `litellm`, `mock`), LangChain retriever (`zettelforge[langchain]`), CrewAI tools (`zettelforge[crewai]`), and the [web interface](how-to/use-web-interface.md) in the source repository.

## LLM Quick Reference

ZettelForge (v2.13.1, MIT license) is an agentic memory system for cyber threat intelligence. It requires **Python 3.11+**. By default, storage uses SQLite (WAL mode + CTI-friendly FTS5 BM25 index) together with LanceDB for vector-indexed notes; an opt-in Neo4j path-query seam (`zettelforge[neo4j]`, `ZETTELFORGE_NEO4J_PATHFINDING=true`) accelerates undirected shortest-path queries via a derived read-replica synced by `python -m zettelforge.scripts.neo4j_sync`; TypeDB 3.x via Docker on port 1729 is an optional enterprise graph backend. Embeddings run in-process via fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, 768-dim, ONNX). The default LLM provider is Ollama (`provider: ollama`, `model: qwen3.5:9b`).

Three additional LLM providers are available as optional extras:

- **`provider: local`** with `pip install zettelforge[local]` for in-process GGUF inference via `llama-cpp-python` (fully offline, `Qwen2.5-3B-Instruct` Q4_K_M default).
- **`provider: local` with `local_backend: onnxruntime-genai`** and `pip install zettelforge[local-onnx]` for in-process ONNX inference (AMD ROCm, Intel OpenVINO, Apple CoreML support).
- **`provider: litellm`** with `pip install zettelforge[litellm]` for unified routing to 100+ providers (OpenAI, Anthropic, Google, Groq, Together AI, AWS Bedrock, OpenRouter, and more) via model name prefix matching (synthesis enforces a fail-closed TLP cloud egress guard via `governance.cloud_max_tlp` / `ZETTELFORGE_CLOUD_MAX_TLP`).

The primary interface is `MemoryManager`. `remember(content, ..., metadata=...)` stores a note with governance/prompt-injection/MemSAD checks, non-mutating IOC refanging and entity extraction (24 types including `sigma_rule`, `yara_rule`, `ipv6`, `cidr`, `asn`), alias resolution with local overrides, salience scoring, SQLite FTS5 indexing, knowledge graph update (suppressing non-routable IP/CIDR hubs and tagging edge TLP/provenance), explicit replacement tracking, and async background enrichment (causal triples, LLM NER, A-Mem evolution) tracked in the crash-safe SQLite ledger. `remember_chunked()` splits long inputs into linked notes; `remember_with_extraction()` and `remember_report()` run the two-phase FactExtractor + MemoryUpdater pipeline; `replay_orphaned_enrichment_jobs()` recovers abandoned jobs on startup (when `enrichment.enabled` is true); `flush()` drains queued, replayed, and in-flight enrichment. `recall(query, ..., max_tlp=...)` classifies intent (`FACTUAL`/`TEMPORAL`/`RELATIONAL`/`CAUSAL`/`EXPLORATORY`), runs `BlendedRetriever` with 3-way vector + graph + SQLite FTS5 BM25 fusion (with automatic local FTS5 fallback on vector timeout/error), applies RFC-008 salience, spacing strength, and HOT/WARM/COLD/FROZEN tier multipliers (excluding frozen notes; durable CTI notes capped at `COLD`), cross-encoder reranks, and filters superseded/expired/above-TLP notes. `reinforce_note(note_id)` increments spacing-effect reinforcement; `refresh_memory_tiers()` recomputes lifecycle tiers. `recall_actor()`, `recall_cve()`, `recall_tool()`, `recall_technique()`, and `recall_entity()` perform fast entity-indexed lookups (with `max_tlp` support on `recall_entity` / `recall_actor`). `synthesize(query, format, ..., max_tlp=...)` produces a TLP-annotated answer with citation ID checks. Community uses `direct_answer`. Other formats require the enterprise extension. `validate_synthesis()` needs an independent retrieval set. Verifying IDs leaves claim support unverified. `get_entity_relationships()`, `traverse_graph()`, `ingest_relationship()`, and `provenance_chain()` expose graph operations enforcing temporal edge validity (`valid_from`/`valid_until`/`revoked`) and optional `max_tlp`. Configuration lives in `config.yaml` with sections for `storage`, `typedb`, `neo4j`, `backend`, `embedding`, `llm`, `llm_ner`, `enrichment`, `extraction`, `retrieval`, `synthesis`, `governance` (`cloud_max_tlp`, `pii`, `limits`, `memory_defense`), `cache`, `lance`, `logging`, `telemetry`, `web`, `salience`, `spacing`, `decay`, `retrieval_weights`, and `opencti`.
