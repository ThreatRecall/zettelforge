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
last_updated: "2026-12-12"
version: "2.13.0"
---

# MemoryManager API Reference

This page covers **v2.13.0 source**. The published package is **v2.10.0**.
See the [qualification results and limitations](qualification.md).

## Reviewed decisions

Use `manager.decision_memory(tenant_id="example-team")` to open a
[DecisionMemory](decision-memory.md) journal next to the manager's notes.
`record_note_fact` uses the fact's source ID to look up a managed note and
store a reviewed excerpt. Keep that manager open for the lifetime of the
binding. Journal reads recheck the current note and access scope. The
[standalone example](../how-to/replay-a-decision.md) uses an external report.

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
    *,
    tlp: str | None = None,
    prefer_written: bool = False,
) -> tuple[MemoryNote | None, str]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `content` | `str` | *(required)* | Raw text to store as a memory note. |
| `source_type` | `str` | `"conversation"` | Origin type. Values: `conversation`, `task_output`, `ingestion`, `observation`, `mcp`, `report`. |
| `source_ref` | `str` | `""` | Source identifier (e.g., `subagent:task_id`, `conversation:session_id`). |
| `domain` | `str` | `"general"` | Memory domain. Values: `general`, `cti`, `incident`, `threat_intel`, `project`, `personal`, `research`. |
| `evolve` | `bool` | `False` | Enable memory evolution. When `True`, uses the two-phase Mem0-style pipeline: LLM extracts facts, compares each against existing notes, and decides ADD/UPDATE/DELETE/NOOP. Only the `tlp` field may be supplied in `metadata` with evolution enabled. The MCP server and web API default to `evolve=True`. |
| `sync` | `bool` | `False` | When `False` (default), causal enrichment and LLM NER are deferred to a background worker so the caller can continue after the synchronous write. When `True`, the call blocks until background enrichment completes. |
| `metadata` | `Metadata \| None` | `None` | Optional structured `Metadata` template (e.g. `Metadata(detection=DetectionMeta(...))` for Sigma/YARA ingestion, or `Metadata(tlp="TLP:AMBER")`). Use `evolve=False` for structured templates. |
| `tlp` | `str \| None` | `None` | Keyword-only source marking. The most restrictive marking from the content header, `tlp` and `metadata.tlp` wins. |
| `prefer_written` | `bool` | `False` | With evolution enabled, return the first fact that produced a note, even if earlier facts were unchanged. The web interface enables this option. |

Direct storage returns the note and `"created"`. With evolution enabled, the default is the first result from `remember_with_extraction()` when available. If every fact was unchanged, both modes return `(None, "noop")`. Check the returned status and whether a note is present before reading its ID.

New observations use the full UUID suffix in `note_YYYYMMDD_HHMMSS_<32 hex digits>`. SQLite retries a generated ID collision during insertion. Store IDs verbatim. Existing short IDs remain readable and citable. Allow space for longer IDs in downstream systems.

Writes apply governance checks, index entities and SQLite FTS5 text, check supersession and update the graph. The bundled Enterprise ATT&CK 20.1 vocabulary adds actor and software names and aliases. Matching skips ambiguous terms. A calendar mention describes text in a note and does not set an edge's validity window. Background causal extraction and LLM entity recognition use the enrichment ledger.

A governance failure raises `GovernanceViolationError`. Passing metadata fields beyond `tlp` with `evolve=True` raises `ValueError`.

```python
mm = MemoryManager()

# Direct store
note, status = mm.remember(
    "The report mentions APT28.",
    source_type="report",
    source_ref="https://example.com/report-123",
    domain="cti",
    tlp="TLP:AMBER",
)
print(status, note.id)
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
    *,
    tlp: str | None = None,
) -> list[MemoryNote]
```

Packs sentences toward a target of `chunk_size` characters. A longer sentence can form a larger chunk. Short inputs retain their original reference. For split reports, pass a distinct, nonempty `source_ref` so retrieval can group `#c0`, `#c1` and subsequent chunks under that report.

