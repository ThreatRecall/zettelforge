---
title: "MemoryManager API Reference"
description: "Full API reference for ZettelForge MemoryManager: remember(), recall(), synthesize(), reinforce_note(), refresh_memory_tiers(), replay_orphaned_enrichment_jobs(), flush(), entity extraction, knowledge graph queries, TLP 2.0 controls, and MemoryNote / DetectionMeta schemas."
diataxis_type: "reference"
audience: "Senior CTI Practitioner"
tags:
  - api
  - memory-manager
  - memorynote
  - schema
  - python
last_updated: "2026-12-02"
version: "2.9.0"
---

# MemoryManager API Reference

Module: `zettelforge.memory_manager`

```python
from zettelforge.memory_manager import MemoryManager, get_memory_manager
```

## Constructor

```python
class MemoryManager:
    def __init__(
        self,
        jsonl_path: Optional[str] = None,
        lance_path: Optional[str] = None
    ) -> None
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `jsonl_path` | `Optional[str]` | `None` | Optional path override for note storage. Defaults to SQLite under `~/.amem/` (override via `AMEM_DATA_DIR`). |
| `lance_path` | `Optional[str]` | `None` | Path to LanceDB directory. Falls back to `~/.amem/lance/`. |

Instantiates internal components: `MemoryStore`, `NoteConstructor`, `EntityIndexer`, `VectorRetriever`, `GovernanceValidator`, `AliasResolver`, and the background enrichment worker + SQLite ledger. When `enrichment.enabled` is true, startup also triggers `replay_orphaned_enrichment_jobs()` to recover any uncompleted jobs left behind by a prior crash.

---

## Write Methods

### `remember`

```python
def remember(
    self,
    content: str,
    source_type: str = "conversation",
    source_ref: str = "",
    domain: str = "general",
    evolve: bool = False,
    sync: bool = False,
    metadata: Metadata | None = None,
) -> tuple[MemoryNote, str]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `content` | `str` | *(required)* | Raw text to store as a memory note. |
| `source_type` | `str` | `"conversation"` | Origin type. Values: `conversation`, `task_output`, `ingestion`, `observation`, `mcp`, `report`. |
| `source_ref` | `str` | `""` | Source identifier (e.g., `subagent:task_id`, `conversation:session_id`). |
| `domain` | `str` | `"general"` | Memory domain. Values: `general`, `cti`, `incident`, `threat_intel`, `project`, `personal`, `research`. |
| `evolve` | `bool` | `False` | Enable memory evolution. When `True`, uses the two-phase Mem0-style pipeline: LLM extracts facts, compares each against existing notes, and decides ADD/UPDATE/DELETE/NOOP. Cannot be combined with `metadata=`. The MCP server and web API default to `evolve=True`. |
| `sync` | `bool` | `False` | When `False` (default), causal enrichment and LLM NER are deferred to a background worker and the call returns in ~45ms (fast path). When `True`, the call blocks until background enrichment completes. |
| `metadata` | `Metadata \| None` | `None` | Optional structured `Metadata` template (e.g. `Metadata(detection=DetectionMeta(...))` for Sigma/YARA ingestion, or `Metadata(tlp="TLP:AMBER")`). Deep-copied per note; unset `domain`/`tier` fall back to method arguments. Rejected if combined with `evolve=True`. |

**Returns:** `tuple[MemoryNote, str]` -- the note and status. Status is one of: `"created"` (direct store or ADD), `"updated"` (existing note superseded by refinement), `"corrected"` (existing note superseded by contradiction), `"noop"` (content already captured).

**Side effects:** Runs governance validation (GOV-011, AGE-127 prompt-injection guard, optional Presidio PII scan, SEC-011 MemSAD anomaly gate), non-mutating IOC refanging (`hxxp://`, `[.]`, `[@]`, `[:]`) and entity extraction (24 types: 18 regex CTI/IOC types including `sigma_rule`, `yara_rule`, `ipv6`, `cidr`, `asn`, plus 6 LLM NER conversational types) with alias resolution (106 bundled MITRE/MISP mappings + user overrides), RFC-008 salience scoring, SQLite FTS5 indexing (`notes_fts`), supersession check, and knowledge graph update (suppressing RFC1918/loopback/link-local/unspecified IP and CIDR hub nodes, tagging edge `tlp` and `note_id` provenance, and queuing background causal triple extraction and LLM NER in the crash-safe SQLite enrichment ledger).

