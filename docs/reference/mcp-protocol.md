---
title: "MCP Protocol Reference"
description: "Complete reference for the ZettelForge MCP server: tool schemas, JSON-RPC 2.0 protocol details, request/response examples, error codes, and the lazy-singleton lifecycle."
diataxis_type: "reference"
audience: "Tool integrators, MCP client developers, LLM agent framework authors"
tags: [mcp, protocol, json-rpc, schema, server, reference]
last_updated: "2026-12-11"
version: "2.12.0"
---

# MCP Protocol Reference

This page describes **v2.12.0 source**. [Decision memory](decision-memory.md) is available to Python applications only. The seven MCP tools continue to use the ordinary note store and knowledge graph. The published **v2.10.0** release exposes the same seven tool names. Check `result.serverInfo.version` in the `initialize` response and the schema returned by `tools/list` before relying on the new synthesis domain filter or evidence fields.

Launch the server with `python -m zettelforge.mcp` from the environment containing your chosen version. The client sends one JSON-RPC message per line. Tool results contain JSON encoded as a string in `result.content[0].text`.
The ZettelForge MCP server implements the [Model Context Protocol](https://modelcontextprotocol.io) specification (protocol version `2024-11-05`) over stdio transport using JSON-RPC 2.0.

## Protocol overview

- **Transport**: stdio (stdin for requests, stdout for responses)
- **Protocol**: JSON-RPC 2.0
- **MCP version**: `2024-11-05`
- **Server name**: `zettelforge`
- **Lazy initialization**: `MemoryManager` is instantiated on first tool call, not on import

## Lifecycle

The MCP lifecycle has three phases:

```
client                          server
  |                               |
  |--- initialize --------------->|  Phase 1: Initialization
  |<-- initialize result ---------|
  |--- notifications/initialized->|  (no response)
  |                               |
  |--- tools/list --------------->|  Phase 2: Tool discovery
  |<-- tools list ----------------|
  |                               |
  |--- tools/call --------------->|  Phase 3: Tool execution
  |<-- tool result ---------------|
  |                               |
  |--- tools/call --------------->|
  |<-- tool result ---------------|
```

### Lazy singleton contract

- Importing `zettelforge.mcp` (or `zettelforge.mcp.server`) does **not** instantiate `MemoryManager`.
- The `initialize` and `tools/list` methods work without touching the backend.
- `MemoryManager` is created on the first `tools/call` that reaches `handle_tool_call()`.
- This makes tool introspection side-effect-free for clients that only need the tool list.

```python
from zettelforge.mcp import TOOLS, run_stdio

# TOOLS is a static list — no backend started
assert len(TOOLS) == 7

# run_stdio reads stdin, processes requests, writes stdout
run_stdio()
```

## Tool schemas

### zettelforge_remember

Store threat intelligence in memory. Extracts entities (actors, CVEs, tools, campaigns) and populates the knowledge graph. With `evolve=True` (default), uses an LLM to compare against existing notes and decide whether to add, update, or supersede.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/call",
  "params": {
    "name": "zettelforge_remember",
    "arguments": {
      "content": "The report mentions APT28.",
      "domain": "cti",
      "source": "report-2026-001",
      "tlp": "TLP:AMBER",
      "evolve": false
    }
  }
}
```

**Response**:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\n  \"note_id\": \"note_20261211_152502_271f32a406b044739545d077ce54a3de\",\n  \"status\": \"created\",\n  \"tlp\": \"TLP:AMBER\",\n  \"entities\": [\n    \"apt28\"\n  ]\n}"
      }
    ]
  }
}
```

**Input schema**:

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `content` | string | yes | — | Threat intelligence text to store |
| `domain` | string | no | `"cti"` | Domain: `cti`, `incident`, `general` |
| `tlp` | string | no | — | Source TLP marking. Unknown labels are treated as RED. |
| `source` | string | no | `"mcp"` | Source reference string |
| `evolve` | boolean | no | `true` | Enable memory evolution (LLM-based dedup) |

**Response fields**:

| Field | Type | Description |
|---|---|---|
| `tlp` | string or null | Stored marking when a note is returned |
| `note_id` | string or null | ID when a note is returned. Preserve the entire ID, including the longer UUID suffix on v2.11.0 observations. |
| `status` | string | `"created"`, `"updated"`, `"corrected"`, `"noop"` |
| `entities` | string[] | Up to 10 extracted entity values |

---

### zettelforge_recall