Each chunk inherits the source marking. The manager validates each note and commits it independently in SQLite. Vector indexing batches up to 32 passages. Earlier accepted chunks can remain in storage if a later one fails.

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
    max_facts: int = 5,
    *,
    tlp: str | None = None,
) -> list[tuple[MemoryNote | None, str]]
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
| `tlp` | `str \| None` | `None` | Source marking applied to extracted facts. |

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
    chunk_size: int = 3000,
    *,
    tlp: str | None = None,
) -> list[tuple[MemoryNote | None, str]]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `content` | `str` | *(required)* | Full report text. Chunked automatically if longer than `chunk_size`. |
| `source_url` | `str` | `""` | URL of the report source. |
| `published_date` | `str` | `""` | Publication date in ISO 8601 format. Injected as temporal context. |
| `domain` | `str` | `"cti"` | Memory domain. |
| `min_importance` | `int` | `3` | Importance threshold for extracted facts. |
| `max_facts` | `int` | `10` | Maximum facts per chunk. |
| `chunk_size` | `int` | `3000` | Target characters per chunk when splitting on sentence boundaries. |
| `tlp` | `str \| None` | `None` | Source marking combined with report headers before the split. |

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
| `include_expired` | `bool` | `False` | Set `True` for expired notes and historical graph edges, including revoked or out-of-window edges. Supersession and TLP filters still apply. |
| `caller` | `str \| None` | `None` | Optional caller identifier recorded in telemetry and OCSF audit events. |
| `actor` | `str \| None` | `None` | Backward-compatible alias for `caller` in telemetry attribution. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling (`TLP:CLEAR`, `TLP:GREEN`, `TLP:AMBER`, `TLP:AMBER+STRICT`, `TLP:RED`). Notes and traversed graph edges exceeding `max_tlp` are excluded (fail-closed). |

Returns at most `k` notes. The manager checks the requested domain, TLP ceiling, TTL and supersession before selecting results. It combines vector similarity, graph proximity and SQLite FTS5 lexical matches. Memory tiers with zero weight are excluded from blended ranking. An embedding outage leaves graph and lexical retrieval available. If the overall recall timeout expires, the manager tries filtered SQLite FTS5 alone.

For recognized ATT&CK IDs, `recall()` can also find reports that mention the technique by name. Use `recall_technique()` for a direct identifier lookup. See [retrieval policies](retrieval-policies.md) for scope, chunk selection and reranking.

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
    *,
    domain: str | None = None,
    include_expired: bool = False,
    exclude_superseded: bool = True,
) -> list[MemoryNote]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `entity_type` | `str` | *(required)* | Entity type (e.g., `cve`, `actor`, `intrusion_set`, `tool`, `campaign`, `attack_pattern`, `sigma_rule`, `yara_rule`, `ipv6`, `cidr`, `asn`). |
| `entity_value` | `str` | *(required)* | Entity value (case-insensitive lookup; alias-resolved). |
| `k` | `int` | `5` | Maximum results. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling. |
| `domain` | `str \| None` | `None` | Restrict matches to one domain. |
| `include_expired` | `bool` | `False` | Include notes past their TTL. |
| `exclude_superseded` | `bool` | `True` | Set to `False` to include earlier revisions. |

The last three arguments are keyword-only in v2.11.0 source. The manager resolves aliases, removes duplicate IDs and reads each note before counting it toward `k`. The convenience methods below use the current-note defaults. To inspect earlier revisions and expired notes together, call the general method directly.

```python
history = mm.recall_entity(
    "actor", "APT28", domain="cti", max_tlp="TLP:AMBER",
    include_expired=True, exclude_superseded=False,
)
```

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
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling for notes and linked results. |

Returns a Markdown context block from the vector retriever. This route omits expired and superseded notes, filters unsafe content, and shows related IDs only for notes included in the safe set. If no vector hits are available it returns `"No relevant memories found."`. If safety checks reject every hit it returns `"No relevant memories passed safety filtering."`. For hybrid fallback during an embedding outage, use `recall()`.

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

The three graph reads accept `at_time` as a Python `datetime` or ISO 8601 timestamp. SQLite checks edge validity and local source TTL at that instant, defaulting to now. The validity interval includes both endpoints. A later access cannot retroactively renew an expired note. An explicit cutoff excludes local notes created later or without a verifiable creation time.

| Read mode | Edge dates and revocation | Local source notes |
|---|---|---|
| Default | Active at the requested time | Exclude expired and superseded sources |
| `include_expired=True` without `at_time` | Include every interval and revoked edges | Permit expired and superseded sources |
| `include_expired=True` with `at_time` | Require an active edge at the cutoff | Permit expired and superseded sources created by the cutoff |

Current TLP restrictions apply in every mode. The cutoff cannot reconstruct past markings or supersession history. External IDs without local notes rely on the stored edge properties. Legacy edges without dates have no validity window. On ordinary reads a `SUPERSEDES` link can identify a predecessor without showing its content.