**Raises:** `GovernanceViolationError` if governance validation fails, or `ValueError` if `metadata` is combined with `evolve=True`.

```python
mm = MemoryManager()

# Direct store (fast, no LLM evolution)
note, status = mm.remember(
    "APT28 deployed X-Agent via spearphishing targeting NATO members",
    source_type="report",
    source_ref="https://example.com/report-123",
    domain="cti"
)

# With evolution (LLM compares against existing notes)
note, status = mm.remember(
    "APT28 stopped using X-Agent, switched to HeadLace backdoor",
    domain="cti",
    evolve=True,  # X-Agent note gets superseded
)
# status == "updated" — old note marked superseded
```

### `remember_chunked`

```python
def remember_chunked(
    self,
    content: str,
    source_type: str = "conversation",
    source_ref: str = "",
    domain: str = "general",
    chunk_size: int = 800,
    sync: bool = False,
) -> list[MemoryNote]
```

Splits long content into chunks of up to `chunk_size` characters and stores each chunk via `remember()` with linked provenance. Useful for bulk ingestion without running the LLM two-phase extractor.

### `remember_with_extraction`

```python
def remember_with_extraction(
    self,
    content: str,
    source_type: str = "conversation",
    source_ref: str = "",
    domain: str = "general",
    context: str = "",
    min_importance: int = 3,
    max_facts: int = 5
) -> List[Tuple[Optional[MemoryNote], str]]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `content` | `str` | *(required)* | Raw text to process through the two-phase pipeline. |
| `source_type` | `str` | `"conversation"` | Origin type. |
| `source_ref` | `str` | `""` | Source identifier. |
| `domain` | `str` | `"general"` | Memory domain. |
| `context` | `str` | `""` | Rolling summary for disambiguation during extraction. |
| `min_importance` | `int` | `3` | Facts scored below this threshold are discarded. Range: 1--10. |
| `max_facts` | `int` | `5` | Maximum facts to extract per call. |

**Returns:** `List[Tuple[Optional[MemoryNote], str]]` -- list of `(note_or_None, status)` tuples. Status values: `"added"`, `"updated"`, `"corrected"`, `"noop"`.

**Pipeline:**
1. Phase 1 (Extraction): LLM distills content into scored candidate facts via `FactExtractor`.
2. Phase 2 (Update): Each fact is compared to existing notes; LLM decides `ADD`, `UPDATE`, `DELETE`, or `NOOP` via `MemoryUpdater`.

```python
results = mm.remember_with_extraction(
    content="New report: Volt Typhoon uses LOLBins to maintain persistence in US critical infrastructure.",
    domain="cti",
    min_importance=5,
    max_facts=3
)
for note, status in results:
    print(f"{status}: {note.id if note else 'skipped'}")
```

### `remember_report`

```python
def remember_report(
    self,
    content: str,
    source_url: str = "",
    published_date: str = "",
    domain: str = "cti",
    min_importance: int = 3,
    max_facts: int = 10,
    chunk_size: int = 3000
) -> List[Tuple[Optional[MemoryNote], str]]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `content` | `str` | *(required)* | Full report text. Chunked automatically if longer than `chunk_size`. |
| `source_url` | `str` | `""` | URL of the report source. |
| `published_date` | `str` | `""` | Publication date in ISO 8601 format. Injected as temporal context. |
| `domain` | `str` | `"cti"` | Memory domain. |
| `min_importance` | `int` | `3` | Importance threshold for extracted facts. |
| `max_facts` | `int` | `10` | Maximum facts per chunk. |
| `chunk_size` | `int` | `3000` | Maximum characters per chunk before splitting on sentence boundaries. |

**Returns:** `List[Tuple[Optional[MemoryNote], str]]` -- aggregated results across all chunks.

**Chunking:** Splits on sentence boundaries (`. `) when content exceeds `chunk_size`. Each chunk is processed independently through `remember_with_extraction`. Source refs are suffixed with `:chunk:N`.