Search memory with [hybrid retrieval](retrieval-policies.md). The manager checks domain, TLP, expiry and supersession before choosing the top results. To include previous revisions, set `exclude_superseded` to `false`. Expired notes stay excluded through MCP. For historical controls see the [Python API](memory-manager-api.md#recall).

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/call",
  "params": {
    "name": "zettelforge_recall",
    "arguments": {
      "query": "What tools does APT28 use?",
      "k": 10,
      "domain": "cti",
      "exclude_superseded": true
    }
  }
}
```

**Response**:

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\n  \"results\": [\n    {\n      \"id\": \"note-123\",\n      \"content\": \"APT28 deployed Cobalt Strike beacons against NATO-aligned government networks in Q1 2026...\",\n      \"context\": \"actor:apt28 | tool:cobalt strike\",\n      \"entities\": [\"apt28\", \"cobalt strike\"],\n      \"tier\": \"A\",\n      \"confidence\": 0.92,\n      \"source_ref\": \"report-2026-001\",\n      \"created_at\": \"2026-03-15T12:00:00\",\n      \"tlp\": \"TLP:AMBER\",\n      \"memory_tier\": \"hot\",\n      \"salience_score\": 0.84,\n      \"superseded_by\": null\n    }\n  ],\n  \"count\": 1,\n  \"latency_ms\": 42\n}"
      }
    ]
  }
}
```

**Input schema**:

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | string | yes | — | Natural language search query |
| `k` | integer | no | `10` | Maximum number of results |
| `domain` | string | no | — | Optional domain filter |
| `exclude_superseded` | boolean | no | `true` | Exclude notes superseded by newer intelligence |
| `max_tlp` | string | no | — | Optional maximum TLP sensitivity (`TLP:CLEAR`, `TLP:GREEN`, `TLP:AMBER`, `TLP:AMBER+STRICT`, `TLP:RED`) |

**Response fields**:

| Field | Type | Description |
|---|---|---|
| `results` | object[] | Ranked search results |
| `results[].id` | string | Note ID |
| `results[].content` | string | First 500 characters of note content |
| `results[].context` | string | Semantic context string |
| `results[].entities` | string[] | Up to 10 extracted entities |
| `results[].tier` | string | Epistemic tier (`A`, `B`, `C`) |
| `results[].confidence` | number | Confidence score (0.0 to 1.0) |
| `results[].source_ref` | string | Provenance reference from ingestion/MCP |
| `results[].created_at` | string | UTC ISO 8601 creation timestamp |
| `results[].tlp` | string | Traffic Light Protocol marking (e.g., `TLP:CLEAR`, `TLP:AMBER`) |
| `results[].memory_tier` | string | RFC-008 lifecycle tier (`hot`, `warm`, `cold`, `frozen`) |
| `results[].salience_score` | number | RFC-008 salience score (0.0 to 1.0) |
| `results[].superseded_by` | string or null | Superseding note ID if superseded, otherwise `null` |
| `count` | integer | Number of results returned |
| `latency_ms` | integer | Query latency in milliseconds |

---

### zettelforge_synthesize

