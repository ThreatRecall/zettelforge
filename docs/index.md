---
title: Agentic Memory for Cyber Threat Intelligence
description: ZettelForge documentation — tutorials, API reference, and architecture guides for the open-source CTI memory system with STIX knowledge graphs, alias resolution, and agent-native retrieval.
diataxis_type: "navigation"
audience: "all"
tags: [overview, navigation]
last_updated: "2026-12-01"
version: "2.9.0"
---

# ZettelForge Documentation

**Your SOC's most expensive asset walks out the door every day.**

When a senior analyst leaves, two or three years of context walks out with them -- customer environments, prior investigations, actor TTPs, false-positive patterns, every hard-won "wait, we've seen this before." ZettelForge is an agentic memory system built so that context stays with the team.

It extracts CVEs, threat actors, IOCs, ATT&CK techniques, and Sigma rule IDs from analyst notes and threat reports, resolves aliases (APT28 = Fancy Bear = STRONTIUM = Sofacy), and indexes vector-embedded Zettelkasten notes in LanceDB for retrieval in natural language by analysts and MCP clients (Claude Code, Claude Desktop, OpenClaw, Cline). Community defaults use SQLite + LanceDB, with an opt-in Neo4j path-query seam for fast undirected shortest-path queries and an optional TypeDB-backed STIX 2.1 enterprise graph backend. No external API keys are required by default. Fully offline operation is possible with the `local` provider after preloading models. For cloud-connected deployments, the `litellm` provider routes to OpenAI, Anthropic, Google, Groq, and 100+ other backends through a single interface.

**New here?** Start with the [5-minute Quickstart](tutorials/01-quickstart.md), `pip install zettelforge`, or `npx --yes zettelforge` for MCP clients.

**Upgrading to v2.9.0?** Python **3.11+** is required. See [Security Update 2.9.0](security-update-2.9.0.md) and the [Upgrade Guide](how-to/upgrade.md).

**Prefer a GUI?** The [Web Management Interface](how-to/use-web-interface.md) provides a full browser-based dashboard with search, knowledge graph exploration, live logs and telemetry, bulk ingestion, and live configuration editing. Start it with `python web/app.py` (requires `pip install zettelforge[web]`).

## Architecture Overview

For the research foundation and design rationale behind ZettelForge's dual-hemisphere (symbolic ontology plus GraphRAG) memory model, including the Cognitive Data Model basis and the evidence-and-provenance approach, see [Design philosophy: dual-hemisphere CTI memory](explanation/design-philosophy-dual-hemisphere.md).

ZettelForge uses a hybrid storage architecture with in-process AI. SQLite + LanceDB is the zero-config default (with an opt-in Neo4j path-query seam via `zettelforge[neo4j]`, and an enterprise TypeDB STIX 2.1 ontology extension). LanceDB stores unstructured notes as 768-dimensional vectors with IVF_PQ indexing. Embeddings are generated in-process by fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, ONNX runtime, ~7ms/embed). LLM inference runs through one of four backends selected by `llm.provider`: in-process GGUF via `llama-cpp-python`, in-process ONNX via `onnxruntime-genai`, Ollama HTTP, or LiteLLM routing to 100+ cloud providers. No external AI services are required by default. The `BlendedRetriever` fuses results from vector search and graph traversal weighted by classified query intent, then applies RFC-008 salience boosts, spacing reinforcement, HOT/WARM/COLD/FROZEN tier multipliers, and cross-encoder reranking.

Ingestion follows a two-phase pipeline protected by governance controls (GOV-011, optional Presidio PII detection, AGE-127 prompt-injection guardrails, and SEC-011/MemSAD write-time anomaly scoring). The **FactExtractor** distills raw text into scored candidate facts using an LLM. The **MemoryUpdater** compares each fact against existing notes and decides whether to ADD, UPDATE, DELETE, or NOOP -- preventing duplicates and keeping the knowledge base current.

Retrieval is intent-driven. The **IntentClassifier** categorizes each query as factual, temporal, relational, causal, or exploratory, then assigns vector/graph weight ratios to a traversal policy. The **BlendedRetriever** merges normalized vector similarity scores with graph BFS scores using those weights, applies salience and lifecycle-tier boosts (excluding frozen notes), and returns a single ranked list of notes.