```python
results = mm.remember_report(
    content=long_report_text,
    source_url="https://secureworks.com/research/volt-typhoon-2024",
    published_date="2024-12-15",
    domain="cti"
)
print(f"Extracted {len(results)} facts from report")
```

---

## Read Methods

### `recall`

```python
def recall(
    self,
    query: str,
    domain: str | None = None,
    k: int = 10,
    include_links: bool = True,
    exclude_superseded: bool = True,
    include_expired: bool = False,
    caller: str | None = None,
    actor: str | None = None,
    max_tlp: str | None = None,
) -> list[MemoryNote]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `query` | `str` | *(required)* | Natural language query. |
| `domain` | `str \| None` | `None` | Filter results to this domain. `None` searches all domains. |
| `k` | `int` | `10` | Maximum number of results to return. |
| `include_links` | `bool` | `True` | Expand results to include directly linked notes. |
| `exclude_superseded` | `bool` | `True` | Filter out notes that have been superseded by newer notes. |
| `include_expired` | `bool` | `False` | When `False` (default), filters out notes whose TTL (`is_expired()`) has elapsed. Note: this overrides note TTL only and does **not** traverse revoked or expired graph edges (use `traverse_graph(..., include_expired=True)` to inspect historical edges). |
| `caller` | `str \| None` | `None` | Optional caller identifier recorded in telemetry and OCSF audit events. |
| `actor` | `str \| None` | `None` | Backward-compatible alias for `caller` in telemetry attribution. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling (`TLP:CLEAR`, `TLP:GREEN`, `TLP:AMBER`, `TLP:AMBER+STRICT`, `TLP:RED`). Notes and traversed graph edges exceeding `max_tlp` are excluded (fail-closed). |

**Returns:** `list[MemoryNote]` -- ranked by 3-way blended score (vector similarity + graph proximity + SQLite FTS5 BM25 lexical score + RFC-008 salience/spacing/tier boosts + cross-encoder reranking). Notes in the `frozen` memory tier (`tier_frozen_multiplier == 0.0`) are excluded; durable CTI notes (`tier == "A"`, `persistence_semantics == "knowledge"`, CISA KEV, or Sigma/YARA detections) are capped at `cold` and never auto-freeze.

**Retrieval pipeline:**
1. AGE-127 prompt-injection guard validation.
2. Intent classification (keyword + LLM fallback).
3. Non-mutating IOC refanging, entity extraction, and alias resolution from query.
4. Vector retrieval via LanceDB (fallback: in-memory cosine similarity).
5. Graph retrieval via BFS from query entities (skipping high-fanout entities above `entity_max_fanout`, enforcing temporal edge validity and optional `max_tlp`).
6. Lexical BM25 retrieval via synchronized SQLite FTS5 (`notes_fts`) for exact CTI tokens (mutexes, registry paths, CLI flags, hashes). If vector retrieval times out (`governance.limits.recall_timeout_seconds`) or errors, `recall()` automatically degrades to local SQLite FTS5 lexical results.
7. 3-way normalized blended ranking with intent policy weights and RFC-008 salience, spacing strength, and lifecycle tier multipliers (filtering frozen notes).
8. Cross-encoder reranking (when `retrieval.rerank_enabled` is true).
9. Superseded, expired (note TTL), and above-`max_tlp` note filtering.
10. Access count increment on returned notes.

```python
notes = mm.recall("What tools does APT28 use?", domain="cti", k=5, max_tlp="TLP:AMBER")
for note in notes:
    print(f"{note.id}: {note.semantic.context}")
```

### `recall_entity`

```python
def recall_entity(
    self,
    entity_type: str,
    entity_value: str,
    k: int = 5,
    max_tlp: str | None = None,
) -> list[MemoryNote]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `entity_type` | `str` | *(required)* | Entity type (e.g., `cve`, `actor`, `intrusion_set`, `tool`, `campaign`, `attack_pattern`, `sigma_rule`, `yara_rule`, `ipv6`, `cidr`, `asn`). |
| `entity_value` | `str` | *(required)* | Entity value (case-insensitive lookup; alias-resolved). |
| `k` | `int` | `5` | Maximum results. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling. |