Generate an answer from up to ten current notes. The server includes the source excerpts and an ID check. The answer can still misstate what a cited note says.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "tools/call",
  "params": {
    "name": "zettelforge_synthesize",
    "arguments": {
      "query": "Which group does the report mention?",
      "domain": "cti",
      "max_tlp": "TLP:AMBER",
      "format": "direct_answer"
    }
  }
}
```

**Decoded response**

This example cites a stored note with a legacy ID. Parse `result.content[0].text` to obtain this object.

```json
{
  "synthesis": {
    "answer": "The report mentions APT28. [note_20260315_120000_ab12]",
    "confidence": 0.8,
    "sources": [
      "note_20260315_120000_ab12"
    ]
  },
  "sources_count": 1,
  "sources": [
    {
      "note_id": "note_20260315_120000_ab12",
      "source_ref": "report-2026-001",
      "domain": "cti",
      "created_at": "2026-03-15T12:00:00",
      "relevance_score": 0.9,
      "quote": "The report mentions APT28.",
      "quote_start": 0,
      "quote_end": 26,
      "tier": "A",
      "tlp": "TLP:AMBER"
    }
  ],
  "citation_verification": {
    "status": "verified",
    "unknown_ids": [],
    "cited_ids": [
      "note_20260315_120000_ab12"
    ]
  },
  "citation_scope": "retrieved_note_ids",
  "claim_support": "unverified",
  "tlp": "TLP:AMBER"
}
```

**Input schema**:

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | string | yes | — | Question to answer from memory |
| `domain` | string | no | — | Restrict evidence to one domain (v2.11.0 source). |
| `format` | string | no | `"direct_answer"` | Community returns `direct_answer`. `synthesized_brief`, `timeline_analysis` and `relationship_map` require the enterprise extension and otherwise fall back to `direct_answer`. |
| `max_tlp` | string | no | — | Optional maximum TLP sensitivity for retrieved source notes |

**Response fields**:

| Field | Type | Description |
|---|---|---|
| `synthesis` | object | The generated answer (shape varies by format) |
| `sources` | object[] | Evidence supplied to the model, including `note_id`, `source_ref`, `created_at`, `domain`, `tier`, `tlp` and `relevance_score` (note confidence) |
| `sources[].quote` | string | Verbatim text of up to 500 characters drawn from the passage supplied for the note |
| `sources[].quote_start`, `sources[].quote_end` | integer | Zero-based Python character offsets in the stored note or chunk, with an exclusive end |
| `citation_verification` | object | Contains `cited_ids`, `unknown_ids` and `status`. The server checks the cited IDs against the context it supplied. |
| `citation_scope` | string | `retrieved_note_ids` for the producer's ID check |
| `claim_support` | string | `unverified`. Review the cited source to assess whether it supports the answer. |
| `sources_count` | integer | Number of memory notes used as sources |
| `tlp` | string | Highest TLP marking across the query and selected source notes |

Treat `verified` as ID membership only. `invalid` means one or more IDs failed the check, while `uncited` means no recognized citation was found. The server takes no client-supplied verification set. With no usable evidence, Community skips generation and returns a fallback answer with zero confidence. See [Python validation](memory-manager-api.md#validate_synthesis) for separate checks on saved responses.

---

### zettelforge_entity

Look up current notes by entity. The server resolves `actor` and `intrusion_set` aliases through `MemoryManager.recall_actor()` and applies the TLP ceiling before counting matches toward `k`. Use the [Python entity API](memory-manager-api.md#recall_entity) for domain or history controls.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "method": "tools/call",
  "params": {
    "name": "zettelforge_entity",
    "arguments": {
      "type": "cve",
      "value": "CVE-2024-3094",
      "k": 5
    }
  }
}
```

**Response**:

```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\n  \"results\": [\n    {\n      \"id\": \"note-456\",\n      \"content\": \"CVE-2024-3094 is a critical backdoor in xz-utils discovered in March 2024...\",\n      \"tier\": \"A\",\n      \"source_ref\": \"nvd-2024\",\n      \"created_at\": \"2026-03-29T00:00:00\",\n      \"tlp\": \"TLP:CLEAR\",\n      \"memory_tier\": \"hot\"\n    }\n  ],\n  \"count\": 1\n}"
      }
    ]
  }
}
```

**Input schema**:

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `type` | string | yes | — | Entity type: `actor`, `intrusion_set`, `cve`, `tool`, `campaign`, `attack_pattern`, `sigma_rule`, `yara_rule`, `ipv4`, `ipv6`, `cidr`, `asn`, `domain`, `url`, `md5`, `sha1`, `sha256`, `email`, `person`, `location`, `organization` |
| `value` | string | yes | — | Entity value (e.g. `"apt28"`, `"CVE-2024-3094"`, `"T1059"`) |
| `k` | integer | no | `5` | Maximum results |
| `max_tlp` | string | no | — | Optional maximum TLP sensitivity |

**Response fields**:

| Field | Type | Description |
|---|---|---|
| `results` | object[] | Notes referencing this entity |
| `results[].id` | string | Note ID |
| `results[].content` | string | First 300 characters of note content |
| `results[].tier` | string | Epistemic tier (`A`, `B`, `C`) |
| `results[].source_ref` | string | Provenance reference |
| `results[].created_at` | string | UTC ISO 8601 creation timestamp |
| `results[].tlp` | string | Traffic Light Protocol marking |
| `results[].memory_tier` | string | RFC-008 lifecycle tier (`hot`, `warm`, `cold`, `frozen`) |
| `count` | integer | Number of results |

---

### zettelforge_graph

