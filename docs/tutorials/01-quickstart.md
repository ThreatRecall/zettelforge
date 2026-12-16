---
title: "Quickstart: Your First Memory"
description: "Get started with ZettelForge in 5 minutes. Install via pip, store your first threat intel, and recall with alias resolution — no cloud or API keys required."
diataxis_type: "tutorial"
audience: "L1/L2 SOC Analyst"
tags: [tutorial, quickstart, getting-started]
last_updated: "2026-12-16"
version: "2.13.1"
---

# Quickstart: Your First Memory

**What you will build**: A working ZettelForge instance that stores threat intelligence about APT28 and Lazarus Group, recalls it by name, and synthesizes a brief from memory.

**What you will learn**:

- Storing CTI facts with `remember()`
- Recalling notes with `recall()` and `recall_actor()`
- Synthesizing answers with `synthesize()`

**Prerequisites**:

- [ ] [Python 3.11+](https://www.python.org/downloads/) installed

---

## Step 1: Install ZettelForge

Use a clean Python 3.11+ virtual environment and install v2.13.1 from PyPI.

```bash
python -m pip install zettelforge==2.13.1
```

For an editable installation of the same release, use its Git tag.

```bash
git clone --branch v2.13.1 https://github.com/ThreatRecall/zettelforge.git
cd zettelforge
python -m pip install -e .
```

Verify that the interpreter you will use reports `2.13.1`.

```bash
python -c "import zettelforge; print(zettelforge.__version__)"
```

> [!NOTE]
> Use a virtual environment (`python3.11 -m venv .venv && source .venv/bin/activate`) to keep dependencies isolated.

## Step 2: Store Your First Memories

> [!NOTE]
> ZettelForge runs embeddings in-process via fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, ~130 MB ONNX model downloaded automatically on first use) and stores notes and the knowledge graph in SQLite + LanceDB with zero external servers. For `synthesize()` and background LLM NER, run Ollama locally (`ollama pull qwen3.5:9b && ollama serve`) or install an optional LLM extra (`zettelforge[local]`, `zettelforge[local-onnx]`, or `zettelforge[litellm]`).

Open a Python shell or create a file called `quickstart.py`. Paste the following code and run it.

```python
from zettelforge import MemoryManager

mm = MemoryManager()

note1, status1 = mm.remember(
    "APT28 (Fancy Bear) deployed a modified X-Agent implant against "
    "Ukrainian government networks in March 2026. The implant used "
    "CVE-2025-21298 for initial access via spearphishing attachments.",
    source_type="report",
    source_ref="https://example.com/apt28-ukraine-2026",
    domain="cti"
)
print(f"Note 1: {note1.id} — {status1}")

note2, status2 = mm.remember(
    "Lazarus Group conducted Operation DreamJob targeting defense "
    "contractors in South Korea and Japan during Q1 2026. The campaign "
    "used trojanized job offer PDFs delivering the DreamJob backdoor "
    "via LinkedIn messages.",
    source_type="report",
    source_ref="https://example.com/lazarus-dreamjob-2026",
    domain="cti"
)
print(f"Note 2: {note2.id} — {status2}")

note3, status3 = mm.remember(
    "APT28 was also observed using Cobalt Strike beacons for lateral "
    "movement after initial X-Agent deployment. The beacons called back "
    "to infrastructure hosted on bulletproof providers in Moldova.",
    source_type="report",
    source_ref="https://example.com/apt28-cobalt-strike",
    domain="cti"
)
print(f"Note 3: {note3.id} — {status3}")
```

Expected output:

```
Note 1: note_a1b2c3d4 — created
Note 2: note_e5f6g7h8 — created
Note 3: note_i9j0k1l2 — created
```

> [!NOTE]
> Your note IDs will differ. The `created` status confirms each note was stored, entity-indexed, and added to the knowledge graph.

## Step 3: Recall by Query

```python
results = mm.recall("What tools does APT28 use?", domain="cti", k=5)

for note in results:
    print(f"[{note.id}] {note.content.raw[:120]}...")
```

Expected output:

```
[note_i9j0k1l2] APT28 was also observed using Cobalt Strike beacons for lateral movement after initial X-Agent deployment...
[note_a1b2c3d4] APT28 (Fancy Bear) deployed a modified X-Agent implant against Ukrainian government networks in March 2026...
```

The Cobalt Strike note appears first because graph retrieval prioritizes directly related entities.

## Step 4: Recall by Actor Name

```python
lazarus_notes = mm.recall_actor("Lazarus Group", k=5)

for note in lazarus_notes:
    print(f"[{note.id}] {note.content.raw[:120]}...")
```

Expected output:

```
[note_e5f6g7h8] Lazarus Group conducted Operation DreamJob targeting defense contractors in South Korea and Japan during Q1...
```

Alias resolution means "Lazarus Group" and "Hidden Cobra" return the same results.

## Step 5: Synthesize an Answer