**Returns:** `list[MemoryNote]` -- notes indexed against this entity (filtered by `max_tlp` when provided).

### `recall_cve`

```python
def recall_cve(self, cve_id: str, k: int = 5) -> list[MemoryNote]
```

Convenience wrapper. Calls `recall_entity('cve', cve_id.upper(), k)`.

### `recall_actor`

```python
def recall_actor(
    self,
    actor_name: str,
    k: int = 5,
    max_tlp: str | None = None,
) -> list[MemoryNote]
```

Convenience wrapper. Alias-resolves and searches across `actor`, `threat_actor`, and `intrusion_set` buckets, honoring optional `max_tlp`.

### `recall_technique`

```python
def recall_technique(self, technique_id: str, k: int = 25) -> list[MemoryNote]
```

Convenience wrapper for MITRE ATT&CK technique lookup (e.g. `"T1059.001"`).

### `recall_tool`

```python
def recall_tool(self, tool_name: str, k: int = 5) -> list[MemoryNote]
```

Convenience wrapper. Calls `recall_entity('tool', tool_name.lower(), k)`.

### `get_context`

```python
def get_context(
    self,
    query: str,
    domain: str | None = None,
    k: int = 10,
    token_budget: int = 4000,
    max_tlp: str | None = None,
) -> str
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `query` | `str` | *(required)* | Natural language query. |
| `domain` | `str \| None` | `None` | Domain filter. |
| `k` | `int` | `10` | Maximum notes to retrieve. |
| `token_budget` | `int` | `4000` | Approximate token limit for output. Truncates at `token_budget * 4` characters. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling forwarded to `recall()`. |

**Returns:** `str` -- formatted Markdown context block for agent prompt injection. Returns `"No relevant memories found."` if no results.

**Output format:**
```
## Relevant Memories (N notes)

### [1] note_20240315_143022_abc1 (confidence: 0.95, 2024-03-15)
Context: One-sentence summary
Content: First 300 characters...
Related: note_id_1, note_id_2
```

---

## Graph Methods

### `get_entity_relationships`

```python
def get_entity_relationships(
    self,
    entity_type: str,
    entity_value: str,
    *,
    include_expired: bool = False,
    max_tlp: str | None = None,
) -> list[dict]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `entity_type` | `str` | *(required)* | Entity type (e.g., `actor`, `tool`, `cve`). |
| `entity_value` | `str` | *(required)* | Entity value. Alias-resolved before lookup. |
| `include_expired` | `bool` | `False` | When `False` (default), excludes edges that are `revoked`, expired (`valid_until < now`), or not yet active (`valid_from > now`). Set `True` for historical audit. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling filtering edges by their `tlp` property. |

**Returns:** `list[dict]` -- direct neighbors from the knowledge graph.

### `traverse_graph`