Traverse the graph starting from an entity. Inspect `edge_type` and `note_id` on each step. Multiple sources can assert the same relationship. `MENTIONED_IN` and `CO_MENTIONED_WITH` are discovery links and establish no attribution.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 5,
  "method": "tools/call",
  "params": {
    "name": "zettelforge_graph",
    "arguments": {
      "type": "actor",
      "value": "apt28",
      "max_depth": 2,
      "at_time": "2026-04-01T00:00:00Z",
      "max_tlp": "TLP:AMBER"
    }
  }
}
```

**Response**:

```json
{
  "jsonrpc": "2.0",
  "id": 5,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\n  \"paths\": [\n    [\n      {\n        \"from\": \"apt28\",\n        \"rel\": \"MENTIONED_IN\",\n        \"to\": \"note_20260315_120000_ab12\",\n        \"note_id\": \"note_20260315_120000_ab12\",\n        \"edge_type\": \"heuristic\",\n        \"edge_properties\": {\n          \"tlp\": \"TLP:AMBER\"\n        }\n      }\n    ]\n  ],\n  \"count\": 1\n}"
      }
    ]
  }
}
```

**Input schema**:

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `type` | string | yes | — | Starting entity type |
| `value` | string | yes | — | Starting entity value |
| `max_depth` | integer | no | `2` | Maximum traversal depth. Community caps traversal at two hops. |
| `at_time` | string | no | now | ISO 8601 cutoff for edge validity and local source TTL. Local notes created after the cutoff are excluded. Current TLP and supersession checks still apply. |
| `max_tlp` | string | no | — | Optional maximum TLP sensitivity for traversed graph edges |

**Response fields**:

| Field | Type | Description |
|---|---|---|
| `paths` | object[][] | Up to 20 graph traversal paths |
| `paths[][].from` | string | Source entity value |
| `paths[][].rel` | string | Relationship type |
| `paths[][].to` | string | Target entity value |
| `paths[][].note_id` | string | Source note ID when known |
| `paths[][].edge_type` | string | Edge classification |
| `paths[][].edge_properties` | object | Stored provenance, markings and temporal fields when supplied |
| `count` | integer | Total paths found before truncation to 20 |

MCP excludes revoked edges. For historical source controls, use the [Python graph methods](memory-manager-api.md#graph-methods). An explicit cutoff still requires edges to be active at that instant.

---

### zettelforge_stats

Return memory system statistics including version, total note count, retrieval count, and entity index breakdown.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 6,
  "method": "tools/call",
  "params": {
    "name": "zettelforge_stats",
    "arguments": {}
  }
}
```

**Abbreviated response**

Only one entry is shown. The server returns all seven tools.

```json
{
  "jsonrpc": "2.0",
  "id": 6,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\n  \"version\": \"2.12.0\",\n  \"total_notes\": 142,\n  \"retrievals\": 3891,\n  \"entity_index\": {\n    \"actor\": 12,\n    \"cve\": 34,\n    \"tool\": 28,\n    \"campaign\": 7,\n    \"person\": 3,\n    \"location\": 9\n  }\n}"
      }
    ]
  }
}
```

**Input schema**: No required or optional parameters.

**Response fields**:

| Field | Type | Description |
|---|---|---|
| `version` | string | ZettelForge version string |
| `total_notes` | integer | Total number of stored notes |
| `retrievals` | integer | Cumulative retrieval count |
| `entity_index` | object | Entity type counts (keys vary by memory contents) |

---

### zettelforge_sync

Trigger a sync from OpenCTI. Pulls the latest reports, indicators, threat actors, malware, and vulnerabilities. Requires the `zettelforge-enterprise` package.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 7,
  "method": "tools/call",
  "params": {
    "name": "zettelforge_sync",
    "arguments": {
      "limit": 20
    }
  }
}
```

**Response (success)**:

```json
{
  "jsonrpc": "2.0",
  "id": 7,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\n  \"synced\": {\n    \"reports\": 5,\n    \"indicators\": 20,\n    \"threat_actors\": 3,\n    \"malware\": 8,\n    \"vulnerabilities\": 4\n  },\n  \"errors\": []\n}"
      }
    ]
  }
}
```

**Response (enterprise not installed)**:

```json
{
  "jsonrpc": "2.0",
  "id": 7,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\n  \"error\": \"OpenCTI sync requires the zettelforge-enterprise package.\"\n}"
      }
    ]
  }
}
```

**Input schema**:

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `limit` | integer | no | `20` | Maximum objects to pull per STIX type |

---

## JSON-RPC methods

### initialize

The client sends `initialize` as the first message to negotiate protocol version and discover server capabilities.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 0,
  "method": "initialize",
  "params": {
    "protocolVersion": "2024-11-05",
    "capabilities": {},
    "clientInfo": {
      "name": "my-client",
      "version": "1.0.0"
    }
  }
}
```

**Response**:

```json
{
  "jsonrpc": "2.0",
  "id": 0,
  "result": {
    "protocolVersion": "2024-11-05",
    "capabilities": {
      "tools": {
        "listChanged": false
      }
    },
    "serverInfo": {
      "name": "zettelforge",
      "version": "2.12.0"
    }
  }
}
```