```python
edges = mm.get_entity_relationships(
    "actor", "APT28", at_time="2026-01-01T00:00:00Z", max_tlp="TLP:AMBER",
)
for edge in edges:
    print(edge["relationship"], edge["edge_type"], edge["note_id"])
```

In `cti` and `threat_intel`, supported affirmative statements can produce `asserted` edges such as `USES`, `TARGETS`, `EXPLOITS` and `ATTRIBUTED_TO`. For these text matches, inspect `edge_properties` on direct neighbors for `method="explicit_text"`, `evidence_start` and `evidence_end`. The rules cover a limited set of phrasings. Review the source before accepting a claim. `CO_MENTIONED_WITH` and `MENTIONED_IN` are discovery links only.

### `extract_relationships`

Import `extract_relationships` from `zettelforge` to preview a string without
writing a note. It returns a list of `RelationshipCandidate` objects. Each has
`from_type`, `from_value`, `relationship`, `to_type`, `to_value`, `method`,
`start` and `end`. The [review guide](../how-to/review-relationships.md)
explains the supported constructions, methods and limits.

When storing new CTI notes, the manager resolves aliases and prioritizes
exact source statements. For additional suggestions it stores
`edge_type="candidate"`. Check `method`, `source_sha256`, `evidence_start`
and `evidence_end` in `edge_properties`. The digest covers the full UTF-8
text of the source note. A range is a half-open Python character slice.
The manager never infers a validity interval from the sentence.

### `get_entity_relationships`

```python
def get_entity_relationships(
    self,
    entity_type: str,
    entity_value: str,
    *,
    include_expired: bool = False,
    max_tlp: str | None = None,
    at_time: datetime | str | None = None,
) -> list[dict]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `entity_type` | `str` | *(required)* | Entity type (e.g., `actor`, `tool`, `cve`). |
| `entity_value` | `str` | *(required)* | Entity value. Alias-resolved before lookup. |
| `include_expired` | `bool` | `False` | Permit historical sources. An explicit cutoff still constrains edge validity. |
| `max_tlp` | `str \| None` | `None` | TLP ceiling for edges and referenced local source notes. |
| `at_time` | `datetime \| str \| None` | `None` | Check edge validity and local source eligibility at this instant. |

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
    at_time: datetime | str | None = None,
) -> list[list[dict]]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `start_type` | `str` | *(required)* | Starting entity type. |
| `start_value` | `str` | *(required)* | Starting entity value. Alias-resolved before traversal. |
| `max_depth` | `int` | `2` | Maximum BFS hops. |
| `include_expired` | `bool` | `False` | Permit historical sources. An explicit cutoff still constrains edge validity. |
| `max_tlp` | `str \| None` | `None` | TLP ceiling applied during traversal. |
| `at_time` | `datetime \| str \| None` | `None` | Check edge validity and local source eligibility at this instant. |

Returns paths of edge steps with source and target fields, `relationship`, `note_id`, `edge_type` and selected `edge_properties`. Community caps `max_depth` at two hops.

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

Adds an asserted relationship between alias-resolved nodes. Supply a distinct `properties["note_id"]` for each independent source and include `tlp`, `valid_from`, `valid_until` or `revoked` where applicable. Replaying the same endpoints, relationship and source ID updates the existing claim. Omitting the source ID leaves parallel claims indistinguishable. The method writes to SQLite and the legacy graph without creating a note. The `candidate` edge type is reserved for extraction from managed notes.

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
    at_time: datetime | str | None = None,
) -> list[dict]
```

Walks causal edges from an entity up to `max_depth` hops (`direction` is `"forward"` or `"backward"`). The same cutoff, historical source and TLP rules apply in both directions.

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
    domain: str | None = None,
) -> dict[str, Any]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `query` | `str` | *(required)* | The question to answer. |
| `format` | `str` | `"direct_answer"` | Community uses `direct_answer`. Requests for `synthesized_brief`, `timeline_analysis` or `relationship_map` fall back to it without the enterprise extension. |
| `k` | `int` | `10` | Maximum notes to supply as evidence, capped at 10. |
| `tier_filter` | `list[str] \| None` | `None` | Allowed epistemic tiers. `None` accepts A, B and C. `[]` selects no evidence. |
| `caller` | `str \| None` | `None` | Optional caller identifier recorded in telemetry and OCSF audit events. |
| `actor` | `str \| None` | `None` | Backward-compatible alias for `caller`. |
| `max_tlp` | `str \| None` | `None` | Optional TLP 2.0 sensitivity ceiling for source notes retrieved for synthesis. |
| `domain` | `str \| None` | `None` | Restrict both entity and hybrid retrieval to one domain. |