```python
def traverse_graph(
    self,
    start_type: str,
    start_value: str,
    max_depth: int = 2,
    *,
    include_expired: bool = False,
    max_tlp: str | None = None,
) -> list[dict]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `start_type` | `str` | *(required)* | Starting entity type. |
| `start_value` | `str` | *(required)* | Starting entity value. Alias-resolved before traversal. |
| `max_depth` | `int` | `2` | Maximum BFS hops. |
| `include_expired` | `bool` | `False` | When `False` (default), skips `revoked` and temporally out-of-window (`valid_from`/`valid_until`) edges. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling applied during traversal. |

**Returns:** `list[dict]` -- all reachable nodes within `max_depth` hops.

### `ingest_relationship`

```python
def ingest_relationship(
    self,
    from_type: str,
    from_value: str,
    to_type: str,
    to_value: str,
    relationship: str,
    properties: dict | None = None,
) -> None
```

Directly adds two alias-resolved entity nodes and a typed relationship edge (e.g. `uses`, `targets`, `detects`, `attributed_to`) to the knowledge graph with optional edge metadata in `properties` (including `valid_from`, `valid_until`, `revoked`, `tlp`, `note_id`).

### `provenance_chain`

```python
def provenance_chain(
    self,
    entity_type: str,
    entity_value: str,
    max_depth: int = 3,
    direction: str = "forward",
    *,
    include_expired: bool = False,
    max_tlp: str | None = None,
) -> list[dict]
```

Walks provenance/supersession edges from an entity up to `max_depth` hops (`direction` is `"forward"` or `"backward"`), enforcing temporal edge validity (`include_expired=False` by default) and optional `max_tlp`.

> [!TIP]
> For undirected shortest-path queries across entities (optionally accelerated by Neo4j via `ZETTELFORGE_NEO4J_PATHFINDING=true`), use `find_shortest_path()` from `zettelforge.knowledge_graph`. See [Configure Neo4j](../how-to/configure-neo4j.md).

---

## Synthesis Methods

### `synthesize`

```python
def synthesize(
    self,
    query: str,
    format: str = "direct_answer",
    k: int = 10,
    tier_filter: list[str] | None = None,
    caller: str | None = None,
    actor: str | None = None,
    max_tlp: str | None = None,
) -> dict[str, Any]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `query` | `str` | *(required)* | The question to answer. |
| `format` | `str` | `"direct_answer"` | Output format. Values: `direct_answer`, `synthesized_brief`, `timeline_analysis`, `relationship_map`. |
| `k` | `int` | `10` | Number of notes to retrieve for context. |
| `tier_filter` | `list[str] \| None` | `None` | Filter by epistemic tier. Values: `["A"]`, `["A", "B"]`, `["A", "B", "C"]`. `None` uses config default. |
| `caller` | `str \| None` | `None` | Optional caller identifier recorded in telemetry and OCSF audit events. |
| `actor` | `str \| None` | `None` | Backward-compatible alias for `caller`. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling for source notes retrieved for synthesis. |

**Returns:** `dict[str, Any]` -- synthesis result with keys for `synthesis`, `metadata` (including high-water-mark `metadata["tlp"]` across all source notes), and `sources`.

**Raises:** `TLPEgressViolationError` if a cloud LLM provider (primary or `llm.fallback`, e.g. `litellm`) is configured and any retrieved source note exceeds `governance.cloud_max_tlp` (default `TLP:AMBER`). Note: this fail-closed cloud egress guard runs in `synthesize()` specifically and does not gate synchronous LLM extraction/evolution (`remember(evolve=True)`, `remember_with_extraction()`, `remember_report()`) or background enrichment jobs — use `llm.provider: local` or `ollama` pointed at a trusted local/on-prem `llm.url` with no cloud fallback for strict zero-cloud-egress handling.

```python
result = mm.synthesize(
    "What do we know about APT28?",
    format="synthesized_brief",
    tier_filter=["A", "B"],
    max_tlp="TLP:AMBER",
)
print(result["metadata"]["tlp"], result["synthesis"]["summary"])
```

### `validate_synthesis`

```python
def validate_synthesis(self, response: dict) -> tuple[bool, list[str]]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `response` | `dict` | *(required)* | Synthesis response from `synthesize()`. |

**Returns:** `tuple[bool, list[str]]` -- `(is_valid, list_of_error_strings)`.

**Opt-in citation grounding (v2.9.0):** `synthesize()` does not automatically call `validate_synthesis()`. Call `validate_synthesis(result)` (or `SynthesisValidator().verify_citations(result, retrieved_note_ids=...)`) after `synthesize()` to verify confidence thresholds, source bounds, and strict citation grounding across both structured source lists and inline `[note_...]` prose citations.

### `check_synthesis_quality`

```python
def check_synthesis_quality(self, response: dict) -> dict
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `response` | `dict` | *(required)* | Synthesis response from `synthesize()`. |

**Returns:** `dict` -- quality metrics including `score` (0.0--1.0) and `grade`.

---

## Lifecycle, Salience & Utility Methods

### `reinforce_note` (RFC-008, v2.9.0)

```python
def reinforce_note(self, note_id: str) -> MemoryNote | None
```

Explicitly confirms/reinforces a retrieved note. Increments `metadata.reinforcement_counter`, updates `metadata.last_accessed`, recomputes `metadata.memory_tier` when `decay.enabled` is true, and persists the updated note to storage. Returns `None` if `note_id` does not exist.

### `refresh_memory_tiers` (RFC-008, v2.9.0)