```mermaid
graph TB
    subgraph Ingestion
        A[Raw Text / Report] --> B[FactExtractor]
        B -->|Scored Facts| C[MemoryUpdater]
        C -->|ADD / UPDATE / DELETE| D[MemoryStore]
    end

    subgraph Storage
        D --> E[(LanceDB<br/>Vector Index<br/>768-dim IVF_PQ)]
        D --> F[(SQLite WAL /<br/>Optional Neo4j or TypeDB)]
        F --- G[36 Seeded Aliases<br/>APT28, Lazarus, ...]
        F --- H[Knowledge Graph +<br/>Enrichment Ledger]
    end

    subgraph Retrieval
        I[Query] --> J[IntentClassifier]
        J -->|Policy Weights| K[BlendedRetriever<br/>+ Salience & Tiers]
        E --> K
        F --> K
        K --> L[Ranked Notes]
    end

    subgraph Synthesis
        L --> M[SynthesisGenerator]
        M --> N[direct_answer /<br/>synthesized_brief /<br/>timeline_analysis /<br/>relationship_map]
    end

    subgraph Governance
        O[GOV-003 / GOV-007]
        P[GOV-011 / Presidio PII]
        Q[AGE-127 Prompt Guard]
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
| [Resolve Aliases](how-to/resolve-aliases.md) | Map Fancy Bear to APT28 via alias resolution. |
| [Run Temporal Queries](how-to/run-temporal-query.md) | Query `valid-from`/`valid-until` edges and entity timelines. |
| [Set Up MCP Server](how-to/set-up-mcp-server.md) | Connect Claude Code, Claude Desktop, or other MCP clients via `npx zettelforge` or `python -m zettelforge.mcp`. |
| [Configure Neo4j](how-to/configure-neo4j.md) | Enable the opt-in Neo4j path-query backend and standalone sync job (`zettelforge[neo4j]`). |
| [Passive OSINT Enrichment](how-to/passive-osint-enrichment.md) | Run RFC-016 OSINT collectors into the knowledge graph (`zettelforge[osint]`). |
| [Configure Sigma Ingestion](how-to/configure-sigma-ingestion.md) & [YARA Ingestion](how-to/configure-yara-ingestion.md) | Ingest and validate Sigma and CCCS YARA detection rules as memory notes. |
| [Use Detection Rules](how-to/use-detection-rules.md) | Query and explain ingested Sigma/YARA rules. |
| [Use Web Interface](how-to/use-web-interface.md) | Run and navigate the FastAPI + vanilla JS Web Management Interface (`zettelforge[web]`). |
| [Configure PII Detection](how-to/configure-pii.md) | Enable Microsoft Presidio PII logging, redaction, or blocking (`zettelforge[pii]`). |
| [Configure LanceDB](how-to/configure-lancedb.md) & [Maintain LanceDB](how-to/maintain-lancedb.md) | Tune IVF_PQ index, similarity threshold, entity boost, and version compaction. |
| [Integrate with Your LLM Agent](how-to/integrate-llm-agent.md), [LangChain](how-to/integrate-with-langchain.md), & [CrewAI](how-to/integrate-with-crewai.md) | Wire ZettelForge into agent loops, LangChain retrievers, and CrewAI tools. |
| [Configure TypeDB](how-to/configure-typedb.md) & [OpenCTI](how-to/configure-opencti.md) | Optional STIX 2.1 TypeDB backend and bi-directional OpenCTI sync (enterprise extension). |
| [Upgrade](how-to/upgrade.md) & [Troubleshoot](how-to/troubleshoot.md) | Release upgrade paths (including v2.9.0 Python 3.11+ notes) and operational diagnostics. |

### Reference (Information-Oriented)

Exact specifications for every public class, method, and configuration option.

| Reference | Description |
|-----------|-------------|
| [Memory Manager API](reference/memory-manager-api.md) | `MemoryManager` public methods (including `reinforce_note`, `refresh_memory_tiers`, `flush`, `remember_chunked`) and `MemoryNote` / `DetectionMeta` schemas. |
| [Configuration](reference/configuration.md) | All `config.yaml` sections (including `neo4j`, `salience`, `spacing`, `decay`, `retrieval_weights`, `governance.memory_defense`), defaults, and environment variable overrides. |
| [Retrieval Policies](reference/retrieval-policies.md) | Intent-to-policy weight mapping, normalized fusion, RFC-008 salience/tier boosts, and cross-encoder reranking. |
| [MCP Protocol](reference/mcp-protocol.md) | JSON-RPC 2.0 tool schemas, lifecycle, and error codes for the stdio MCP server. |
| [Detection Rules Schema](reference/detection-rules-schema.md) | `DetectionRule`, `SigmaRule`, `YaraRule`, `DetectionMeta`, `RuleExplanation`, and `sigma_rule` extraction. |
| [STIX 2.1 Schema](reference/stix-schema.md) & [KG Edge Schema](reference/kg-edge-schema.md) | Entity types, relation types, and edge schemas. |
| [Governance Controls](reference/governance-controls.md) | GOV-003/007/011/012 and AGE-127 prompt-injection guard enforcement matrix. |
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

- **Hybrid retrieval with salience & tiered decay (RFC-008)** -- `BlendedRetriever` fuses vector similarity (LanceDB) with graph traversal weighted by query intent, then applies Von Restorff salience boosts, spacing reinforcement (`reinforce_note()`), HOT/WARM/COLD/FROZEN lifecycle tier multipliers (`refresh_memory_tiers()`), and cross-encoder reranking.
- **Two-phase ingestion** -- `FactExtractor` scores candidate facts; `MemoryUpdater` deduplicates against existing notes before storage; RFC-018 Phase 0 SQLite ledger tracks background enrichment jobs.
- **STIX 2.1 knowledge graph & opt-in Neo4j path-finding** -- Zero-config SQLite graph by default, opt-in Neo4j path-query seam (`zettelforge[neo4j]` + `python -m zettelforge.scripts.neo4j_sync`) for ~20x faster undirected shortest-path queries, and optional TypeDB 3.x STIX ontology (enterprise extension).
- **20 entity types & 36 seeded CTI aliases** -- Extracts CVEs, intrusion sets, actors, tools, campaigns, ATT&CK techniques, Sigma rule IDs (`sigma_rule`), IOCs, and conversational entities; resolves aliases automatically (APT28/Fancy Bear/Strontium, Lazarus/Hidden Cobra/Diamond Sleet, etc.).
- **First-class Sigma & YARA detection rules** -- Typed `DetectionMeta` metadata, SigmaHQ schema validation, CCCS YARA metadata tiers, and LLM rule explainer.
- **Security & governance controls** -- GOV-003/007/011/012 enforcement, OCSF audit logs, AGE-127 prompt-injection guardrails, SEC-011/MemSAD write-time anomaly defense (`audit`/`block`/`quarantine`), and optional Presidio PII detection.
- **OSINT enrichment layer (RFC-016)** -- Passive and live opt-in collectors (`zettelforge[osint]`) persisting canonicalized nodes and edges into the knowledge graph.
- **MCP server (Python + npm)** -- Launch via `npx --yes zettelforge` or `python -m zettelforge.mcp` for Claude Code, Claude Desktop, Cline, and OpenClaw.
- **Multi-backend LLM & agent integrations** -- Four LLM providers (`ollama`, `local` GGUF/ONNX, `litellm`, `mock`), LangChain retriever (`zettelforge[langchain]`), CrewAI tools (`zettelforge[crewai]`), and Web Management Interface (`zettelforge[web]`).

## LLM Quick Reference

ZettelForge (v2.9.0, MIT license) is an agentic memory system for cyber threat intelligence. It requires **Python 3.11+**. By default, storage uses SQLite (WAL mode) together with LanceDB for vector-indexed notes; an opt-in Neo4j path-query seam (`zettelforge[neo4j]`, `ZETTELFORGE_NEO4J_PATHFINDING=true`) accelerates undirected shortest-path queries via a derived read-replica synced by `python -m zettelforge.scripts.neo4j_sync`; TypeDB 3.x via Docker on port 1729 is an optional enterprise graph backend. Embeddings run in-process via fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, 768-dim, ONNX). The default LLM provider is Ollama (`provider: ollama`, `model: qwen3.5:9b`).

Three additional LLM providers are available as optional extras:

- **`provider: local`** with `pip install zettelforge[local]` for in-process GGUF inference via `llama-cpp-python` (fully offline, `Qwen2.5-3B-Instruct` Q4_K_M default).
- **`provider: local` with `local_backend: onnxruntime-genai`** and `pip install zettelforge[local-onnx]` for in-process ONNX inference (AMD ROCm, Intel OpenVINO, Apple CoreML support).
- **`provider: litellm`** with `pip install zettelforge[litellm]` for unified routing to 100+ providers (OpenAI, Anthropic, Google, Groq, Together AI, AWS Bedrock, OpenRouter, and more) via model name prefix matching.

The primary interface is `MemoryManager`. `remember(content, ..., metadata=...)` stores a note with governance/prompt-injection/MemSAD checks, entity extraction (20 types including `sigma_rule`), alias resolution, salience scoring, knowledge graph update, supersession check, and async background enrichment (causal triples, LLM NER, A-Mem evolution). `remember_chunked()` splits long inputs into linked notes; `remember_with_extraction()` and `remember_report()` run the two-phase FactExtractor + MemoryUpdater pipeline; `flush()` drains in-flight background enrichment. `recall(query)` classifies intent (`FACTUAL`/`TEMPORAL`/`RELATIONAL`/`CAUSAL`/`EXPLORATORY`), runs `BlendedRetriever` with normalized vector + graph fusion, applies RFC-008 salience boosts and HOT/WARM/COLD/FROZEN tier multipliers (excluding frozen notes), and cross-encoder reranks. `reinforce_note(note_id)` increments spacing-effect reinforcement; `refresh_memory_tiers()` recomputes lifecycle tiers. `recall_actor()`, `recall_cve()`, `recall_tool()`, `recall_technique()`, and `recall_entity()` perform fast entity-indexed lookups. `synthesize(query, format)` produces an LLM-synthesized answer in one of four formats (`direct_answer`, `synthesized_brief`, `timeline_analysis`, `relationship_map`). `get_entity_relationships()`, `traverse_graph()`, `ingest_relationship()`, and `provenance_chain()` expose graph operations. Configuration lives in `config.yaml` with sections for `storage`, `typedb`, `neo4j`, `backend`, `embedding`, `llm`, `llm_ner`, `enrichment`, `extraction`, `retrieval`, `synthesis`, `governance` (`pii`, `limits`, `memory_defense`), `cache`, `lance`, `logging`, `telemetry`, `web`, `salience`, `spacing`, `decay`, `retrieval_weights`, and `opencti`.