```python
result = mm.synthesize(
    "Summarize what we know about APT28 activity in 2026.",
    format="synthesized_brief",
    k=10
)

print(result["synthesis"]["summary"])
print(f"\nSources: {len(result['sources'])} notes")
print(f"Confidence: {result['metadata']['confidence']}")
```

Expected output:

```
APT28 (Fancy Bear) conducted operations against Ukrainian government networks
in March 2026, deploying a modified X-Agent implant via spearphishing
attachments exploiting CVE-2025-21298. Post-compromise activity included
Cobalt Strike beacons for lateral movement, with C2 infrastructure hosted on
bulletproof providers in Moldova.

Sources: 2 notes
Confidence: 0.82
```

The SynthesisGenerator retrieved relevant notes, built a context window, and produced a fused brief with source attribution and a confidence score.

## What You Built

You now have a working ZettelForge instance with:

- **3 stored notes** about APT28 and Lazarus Group activity
- **Entity index entries** for actors (APT28, Lazarus), tools (X-Agent, Cobalt Strike), CVEs (CVE-2025-21298), and campaigns (Operation DreamJob)
- **Knowledge graph edges** linking actors to tools, CVEs, and campaigns in SQLite
- **Alias resolution** so "Fancy Bear" and "APT28" resolve to the same canonical entity

## Next Steps

- [Open the web dashboard](../how-to/use-web-interface.md) from a source checkout. Follow the screenshots to add a note, search it by name and inspect a graph node.
- [How-To: Ingest a Threat Report](../how-to/ingest-news-report.md) -- Use `remember_report()` to chunk and store long-form CTI documents.
- [Reference: Python API](../reference/memory-manager-api.md) -- Full documentation for `MemoryManager`, `BlendedRetriever`, and all public classes.
- [Explanation: Two-Phase Extraction Pipeline](../explanation/two-phase-pipeline.md) -- Understand why FactExtractor + MemoryUpdater prevents duplicate and stale notes.

---

## LLM Quick Reference

This tutorial demonstrated the core ZettelForge workflow: `remember()` stores text as a `MemoryNote`, runs governance and prompt-injection/MemSAD checks, performs non-mutating IOC refanging and extracts entities (24 types: 18 regex CTI/IOC types including actors, tools, CVEs, campaigns, Sigma/YARA rule IDs, IPv6/CIDR/ASN, plus 6 LLM NER conversational types), resolves aliases (e.g. "Fancy Bear" to canonical "apt28" using the [bundled mappings](../how-to/resolve-aliases.md)), computes Von Restorff salience, writes to SQLite WAL (including synchronized FTS5 BM25) + LanceDB (768-dim `nomic-ai/nomic-embed-text-v1.5-Q` vectors), retains independent observations, and schedules background causal triple extraction and LLM NER in the crash-safe SQLite enrichment ledger. `recall(query, ..., max_tlp=None)` classifies intent (`FACTUAL`/`TEMPORAL`/`RELATIONAL`/`CAUSAL`/`EXPLORATORY`) via `IntentClassifier`, then `BlendedRetriever` merges normalized vector similarity from LanceDB, graph BFS, and SQLite FTS5 BM25 lexical hits (with automatic local FTS5 fallback on vector timeout/error) using policy weights, RFC-008 salience/spacing/tier multipliers, and cross-encoder reranking. `recall_actor(name)` (also `recall_cve(id)`, `recall_tool(name)`, `recall_technique(id)`, `recall_entity(type, value)`) performs direct entity-index lookup bypassing vector search. `synthesize(query, format, ..., max_tlp=None)` retrieves notes and produces a TLP-annotated LLM answer in one of four formats (`direct_answer`, `synthesized_brief`, `timeline_analysis`, `relationship_map`), with opt-in citation grounding via `validate_synthesis()`.

**Installation options** include `pip install zettelforge` for the core library (Python 3.11+), `pip install zettelforge[local]` for in-process GGUF (`llama-cpp-python`), `pip install zettelforge[local-onnx]` for in-process ONNX (`onnxruntime-genai`), `pip install zettelforge[litellm]` for 100+ cloud providers, `pip install zettelforge[neo4j]` for opt-in Neo4j shortest-path queries and `pip install zettelforge[osint]` for OSINT collectors.

**Provider configuration** via `config.yaml` `llm:` section:
- `provider: ollama` -- requires running `ollama serve` at `http://localhost:11434` (default)
- `provider: local` + `local_backend: llama-cpp-python` -- fully offline GGUF inference
- `provider: local` + `local_backend: onnxruntime-genai` -- ONNX models with AMD ROCm / Intel OpenVINO / Apple CoreML
- `provider: litellm` -- set `model: gpt-4o` (or any LiteLLM model name) and API key; routes to the provider automatically

Prerequisites are Python 3.11+ (no Docker required for community SQLite + LanceDB; Docker is optional for Neo4j path-finding or enterprise TypeDB 3.x). Embeddings run in-process via fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, 768-dim). Default storage lives in `~/.amem` (override with `AMEM_DATA_DIR`). Governance policies (GOV-003, GOV-007, GOV-011, GOV-012, AGE-127) are enforced automatically.