```python
def refresh_memory_tiers(self) -> dict[str, int]
```

Recomputes and persists `metadata.memory_tier` (`hot`, `warm`, `cold`, `frozen`) across all stored notes using the active `DecayConfig` (capping durable CTI notes at `cold`). Returns the resulting tier counts `{"hot": ..., "warm": ..., "cold": ..., "frozen": ...}`.

### `replay_orphaned_enrichment_jobs` (v2.9.0)

```python
def replay_orphaned_enrichment_jobs(
    self,
    *,
    max_attempts: int = 3,
    batch_size: int = 200,
) -> dict[str, int]
```

Recovers abandoned `queued` / `running` background enrichment jobs from the SQLite `enrichment_jobs` ledger (e.g., after a process crash). Invoked automatically during `MemoryManager.__init__()` when `enrichment.enabled` is true, paging oldest-first in chunks of `batch_size` with durable `owner_id` atomic claiming so large backlogs and multi-worker restarts do not double-process jobs. Jobs that have reached `max_attempts` are marked `dead_lettered`, and jobs whose target note was deleted are marked `cancelled`.

**Returns:** `dict[str, int]` -- summary counters (`replayed`, `dead_lettered`, `cancelled`).

### `flush`

```python
def flush(self, timeout: float | None = None) -> bool
```

Blocks until queued, replayed-orphan, and currently in-flight background enrichment jobs complete (or until `timeout` seconds elapse). Returns `True` if drained cleanly, `False` on timeout. Ideal after bulk Sigma/YARA ingestion with `sync=False` or after startup crash recovery.

### `evolve_note`

```python
def evolve_note(self, note_id: str, sync: bool = False) -> dict | None
```

Triggers A-Mem neighbor evolution for an existing note (synchronously when `sync=True`, or via the background enrichment queue when `sync=False`).

### `get_stats`

```python
def get_stats(self) -> dict
```

**Returns:** `dict` with keys including `notes_created`, `retrievals`, `entity_index_hits`, `total_notes`, `entity_index`, `enrichment_ledger` (job counts by state: `queued`/`running`/`succeeded`/`failed`/`dead_lettered`/`cancelled`), and `enrichment_queue_depth`.

### `mark_note_superseded`

```python
def mark_note_superseded(
    self,
    note_id: str,
    superseded_by_id: str
) -> bool
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `note_id` | `str` | *(required)* | ID of the note to mark as superseded. |
| `superseded_by_id` | `str` | *(required)* | ID of the newer note that supersedes it. |

**Returns:** `bool` -- `True` if successful, `False` if either note ID is not found.

**Side effects:** Updates both notes' link fields, rewrites to store, and adds a `SUPERSEDES` temporal edge to the knowledge graph.

### `snapshot`

```python
def snapshot(self) -> str
```

**Returns:** `str` -- file path of the exported JSONL snapshot. Written to `~/.amem/snapshots/notes_YYYYMMDD_HHMMSS.jsonl`.

---

## Global Accessor

```python
def get_memory_manager() -> MemoryManager
```

Returns the singleton `MemoryManager` instance. Creates one with default paths on first call.

---

## MemoryNote Schema

Module: `zettelforge.note_schema`

```python
from zettelforge.note_schema import (
    MemoryNote,
    Metadata,
    DetectionMeta,
    VulnerabilityMeta,
    Tier,
)
```

`MemoryNote` is a Pydantic `BaseModel` with the following structure:

### Top-Level Fields

| Field | Type | Default | Description |
|:------|:-----|:--------|:------------|
| `id` | `str` | *(required)* | Format: `note_YYYYMMDD_HHMMSS_xxxx`. |
| `version` | `int` | `1` | Schema version, incremented on evolution. |
| `created_at` | `str` | *(required)* | ISO 8601 timestamp. |
| `updated_at` | `str` | *(required)* | ISO 8601 timestamp. |
| `evolved_from` | `str \| None` | `None` | ID of the note this was evolved from. |
| `evolved_by` | `list[str]` | `[]` | IDs of notes that evolved from this note. |
| `content` | `Content` | *(required)* | Raw content and source metadata. |
| `semantic` | `Semantic` | *(required)* | LLM-generated semantic enrichment. |
| `embedding` | `Embedding` | *(required)* | Embedding vector and metadata. |
| `links` | `Links` | `Links()` | Conceptual links to other notes. |
| `metadata` | `Metadata` | `Metadata()` | Lifecycle, epistemic, detection, vulnerability, and RFC-008 salience/spacing metadata. |

### Content

```python
class Content(BaseModel):
    raw: str
    source_type: str              # conversation | task_output | ingestion | observation
    source_ref: str               # subagent:task_id or conversation:session_id
    previous_raw: str | None = None  # Original content before evolution (for rollback)
