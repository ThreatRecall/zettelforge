# ZettelForge

<!-- mcp-name: io.github.rolandpg/zettelforge -->

**Local, source-linked memory for cyber threat intelligence.**

Store analyst notes and reports, look up an actor by alias, and trace an answer back to the evidence behind it. Python applications and MCP clients can share a local note store. Record reviewed decisions in Python and replay their evidence through a restricted MCP client.

ZettelForge extracts CVEs, actors, indicators and ATT&CK techniques, indexes text and embeddings, and keeps a graph of observations and relationships. Local Python retrieval requires no API key. The web dashboard requires `ZETTELFORGE_WEB_API_KEY`. Preload models for offline use and review provider settings before handling marked content.

[![PyPI](https://img.shields.io/pypi/v/zettelforge)](https://pypi.org/project/zettelforge/)
[![Downloads/month](https://static.pepy.tech/personalized-badge/zettelforge?period=month&units=international_system&left_color=grey&right_color=blue&left_text=downloads%2Fmonth)](https://pepy.tech/projects/zettelforge)
[![Star History](https://api.star-history.com/svg?repos=ThreatRecall/zettelforge&type=Date)](https://star-history.com/#ThreatRecall/zettelforge&Date)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://opensource.org/licenses/MIT)
[![CI](https://github.com/ThreatRecall/zettelforge/actions/workflows/ci.yml/badge.svg)](https://github.com/ThreatRecall/zettelforge/actions)
[![Open Issues](https://img.shields.io/github/issues/ThreatRecall/zettelforge?color=blue)](https://github.com/ThreatRecall/zettelforge/issues)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/ThreatRecall/zettelforge)

**[Star](https://github.com/ThreatRecall/zettelforge) · [`pip install zettelforge`](https://pypi.org/project/zettelforge/) · [Docs](https://docs.threatrecall.ai/) · [ThreatRecall (hosted)](https://threatrecall.ai) · [Changelog](https://github.com/ThreatRecall/zettelforge/blob/v2.13.1/CHANGELOG.md)**

> **[ZettelForge v2.13.1](https://github.com/ThreatRecall/zettelforge/releases/tag/v2.13.1)** requires a [web API key](https://docs.threatrecall.ai/reference/web-api/#authentication) for the dashboard and fixes LanceDB counts, statistics and recent entries.

<p align="center">
  <img src="https://raw.githubusercontent.com/ThreatRecall/zettelforge/master/docs/assets/demo.gif" width="720" alt="ZettelForge demo -- CTI agentic memory in action">
</p>

## Try a case review without a model

A hunt found nothing last year. A newer Sigma rule covers the same technique.
Should the team revisit its coverage? From this checkout, run one command
with [uv](https://docs.astral.sh/uv/) and Python 3.11 or later.

```bash
uv run --no-project examples/review_hunt.py
```

The first run installs the pinned package and its dependencies. The example
downloads two public files from GitHub, verifies their hashes and compares
their ATT&CK IDs. Expect **T1195.002** and a simulated review backed by two
quotes. With one source excluded, the dedicated MCP reader returns no case.
The journal is temporary. No detection runs and no API key is needed.
[Follow the walkthrough](https://docs.threatrecall.ai/how-to/review-a-hunt/).

## Install and upgrade

| What you need | How to start |
|---|---|
| [Python library and MCP server](https://pypi.org/project/zettelforge/2.13.1/) | Use Python 3.11+ and run `python -m pip install zettelforge==2.13.1`. |
| [npm launcher for ordinary MCP tools](https://www.npmjs.com/package/zettelforge/v/2.13.1) | With Node.js 18+ and [uv](https://docs.astral.sh/uv/), run `npx --yes zettelforge@2.13.1`. |
| Web dashboard | Follow the [source installation](https://docs.threatrecall.ai/how-to/use-web-interface/) below. |

Upgrading from 2.10.0? Stop writers and back up the complete store first.
Follow the [upgrade guide](https://docs.threatrecall.ai/how-to/upgrade/) to check evidence, source
restrictions and retrieval on a disposable copy.

### Open the web dashboard

From the root of the [v2.13.1 source](https://github.com/ThreatRecall/zettelforge/tree/v2.13.1), install the web dependencies
and start the local server with Python 3.11 or later. Generate a unique key in
your password manager. Enter it at the Bash prompt and again in the browser.

```bash
python -m pip install -e ".[web]"
read -rsp "Web API key: " ZETTELFORGE_WEB_API_KEY
export ZETTELFORGE_WEB_API_KEY
python web/app.py
```

Open [ZettelForge on port 8088](http://127.0.0.1:8088/). Follow the
[illustrated walkthrough](https://docs.threatrecall.ai/how-to/use-web-interface/) to save a report,
check its source in Recall and explore the knowledge graph. The screenshot
uses fictional exercise data.

[![ZettelForge dashboard with search, note entry, entity counts and recent activity](https://raw.githubusercontent.com/ThreatRecall/zettelforge/v2.13.1/docs/assets/web-ui/dashboard.png)](https://docs.threatrecall.ai/how-to/use-web-interface/)

## Replay an analyst decision

An analyst closes a case on Wednesday under a documented exception. On Friday
the policy owner reports that the exception ended Tuesday. Which evidence did
the analyst have, and does the corrected record still support the decision?

The optional **decision memory** journal records the verdict, rationale, policy
version and exact evidence revisions. Compare the facts known at each review
time, follow typed relationships and find precedents that are still eligible
under the same policy. A prior verdict never authorizes a new exception.

With the Python package installed, [run the example](https://docs.threatrecall.ai/how-to/replay-a-decision/).
The journal is local to a
tenant's directory. A trusted writer uses the [Python API](https://docs.threatrecall.ai/reference/decision-memory/).
A [dedicated MCP reader](https://docs.threatrecall.ai/how-to/review-decisions-over-mcp/) can replay a case,
read revision history, follow evidence links and look up precedents under a
specific policy. Its launcher fixes the tenant, domain, clearance and optional
source list. Verify the server version and four decision tools before sending
a case ID. Servers through v2.12.0 ignore the decision settings.

## Review a suggested relationship

Given a sentence in passive voice, the extractor can put the actor first
and point back to the exact words that support the suggestion.

```python
from zettelforge import extract_relationships

text = "Update. AmberMoth is a backdoor that has been used by APT81 in operations."
edge, = extract_relationships(text)
print(edge.from_value, edge.relationship, edge.to_value)  # apt81 USES ambermoth
print(text[edge.start:edge.end])
```

New `cti` and `threat_intel` notes can carry these suggestions in the
ordinary graph. [Inspect the evidence](https://docs.threatrecall.ai/how-to/review-relationships/)
before using it. Candidates stay out of ranked graph recall and never enter
the decision journal automatically.

## The problem

An analyst taking over an investigation needs to find the reports behind a
verdict, recognize aliases across sources, check sharing restrictions and
decide whether a previous exception still applies.

| Analyst question | Where to start |
|---|---|
| Which reports mention an actor under another name? | [Resolve aliases](https://docs.threatrecall.ai/how-to/resolve-aliases/) |
| How are exact technique IDs and passages ranked? | [Retrieval policies](https://docs.threatrecall.ai/reference/retrieval-policies/) |
| Which source supports a generated answer? | [Inspect citations and excerpts](https://docs.threatrecall.ai/reference/memory-manager-api/) |
| What could the original reviewer see? | [Replay a decision](https://docs.threatrecall.ai/how-to/replay-a-decision/) |
| What works through MCP? | [Tools and handling filters](https://docs.threatrecall.ai/reference/mcp-protocol/) |
| How well does it work on public reports? | [Paired results and limits](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/benchmarks/qualification/results-2.13/README.md) |

## Data Pipeline
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/ThreatRecall/zettelforge/master/docs/assets/zettelforge_architecture.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/ThreatRecall/zettelforge/master/docs/assets/zettelforge_architecture-light.svg">
    <img src="https://raw.githubusercontent.com/ThreatRecall/zettelforge/master/docs/assets/zettelforge_architecture.svg" width="720" alt="ZettelForge architecture -- neural recall loop: ingest, enrich, retrieve, synthesize, backed by SQLite + LanceDB">
  </picture>
</p>


## Features

**Entity Extraction & IOC Refanging** -- Automatically identifies 24 entity types across regex (18 CTI/IOC types) and LLM NER (6 conversational types): CVEs, intrusion sets, threat actors, tools, campaigns, ATT&CK techniques, Sigma rule IDs (`sigma_rule`), YARA rules (`yara_rule`), IOCs (`ipv4`, `ipv6`, `cidr`, `asn`, `domain`, `url`, `md5`, `sha1`, `sha256`, `email`), people, locations, organizations, events, activities, and temporal references. Common defanged observables (`hxxp://`, `[.]`, `[@]`, `[:]`) are refanged during extraction without mutating raw note text, and STIX 2.1 types are preserved throughout.

**TLP 2.0 Governance & Fail-Closed Synthesis Egress Guard** -- Enforces Traffic Light Protocol ceilings (`TLP:CLEAR` through `TLP:RED`, fail-closed on unknown markings or ceilings) across `recall()`, `recall_entity()`, `recall_actor()`, `get_context()`, `synthesize()`, `traverse_graph()`, `get_entity_relationships()`, `provenance_chain()`, and MCP tools. Synthesis responses carry high-water-mark TLP annotations, and `TLPEgressViolationError` blocks `TLP:AMBER+STRICT` and `TLP:RED` notes from being sent during `synthesize()` to cloud LLM providers (including fallback providers such as `litellm`) unless explicitly overridden via `ZETTELFORGE_CLOUD_MAX_TLP` (for strict zero-cloud-egress handling across ingestion, `remember(evolve=True)`, `remember_report()`, and background enrichment, configure a local LLM provider with no cloud fallback).

**Knowledge Graph, Temporal Validity & Opt-in Neo4j Path-Finding** -- Entities become nodes, co-occurrence becomes edges, and non-routable IP/CIDR ranges (RFC 1918, loopback, link-local, documentation) are suppressed so internal addresses never become cross-incident hubs. Edges carry TLP provenance and enforce temporal validity (`valid_from`, `valid_until`, `revoked`) across standard and causal traversals. SQLite is the zero-config system of record; optionally enable Neo4j (`pip install zettelforge[neo4j]`, `ZETTELFORGE_NEO4J_PATHFINDING=true`) with the standalone sync job (`python -m zettelforge.scripts.neo4j_sync`) for ~20x faster undirected shortest-path queries.

**Offline CTI vocabulary.** Existing aliases and local overrides take precedence. The package includes a pinned Enterprise ATT&CK name index and recognizes calendar mentions. It records a directional relation only for a narrow set of explicit statements. Co-mentions remain discovery links. See [vocabulary provenance and limitations](https://docs.threatrecall.ai/how-to/resolve-aliases/).

**3-Way Hybrid Retrieval + Salience, Spacing & Tiered Decay (RFC-008)** -- Fuses three retrieval channels weighted by 5-type intent classification (factual, temporal, relational, causal, exploratory): 768-dim fastembed vector similarity (ONNX), BFS knowledge-graph traversal, and a synchronized CTI-friendly SQLite FTS5 BM25 index (`unicode61 tokenchars '._-:/\'` preserving Windows registry paths, mutexes, CLI flags, filenames, and hashes, with automatic local FTS5 fallback when vector retrieval stalls or errors). Results are ranked with Von Restorff salience scoring, spacing-effect reinforcement (`reinforce_note()`), HOT/WARM/COLD/FROZEN lifecycle tiers (`refresh_memory_tiers()`), and cross-encoder reranking. Authoritative/durable CTI notes (Tier A, CISA KEV, detection rules, and `knowledge` semantics) are capped at `COLD` and never auto-frozen.

**Memory Evolution** -- Independent notes can share an actor or CVE. With `evolve=True`, a model can propose a specific correction. Use `mm.mark_note_superseded(old_id, new_id)` for an explicit same-domain replacement. Include older versions with `exclude_superseded=False`.

**Write-time checks.** The prompt-injection guard runs at storage, retrieval and synthesis boundaries. Memory anomaly detection supports audit, block and quarantine modes. Microsoft Presidio PII detection is optional.

**Crash-Safe Enrichment Ledger** -- Background causal extraction, LLM NER, and neighbor evolution jobs are tracked in the SQLite RFC-018 enrichment ledger (`enrichment_jobs`). On startup, `replay_orphaned_enrichment_jobs()` recovers abandoned `queued`/`running` jobs with atomic durable worker ownership claims (preventing duplicate execution across concurrent managers), oldest-first paging across large backlogs, bounded retries (`dead_lettered` / `cancelled`), and live ledger health in `get_stats()`.

**Passive & Live OSINT Enrichment** -- Opt-in RFC-016 OSINT executor (`pip install zettelforge[osint]`) enriches domains, IPs, ASNs, netblocks, emails, aliases, and crypto wallets into the knowledge graph with canonical entity resolution.

**Synthesis with evidence.** Community returns direct answers. Briefs, timelines and relationship maps require the enterprise extension. Each quote includes character offsets into the stored note. A verified citation means its ID belongs to the independently retrieved source set. Claim support still needs review. See [synthesis and citation validation](https://docs.threatrecall.ai/reference/memory-manager-api/).

**In-process by architecture** -- fastembed (ONNX) for embeddings, llama-cpp-python or onnxruntime-genai for optional local LLM inference, SQLite (WAL + FTS5) + LanceDB for storage, and Ollama on localhost by default (or 100+ providers via `pip install zettelforge[litellm]`). No external API keys are required. Outbound network access may occur on first run when embedding/LLM models are downloaded; after models are preloaded, it can run fully offline (including on air-gapped hosts).

**Audit logging in OCSF schema** -- Every operation emits a structured event in the Open Cybersecurity Schema Framework format. What you do with the log stream (SIEM, WORM store, nothing) is up to you.

## Quick Start

### 30-second hello world (no LLM required)

```bash
pip install zettelforge
```

```python
from zettelforge import MemoryManager
from zettelforge.note_schema import Metadata

mm = MemoryManager()

# Store CTI -- entities (CVEs, actors, ATT&CK IDs, defanged IOCs) extracted via regex
mm.remember("APT28 uses Cobalt Strike for lateral movement via T1021 and C2 hxxps://c2[.]example[.]org/stage2")
mm.remember("APT28 (Fancy Bear) targets NATO defense contractors with spear-phishing")
mm.remember(
    r"Implant creates mutex Global\CobaltMutex_9f2 before beacon check-in",
    domain="cti",
    metadata=Metadata(domain="cti", tlp="TLP:GREEN"),
)

# 3-way hybrid recall (vector + graph + FTS5 BM25) with alias resolution and TLP filtering
for note in mm.recall("What tools does Fancy Bear use?", k=3, max_tlp="TLP:AMBER"):
    print(f"[{note.metadata.tier} | {note.metadata.tlp}] {note.content.raw}")

# Exact CTI artifact lookup powered by synchronized SQLite FTS5 BM25
for note in mm.recall(r"Global\CobaltMutex_9f2", k=3):
    print(note.content.raw)
```

That works on a fresh `pip install` with no external services. Embeddings run in-process via fastembed (~80MB ONNX model downloaded on first call). `MemoryManager()` writes to `~/.amem/` by default; override with `AMEM_DATA_DIR` or via config. A runnable copy lives at [`examples/quickstart.py`](https://github.com/ThreatRecall/zettelforge/blob/v2.13.1/examples/quickstart.py).

### Add an LLM for synthesis and richer extraction

```bash
ollama pull qwen3.5:9b && ollama serve
```

```python
# With Ollama running, synthesize() returns a TLP-annotated summary across stored notes
answer = mm.synthesize("Summarize known APT28 TTPs", max_tlp="TLP:AMBER")
print(answer["metadata"]["tlp"], answer["synthesis"]["answer"])
# Background LLM NER also enriches stored notes with additional entities
```

ZettelForge auto-detects Ollama. To use a different provider (`local` llama-cpp or onnxruntime-genai, `litellm` for 100+ providers, `mock` for tests), see [Configuration](#configuration). Without an LLM, `synthesize()` still returns a structured response but the `answer` field is a fallback placeholder -- only `remember` and `recall` produce useful results in pip-only mode.

### Memory Evolution

```python
# New intel arrives -- evolve=True enables memory evolution:
# LLM extracts facts, compares to existing notes, decides ADD/UPDATE/DELETE/NOOP
mm.remember(
    "APT28 has shifted tactics. They dropped DROPBEAR and now exploit edge devices.",
    domain="cti",
    evolve=True,   # compare observations and consider a specific replacement
)
```

## How It Works

Every `remember()` call triggers a pipeline:

1. **Governance & Security Validation** -- input validation, CTI-calibrated AGE-127 prompt-injection guard, optional Presidio PII scan, and MemSAD write-time anomaly scoring
2. **Entity Extraction & IOC Refanging** -- non-mutating IOC refanging + regex and LLM NER extract 24 entity types (CVEs, intrusion sets, threat actors, tools, campaigns, ATT&CK techniques, Sigma/YARA rules, IPv4/IPv6/CIDR/ASN, domains, URLs, MD5/SHA1/SHA256, emails, people, locations, organizations, events, activities, temporal references) and resolve aliases against the bundled MITRE/MISP table
3. **Knowledge Graph & Salience Update** -- entities become nodes (suppressing non-routable IP/CIDR hubs), edges record TLP provenance and temporal bounds, Von Restorff salience score is computed, and LLM infers causal triples
4. **Vector + Lexical Indexing** -- 768-dimensional FastEmbed vectors (ONNX, in-process) stored in LanceDB alongside an automatically maintained CTI-friendly SQLite FTS5 BM25 index
5. **Retention** -- keep independent observations and record explicit replacement links
6. **Dual-Stream Write & Crash-Safe Ledger** -- the synchronous path persists the note; causal enrichment and LLM NER are recorded with durable worker ownership in the SQLite enrichment ledger, deferred to a background worker, and automatically replayed on startup after crashes (when `ZETTELFORGE_ENRICHMENT_ENABLED=true`)

Every `recall()` call blends three retrieval channels:

1. **Vector similarity** -- semantic search over fastembed embeddings in LanceDB
2. **Graph traversal** -- BFS over knowledge-graph edges filtered by temporal validity (`valid_from`/`valid_until`/`revoked`) and `max_tlp`, scored by hop distance
3. **Lexical BM25 (SQLite FTS5)** -- exact-token CTI artifact matching (mutexes, registry paths, CLI flags, hashes, filenames), with automatic local FTS5 fallback if vector retrieval stalls or fails
4. **Intent routing** -- query classified as factual/temporal/relational/causal/exploratory, weights adjusted per channel
5. **Salience, Spacing & Tiered Decay (RFC-008)** -- post-fusion salience boost, spacing-effect memory strength, and HOT/WARM/COLD/FROZEN tier multipliers (frozen notes excluded; durable CTI notes capped at COLD)
6. **Cross-encoder reranking & governance filtering** -- ms-marco-MiniLM reorders top candidates, with superseded-note exclusion (`exclude_superseded=True`) and TLP 2.0 ceiling enforcement (`max_tlp`)

## Connect an MCP client

### Option A · npm launcher

Use Node.js 18+ with [uv](https://docs.astral.sh/uv/). If the launcher cannot
start `uvx`, it tries an installed Python server whose version may differ.
Check the running server version before using the ordinary profile. For
[restricted review](https://docs.threatrecall.ai/how-to/review-decisions-over-mcp/), configure
an absolute path to a verified Python interpreter in a dedicated environment.

```json
{
  "mcpServers": {
    "zettelforge": {
      "command": "npx",
      "args": ["--yes", "zettelforge@2.13.1"]
    }
  }
}
```

### Option B · Python entrypoint

```bash
python -m pip install zettelforge==2.13.1
```

Create or edit `.claude.json` in your project root (or `~/.claude/.claude.json` for global access):

```json
{
  "mcpServers": {
    "zettelforge": {
      "command": "python3",
      "args": ["-m", "zettelforge.mcp"]
    }
  }
}
```

If ZettelForge is installed in a virtual environment, use the full path to that Python interpreter:

```json
{
  "mcpServers": {
    "zettelforge": {
      "command": "/home/user/.venvs/zettelforge/bin/python",
      "args": ["-m", "zettelforge.mcp"]
    }
  }
}
```

Start Claude Code and verify the tools are available:

```bash
claude
# Inside the session, ask: "What tools do you have available from zettelforge?"
```

The default profile exposes seven tools. These are `zettelforge_remember`, `zettelforge_recall` (excludes superseded notes by default and returns full provenance metadata), `zettelforge_synthesize` (returns source references, citation ID checks and high-water-mark `tlp`), `zettelforge_entity` (21 entity types with alias-aware actor routing), `zettelforge_graph`, `zettelforge_stats`, and `zettelforge_sync` (requires enterprise package). All read and graph tools (`zettelforge_recall`, `zettelforge_entity`, `zettelforge_synthesize`, `zettelforge_graph`) accept an optional `max_tlp` ceiling. See the [MCP protocol reference](https://docs.threatrecall.ai/reference/mcp-protocol/) for full schemas, JSON-RPC request/response examples, error codes, and the lazy-singleton lifecycle. For troubleshooting, virtualenv paths, and manual tool testing, see [set-up-mcp-server](https://docs.threatrecall.ai/how-to/set-up-mcp-server/).

## Benchmarks

[Spec 007](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/specs/007-decision-mcp-relations/spec.md) compares
[v2.13.0 with v2.12.0](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/benchmarks/qualification/results-2.13/README.md)
on source snapshots taken before the web and telemetry fixes.
The restricted MCP reader passed **19 of 19** controlled checks. On 158
ATT&CK descriptions with published group-to-software links, matching rose
from **2 to 84**. The product shares ATT&CK vocabulary. This positive-only
test cannot measure precision.

**The AZERG requirement remains unmet.** Both versions matched **0 of 243**
mapped relationships. All 25 new suggestions had valid evidence spans and
fell outside the judged pairs. Neither version hit any of 73 explicit
negatives. The split was evaluated repeatedly during development.

The 14 common workloads showed no change in retrieval quality. Both versions
passed the 32 controls and 100 access decisions. CTI-Rationale and blinded
analyst judgments remain unverified.

[Spec 008](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/specs/008-entity-resolution-precision/spec.md) proposes the next
three priorities. First, recognize each named entity in the source. Then
resolve both endpoints to the right identities and types. Finally, measure
how often independent reviewers agree that the passage supports the
complete relationship. Only **4 of 243** AZERG triples had both names in
the v2.13.0 mention index. The [review guide and worksheet](https://docs.threatrecall.ai/how-to/judge-relationship-precision/)
explain how to measure precision and missed claims. The study is pending.

[Spec 006](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/specs/006-decision-memory/spec.md) tests late corrections, competing
writers, stale feeds, restricted evidence and policy-scoped precedent search.
The [v2.12.0 comparison](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/benchmarks/qualification/results-2.12/README.md)
found all 49 time pairs exact and all 20 replay checks passing. The 14
shared tracks matched across 263 non-timing values, including full-report
technique ID Recall@10 of 18.87% and chunked Recall@10 of 20.80%. A separate
concurrency test caught a stale note overwrite. The SQLite fix preserves
edits and deletions that occur during background consolidation.

In the earlier comparison of **v2.10.0 and v2.11.0**, across 306 technique-ID queries on 182 CyberThreat-Eval reports, reranked Recall@10 rose from **5.49% to 18.87%**. The corresponding first-run p95 went from **127 to 160 ms**. Known labels are a search proxy. That comparison recovered **0 of 243** mapped AZERG triples.

The [Spec 004 baseline](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/benchmarks/qualification/README.md) found three controlled failures on v2.10.0. The [Spec 005 candidate](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/specs/005-evidence-integrity/spec.md) passed all 32 controlled checks and the 100 allowed or denied source decisions. **Production qualification remains open.** Blinded analyst judgments, independently reviewed claim support, a later confirmation set and target-host budgets are still missing. See the [results](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/benchmarks/qualification/results-2.11/README.md) and [reproduction protocol](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/benchmarks/qualification/PROTOCOL.md).

In the [v2.10.0 source retrieval comparison](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/benchmarks/cti-2.10.md), the expected report ranked first on 20 of 20 fixture questions, up from 17. Median latency increased from 6.88 ms to 7.56 ms. The fixture covers eight reports and measures source retrieval only.

The following historical results use different metrics and configurations.

| Benchmark | What it measures | Score |
|---|---|---|
| **CTI Retrieval** (CTIBench subset) | Attribution, CVE linkage, multi-hop | **75.0%** |
| **RAGAS** | Retrieval quality (keyword presence) | **78.1%** |
| **LOCOMO** (ACL 2024) | Conversational memory recall | **22.0%** |

The **Score** column reports ZettelForge measurements run with Ollama-hosted models, with one exception: the LOCOMO row was re-measured at v2.1.1 using an Ollama cloud judge for evaluation grading (not local generation). See the [full benchmark report](https://github.com/ThreatRecall/zettelforge/blob/v2.13.0/benchmarks/BENCHMARK_REPORT.md) for benchmark-specific methodology, version history, and per-suite judge configuration.

## Detection Rules as Memory (Sigma + YARA)

Sigma and YARA rules are first-class memory primitives. Parse, validate, and ingest a rule and its tags become graph edges: MITRE ATT&CK techniques, CVEs, threat-actor aliases, tools, and malware families resolve against the same ontology as every other note. A shared `DetectionRule` supertype carries `SigmaRule` and `YaraRule` subtypes, so a single rule UUID is addressable across both formats.

Sigma rules are validated against the vendored [SigmaHQ JSON schema](https://github.com/SigmaHQ/sigma-specification). YARA rules are parsed with plyara and checked against the [CCCS YARA metadata standard](https://github.com/CybercentreCanada/CCCS-Yara) (tiers: `strict`, `warn`, `non_cccs`). Ingest is idempotent -- re-ingesting an unchanged rule returns the original note via a content-hashed `source_ref`.

```python
from zettelforge import MemoryManager
from zettelforge.sigma import ingest_rule as ingest_sigma
from zettelforge.yara import ingest_rule as ingest_yara

mm = MemoryManager()
ingest_sigma("rules/proc_creation_win_office_macro.yml", mm)
ingest_yara("rules/webshell_china_chopper.yar", mm, tier="warn")
```

```bash
# Bulk ingest from SigmaHQ or a private rule repo
python -m zettelforge.sigma.ingest /path/to/sigma/rules/
python -m zettelforge.yara.ingest /path/to/yara/rules/ --tier warn

# CI fixture check -- parse + validate, no writes
python -m zettelforge.sigma.ingest rules/ --dry-run
```

An LLM rule explainer (`zettelforge.detection.explainer.explain`) produces a structured JSON summary -- intent, key fields, evasion notes, false-positive hypotheses -- for any `DetectionRule`. It runs synchronously on demand in v1; async enrichment-queue wiring is v1.1. Rate-limited via `ZETTELFORGE_EXPLAIN_RPM` (default 60 calls/minute).

References: [Sigma spec](https://github.com/SigmaHQ/sigma-specification), [SigmaHQ rules](https://github.com/SigmaHQ/sigma), [CCCS YARA](https://github.com/CybercentreCanada/CCCS-Yara), [YARA docs](https://yara.readthedocs.io).

## Integrations

| Task | Example |
| --- | --- |
| Revisit a negative hunt when a new Sigma rule appears | [Compare the evidence and replay a decision](https://docs.threatrecall.ai/how-to/review-a-hunt/) |
| Review a decision from the local Hermes CLI | [Install and test the scoped command](integrations/hermes/README.md) |
| Return a source with a LangChain document | [Try the retriever with synthetic reports](https://docs.threatrecall.ai/how-to/integrate-with-langchain/) |
| Check edits and deletions with ODYSAFE-style source references | [Run a disposable SQLite check](examples/odysafe/README.md) |

### ATHF (Agentic Threat Hunting Framework)

Ingest completed [ATHF](https://github.com/Nebulock-Inc/agentic-threat-hunting-framework) hunts into ZettelForge memory. MITRE techniques and IOCs are extracted and linked in the knowledge graph.

```bash
python examples/athf_bridge.py /path/to/hunts/
# 12 hunt(s) parsed
# Ingested 12/12 hunts into ZettelForge
```

See [examples/athf_bridge.py](https://github.com/ThreatRecall/zettelforge/blob/v2.13.1/examples/athf_bridge.py).


## ThreatRecall (Hosted)

[ThreatRecall](https://threatrecall.ai) is the commercial distribution of ZettelForge with enterprise extensions enabled. It is offered as managed SaaS by default, with optional self-hosted on-prem and air-gapped deployments for classified environments. Enterprise add-ons:

- **TypeDB STIX 2.1 backend** -- schema-enforced ontology with inference rules
- **OpenCTI sync** -- bi-directional sync with your OpenCTI instance
- **Multi-tenant auth** -- OAuth/JWT with per-tenant data isolation
- **Sigma rule generation** -- detection rules from extracted IOCs (upcoming)

SaaS deploys in minutes with no infrastructure to maintain. Self-hosted ships as a deployable bundle for environments where outbound network egress is restricted or prohibited.

**[Join the waitlist](https://threatrecall.ai)** -- currently onboarding design partners.

## Configuration

| Variable | Default | Description |
|---|---|---|
| `AMEM_DATA_DIR` | `~/.amem` | Data directory |
| `ZETTELFORGE_BACKEND` | `sqlite` | SQLite community backend. TypeDB available via enterprise extension. |
| `ZETTELFORGE_LLM_PROVIDER` | `ollama` | `ollama` (default), `local` (`llama-cpp-python` or `onnxruntime-genai`), `litellm`, or `mock` |
| `ZETTELFORGE_CLOUD_MAX_TLP` | `TLP:AMBER` | Maximum TLP sensitivity allowed for `synthesize()` calls to cloud LLM providers (`TLP:AMBER+STRICT`/`TLP:RED` blocked fail-closed) |
| `ZETTELFORGE_ENRICHMENT_ENABLED` | `true` | Enable/disable background enrichment worker and startup replay of orphaned ledger jobs |
| `ZETTELFORGE_NEO4J_PATHFINDING` | `false` | Route `find_shortest_path()` to Neo4j (`pip install zettelforge[neo4j]`); storage stays SQLite |

See [config.default.yaml](https://github.com/ThreatRecall/zettelforge/blob/v2.13.1/config.default.yaml) and the [Configuration Reference](https://docs.threatrecall.ai/reference/configuration/) for all options.

## Contributing

See [CONTRIBUTING.md](https://github.com/ThreatRecall/zettelforge/blob/v2.13.1/CONTRIBUTING.md) for development setup.

## License

MIT -- See [LICENSE](https://github.com/ThreatRecall/zettelforge/blob/v2.13.1/LICENSE).

Built by **Patrick Roland** -- [LinkedIn](https://www.linkedin.com/in/patrickgroland/) | Director of SOC Services, Summit 7 Systems | Navy nuclear veteran | CISSP, CCP (CMMC 2.0 Professional)

## Support the Project

ZettelForge is MIT-licensed. Star the repo, open issues, and submit PRs — all contributions are welcome.

## Acknowledgments

- Inspired by [Zettelkasten](https://en.wikipedia.org/wiki/Zettelkasten) and [A-Mem](https://arxiv.org/abs/2602.10715) (NeurIPS 2025)
- Two-phase pipeline inspired by [Mem0](https://mem0.ai/research)
- STIX 2.1 schema informed by [typedb-cti](https://github.com/typedb-osi/typedb-cti)
- Benchmarked against [LOCOMO](https://snap-research.github.io/locomo/) (ACL 2024) and [CTIBench](https://arxiv.org/abs/2406.07599) (NeurIPS 2024)
- [LanceDB](https://lancedb.com) | [fastembed](https://github.com/qdrant/fastembed) | [Pydantic](https://pydantic.dev) | [TypeDB](https://typedb.com)