Synthesis starts with entity matches and fills remaining slots from hybrid recall. It excludes expired and superseded notes, applies the requested filters and shares the context budget across distinct notes. The budget estimates four characters per token (`synthesis.max_context_tokens`, default 3,000). With no usable evidence the generator skips model generation and returns a fallback answer.

The result contains `query`, `format`, `synthesis`, `metadata`, `sources` and `citation_verification`. The highest query or selected source marking is in `metadata["tlp"]`. A remote provider or fallback can trigger `TLPEgressViolationError` above `governance.cloud_max_tlp` (default `TLP:AMBER`).

```python
result = mm.synthesize(
    "What do we know about APT28?", domain="cti",
    tier_filter=["A", "B"], max_tlp="TLP:AMBER",
)
print(result["format"], result["metadata"]["tlp"])
print(result["citation_verification"]["status"])
for source in result["sources"]:
    print(source["note_id"], source["source_ref"], source["quote"])
```

Each source includes `domain`, `created_at`, `tier`, `tlp` and a verbatim `quote` of up to 500 characters from the supplied passage. In the stored version of that note, `note.content.raw[quote_start:quote_end]` reproduces the quote. These are zero-based Python character offsets with an exclusive end, local to the chunk for chunked notes. `relevance_score` reflects note confidence capped at 1.0.

### `validate_synthesis`

```python
def validate_synthesis(
    self,
    response: dict,
    *,
    retrieved_note_ids: set[str] | list[str] | None = None,
) -> tuple[bool, list[str]]
```

During generation the manager records IDs supplied in context before asking the model for an answer. Its `citation_verification` report includes `status`, `scope`, `cited_ids`, `unknown_ids` and `claim_support`.

| Status | Meaning |
|---|---|
| `verified` | At least one citation was found and all checked IDs belong to the independent retrieval set. |
| `invalid` | A cited ID or a source ID failed the membership check. |
| `uncited` | The answer supplied no recognized citations. |
| `unverified` | Only the response's own source list was available for comparison and cited IDs match it. |

The scope is `retrieved_note_ids` for independent checks or `response_sources` for a consistency check alone. **Claim support remains `unverified`** even if every ID matches. A real note can contradict the answer.

For separate validation, pass the IDs independently recorded for that generation with `mm.validate_synthesis(response, retrieved_note_ids=recorded_ids)`. This returns `(is_valid, errors)` after checking confidence when supplied, source counts, structured citations and inline `[note_...]` citations. Calling it without the independent set fails strict validation. Never reconstruct that set from the response or a later search.

### `check_synthesis_quality`

```python
def check_synthesis_quality(self, response: dict) -> dict
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `response` | `dict` | *(required)* | Synthesis response from `synthesize()`. |

Returns a dictionary with `score` (0.0–1.0), `components` and `quality`. This heuristic combines confidence, source count and response completeness. Claim support requires evidence review.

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
| `id` | `str` | *(required)* | Opaque note ID. New generated IDs use `note_YYYYMMDD_HHMMSS_<32 hex digits>`. Short legacy IDs remain valid. |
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

`MemoryManager` is the primary Python interface for ZettelForge.

- Use `remember(..., tlp=...)` to store a marked observation. Preserve its complete ID. Call `flush()` to drain background work.
- Use `recall(..., domain=..., max_tlp=...)` for ranked hybrid results or `recall_entity()` for a direct lookup. Both exclude expired and superseded notes by default.
- Use `get_entity_relationships(..., at_time=...)` or `traverse_graph()` for time-filtered edges. Check provenance and distinguish explicit statements from co-mentions.
- Use `synthesize(..., domain=..., max_tlp=...)` for an answer with source excerpts. Check `citation_verification` and review claims against the evidence. Independent revalidation requires the original retrieval IDs.

**MemoryNote schema:** Notes have five sub-models: `Content`, `Semantic`, `Embedding` (768-dim `nomic-ai/nomic-embed-text-v1.5-Q`), `Links`, and `Metadata` (including `VulnerabilityMeta`, `DetectionMeta`, TLP 2.0 `tlp`, epistemic `tier` A/B/C, and RFC-008 `salience_score`, `reinforcement_counter`, and `memory_tier`).

**Singleton & telemetry:** Call `get_memory_manager()` for the global instance and `get_stats()` for note counts, entity index counts, `enrichment_ledger` state breakdown, and `enrichment_queue_depth`.