```

### Semantic

```python
class Semantic(BaseModel):
    context: str                                      # One-sentence contextual summary
    keywords: list[str] = Field(default_factory=list, max_length=7)
    tags: list[str] = Field(default_factory=list, max_length=5)
    entities: list[str] = Field(default_factory=list) # Extracted entity strings
```

### Embedding

```python
class Embedding(BaseModel):
    model: str = "nomic-ai/nomic-embed-text-v1.5-Q"
    vector: list[float] = Field(default_factory=list)
    dimensions: int = 768
    input_hash: str = ""   # SHA256 of concatenated text fields
```

### Links

```python
class Links(BaseModel):
    related: list[str] = Field(default_factory=list)      # IDs of related notes
    superseded_by: str | None = None                      # ID of newer note that replaces this one
    supersedes: list[str] = Field(default_factory=list)   # IDs of older notes this one replaces
    causal_chain: list[str] = Field(default_factory=list) # Ordered list of causally linked note IDs
```

### VulnerabilityMeta & DetectionMeta

```python
class VulnerabilityMeta(BaseModel):
    cvss_v3_score: float | None = None
    cvss_v3_vector: str | None = None
    epss_score: float | None = None
    epss_percentile: float | None = None
    cisa_kev: bool = False

@pydantic_dataclass
class DetectionMeta:
    cccs_tier: str | None = None
    source_path: str | None = None
    mitre_att: list[str] = field(default_factory=list)
    category: str | None = None
    technique: str | None = None
    author: str | None = None
    fingerprint: str | None = None
    hash_of_sample: list[str] = field(default_factory=list)
    logsource: dict[str, str] = field(default_factory=dict)
    rule_level: str | None = None
    rule_status: str | None = None
    references: list[str] = field(default_factory=list)
    falsepositives: list[str] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
```

### Metadata

```python
class Tier(str):
    HOT = "hot"
    WARM = "warm"
    COLD = "cold"
    FROZEN = "frozen"

class Metadata(BaseModel):
    access_count: int = 0
    last_accessed: str | None = None
    evolution_count: int = 0
    confidence: float = 1.0
    ttl: int | None = None
    domain: str = "general"
    persistence_semantics: str = "memory"    # knowledge | memory | wisdom | intelligence
    ttl_anchor: str | None = None
    tier: str = "B"                          # Epistemic tier: A | B | C
    importance: int = 5                      # 1-10 scale
    tlp: str = ""                            # TLP:CLEAR | TLP:GREEN | TLP:AMBER | TLP:AMBER+STRICT | TLP:RED | ""
    stix_confidence: int = -1                # 0-100, -1 = unset
    vuln: VulnerabilityMeta | None = None
    detection: DetectionMeta | None = None
    # RFC-008: Salience, Spacing & Tiered Decay
    salience_score: float = 0.5              # 0.0-1.0
    salience_breakdown: dict = Field(default_factory=dict)
    last_salience_update: str | None = None
    reinforcement_counter: int = 0
    memory_tier: str = Tier.WARM             # hot | warm | cold | frozen