### notifications/initialized

Sent by the client after receiving the initialize response. The server does not send a response.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "method": "notifications/initialized"
}
```

The server silently skips this message (no response written to stdout).

### tools/list

Return the full list of available tools with their input schemas.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/list"
}
```

**Response**:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "tools": [
      {
        "name": "zettelforge_stats",
        "description": "Get ZettelForge memory system statistics: total notes, entity counts, retrieval count.",
        "inputSchema": {"type": "object", "properties": {}}
      }
    ]
  }
}
```

### tools/call

Execute a named tool with the provided arguments.

**Request**:

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/call",
  "params": {
    "name": "zettelforge_recall",
    "arguments": {
      "query": "APT28",
      "k": 5
    }
  }
}
```

**Response (success)**:

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\"results\": [], \"count\": 0, \"latency_ms\": 8}"
      }
    ]
  }
}
```

**Response (tool error, e.g. tool raised an exception)**:

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\"error\": \"Connection to TypeDB failed\"}"
      }
    ],
    "isError": true
  }
}
```

## Error codes

### JSON-RPC standard error codes

The stdio server returns `-32601` for an unknown method. It skips malformed JSON lines. Clients should validate request objects and tool arguments against the advertised schemas before sending them.

### Method-not-found response example

```json
{
  "jsonrpc": "2.0",
  "id": 9,
  "error": {
    "code": -32601,
    "message": "Unknown method: does/not/exist"
  }
}
```

### Tool-level errors

Check both `result.isError` and the decoded JSON payload. An exception raised by the handler sets `isError` to `true`. An unknown tool or unavailable OpenCTI sync returns a payload with `error` and can omit `isError`.

```json
{
  "jsonrpc": "2.0",
  "id": 10,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\"error\": \"Unknown tool: zettelforge_nonexistent\"}"
      }
    ]
  }
}
```

Tool-level error scenarios:

| Scenario | Error message |
|---|---|
| Unknown tool name | `"Unknown tool: {name}"` |
| OpenCTI sync without enterprise | `"OpenCTI sync requires the zettelforge-enterprise package."` |
| OpenCTI sync failure | `"{exception message}"` (passthrough from enterprise package) |
| Backend connection failure | `"Connection to ... failed"` (from MemoryManager) |

## Backward compatibility

Tool names prefixed with `threatrecall_` (e.g. `threatrecall_stats`, `threatrecall_remember`) are transparently rewritten to `zettelforge_*` before dispatch. The server applies this rewrite:

```python
if name.startswith("threatrecall_"):
    name = name.replace("threatrecall_", "zettelforge_", 1)
```

This ensures existing agent workflows and configurations that reference the old naming continue to work without changes.

## Implementation details

### Server source location

The MCP server is implemented entirely in:

- `src/zettelforge/mcp/server.py` — Core logic: `TOOLS`, `handle_tool_call()`, `run_stdio()`, `get_mm()`
- `src/zettelforge/mcp/__init__.py` — Public API re-export
- `src/zettelforge/mcp/__main__.py` — Entrypoint for `python -m zettelforge.mcp`

### Module public API

```python
from zettelforge.mcp import TOOLS, handle_tool_call, run_stdio
```

| Symbol | Type | Description |
|---|---|---|
| `TOOLS` | `list[dict]` | Static tool definitions (7 tools) with input schemas |
| `handle_tool_call(name, arguments)` | `(str, dict) -> dict` | Route tool name and args to MemoryManager methods |
| `run_stdio()` | `() -> None` | Start the stdio-based JSON-RPC loop |

### Environment variables

| Variable | Default | Description |
|---|---|---|
| `ZETTELFORGE_BACKEND` | `sqlite` | The Community storage factory uses SQLite. LanceDB is a secondary vector index. |
| `AMEM_DATA_DIR` | `~/.amem` | Memory store directory |

The backend environment variable is set automatically to `sqlite` if no other value is provided, ensuring the server works out of the box without configuration.

### Test coverage

Tests in `tests/test_mcp_server.py` and `tests/test_spec005_synthesis.py` cover MCP behavior.

- Synthesis domain filtering, source offsets and citation scope
- Lazy singleton contract (import does not instantiate MemoryManager)
- `initialize` handshake response structure
- `tools/list` returns all 7 tools with valid schemas
- Unknown method returns JSON-RPC error code `-32601`
- `notifications/initialized` produces no response
- `threatrecall_*` backward-compatible name rewriting