```

### Instance & Static Methods

| Method | Signature | Description |
|:-------|:----------|:------------|
| `increment_access` | `() -> None` | Increments `access_count`, sets `last_accessed` to now. |
| `increment_evolution` | `(evolved_by_note_id: str \| None = None) -> None` | Increments `evolution_count`, appends to `evolved_by`, caps confidence at 0.95. |
| `should_flag_for_review` | `() -> bool` | Returns `True` if `confidence < 0.5` or `evolution_count > 5`. |
| `is_expired` | `(ttl_days: dict[str, int] \| None = None) -> bool` | Evaluates persistence-semantics TTL (`knowledge=None`, `memory=30d`, `wisdom=90d`, `intelligence=7d`). |
| `infer_persistence` *(static)* | `(source_type: str, domain: str = "") -> str` | Infers `knowledge`, `wisdom`, `intelligence`, or `memory`. |

---

## LLM Quick Reference

`MemoryManager` is the primary agent interface for ZettelForge (v2.9.0).

**Write path:** `remember(content, ..., metadata=None)` stores a note with governance/prompt-injection/MemSAD checks, non-mutating IOC refanging (`hxxp://`, `[.]`, `[@]`, `[:]`), entity extraction (24 types: 18 regex CTI/IOC + 6 LLM NER), alias resolution (106 bundled MITRE/MISP mappings), Von Restorff salience scoring, SQLite FTS5 indexing, supersession checking, and knowledge graph update (suppressing non-routable IP/CIDR hubs and tagging edge TLP/note provenance). With `evolve=True`, runs the two-phase FactExtractor + MemoryUpdater pipeline (incompatible with `metadata=`). Background enrichment (causal triples, LLM NER, A-Mem evolution) is tracked in the crash-safe SQLite enrichment ledger; `replay_orphaned_enrichment_jobs()` recovers abandoned jobs on startup when `enrichment.enabled` is true; pass `sync=True` or call `flush()` to drain. `remember_chunked()`, `remember_with_extraction()`, and `remember_report()` handle chunked and two-phase bulk ingestion.

**Read & lifecycle path:** `recall(..., max_tlp=None)` validates the query against the AGE-127 prompt-injection guard, classifies intent (`FACTUAL`/`TEMPORAL`/`RELATIONAL`/`CAUSAL`/`EXPLORATORY`), runs `BlendedRetriever` (3-way normalized vector + graph + SQLite FTS5 BM25 fusion with local FTS5 fallback on vector timeout/error, RFC-008 salience, spacing strength, & HOT/WARM/COLD/FROZEN tier multipliers excluding frozen notes while capping durable CTI notes at `cold`), applies cross-encoder reranking, and filters superseded/expired/above-TLP notes. `recall_entity(..., max_tlp=None)`, `recall_cve()`, `recall_actor(..., max_tlp=None)`, `recall_technique()`, and `recall_tool()` provide fast entity-indexed lookups. `reinforce_note(note_id)` increments spacing-effect reinforcement and updates `memory_tier`; `refresh_memory_tiers()` recomputes tiers across the store. `get_context(..., max_tlp=None)` formats retrieved notes as Markdown for prompt injection.

**Graph path:** `get_entity_relationships()`, `traverse_graph()`, `ingest_relationship()`, and `provenance_chain()` expose knowledge-graph queries and writes enforcing temporal edge validity (`valid_from`/`valid_until`/`revoked`, override via `include_expired=True`) and optional `max_tlp`; `zettelforge.knowledge_graph.find_shortest_path()` provides undirected shortest-path search (optionally routed to Neo4j).

**Synthesis path:** `synthesize(..., max_tlp=None)` generates TLP-annotated RAG answers (`metadata["tlp"]`) in four formats (`direct_answer`, `synthesized_brief`, `timeline_analysis`, `relationship_map`), enforcing the fail-closed synthesis cloud-LLM egress guard (`TLPEgressViolationError` above `governance.cloud_max_tlp`). Opt in to strict citation grounding (structured sources + inline `[note_...]` citations) via `validate_synthesis()` and score responses with `check_synthesis_quality()`.

**MemoryNote schema:** Notes have five sub-models: `Content`, `Semantic`, `Embedding` (768-dim `nomic-ai/nomic-embed-text-v1.5-Q`), `Links`, and `Metadata` (including `VulnerabilityMeta`, `DetectionMeta`, TLP 2.0 `tlp`, epistemic `tier` A/B/C, and RFC-008 `salience_score`, `reinforcement_counter`, and `memory_tier`).

**Singleton & telemetry:** Call `get_memory_manager()` for the global instance and `get_stats()` for note counts, entity index counts, `enrichment_ledger` state breakdown, and `enrichment_queue_depth`.
