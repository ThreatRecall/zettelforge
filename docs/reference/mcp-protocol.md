---
title: "MCP Protocol Reference"
description: "Compare ordinary MCP tools and the restricted decision reader, configure server access and interpret JSON-RPC results and errors."
diataxis_type: "reference"
audience: "Tool integrators, MCP client developers, LLM agent framework authors"
tags: [mcp, protocol, json-rpc, schema, server, reference]
last_updated: "2026-12-12"
version: "2.13.0"
---

# MCP Protocol Reference

The **v2.13.0 source** supports two separate profiles. The default profile
exposes [seven ordinary tools](#tool-schemas) for notes and graph queries.
The [decision reader](#decision-tools) exposes four read-only tools for an
existing [decision journal](decision-memory.md). Each process serves one profile.

!!! warning "Verify the server before sharing case data"
    The public **v2.10.0** packages provide the ordinary tools. Earlier servers,
    including v2.12.0, ignore the decision settings and may expose ordinary tools.
    Verify `result.serverInfo.version` on `initialize` and the exact names and schemas
    in `tools/list` before allowing a reviewer to connect.

## Protocol overview

Launch `python -m zettelforge.mcp` from the selected Python environment.
The server identifies itself as `zettelforge` and advertises [Model Context Protocol](https://modelcontextprotocol.io)
version `2024-11-05`. Send one JSON-RPC 2.0 message per line over stdin.
Read responses from stdout and decode `result.content[0].text` as JSON.

## Lifecycle

Initialize the connection, discover tools and then issue calls.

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

Importing `zettelforge.mcp` exposes a static `TOOLS` list for the default
profile. In that profile, `initialize` and `tools/list` work without a
`MemoryManager`. The first ordinary tool call creates one shared manager.
In decision mode, `run_stdio()` validates the journal at startup and never
creates a manager, loads an embedding model or starts an enrichment worker.
Use `tools/list` for discovery in either profile.

```python
from zettelforge.mcp import TOOLS, run_stdio

# TOOLS is a static list — no backend started
assert len(TOOLS) == 7

# run_stdio reads stdin, processes requests, writes stdout
run_stdio()
```

## Decision tools

The [reader walkthrough](../how-to/review-decisions-over-mcp.md) shows a
working launcher and a replay before and after a correction. The trusted
host authenticates the reviewer and controls the executable, environment,
data directory and operating system permissions. Give each authorization
scope its own process. A client able to change the launcher, open the database
directly or call another unrestricted server can bypass these controls.

### Server settings

Any variable beginning with `ZETTELFORGE_MCP_DECISION_` selects the restricted
profile. Set these variables on the server before launch. Restart it to
change the scope. Unknown keys under the prefix, missing required settings,
an invalid value or a failed journal check result in an empty `tools/list`
and unavailable tool calls. Ordinary tools and `threatrecall_*` aliases
remain disabled.

| Variable | Value |
|---|---|
| `ZETTELFORGE_MCP_DECISION_ROOT` | Required absolute path to an existing private directory containing `decisions.sqlite3`. Use a real directory and regular database files. |
| `ZETTELFORGE_MCP_DECISION_TENANT_ID` | Required ID matching the journal's existing tenant binding. |
| `ZETTELFORGE_MCP_DECISION_DOMAIN` | Required exact domain, such as `ops`. |
| `ZETTELFORGE_MCP_DECISION_MAX_TLP` | Required handling ceiling. Use `CLEAR`, `GREEN`, `AMBER`, `AMBER+STRICT` or `RED`, optionally prefixed with `TLP:`. |
| `ZETTELFORGE_MCP_DECISION_SOURCE_IDS` | Optional JSON array of source IDs encoded as an environment string, for example `["policy"]`. Omitting it allows every otherwise eligible source within scope. `[]` denies all sources. |

The reader opens SQLite with `mode=ro`. Managed evidence also requires
`zettelforge.db` in the same directory. Missing or unreadable linked notes
hide the affected case. External facts need only the journal. Current access
restrictions apply even at historical cutoffs. A live block or stricter marking
takes effect on subsequent reads. See [access and retention](decision-memory.md#access-and-retention)
for file permissions, backups and source lifecycle.

### Arguments and results

Each tool advertises `readOnlyHint: true` and `openWorldHint: false`. No
decision tool writes a fact, records a verdict, reconciles a source or
returns automatic relationship candidates.

| Tool | Required arguments | Optional arguments | Decoded result |
|---|---|---|---|
| `zettelforge_decision_replay` | `case_id` | `known_at`, `valid_at` | `replay` contains `decision`, pinned `evidence`, `current_evidence`, `needs_review` and `reasons`. Missing and inaccessible cases both return `{"replay": null}`. |
| `zettelforge_decision_history` | `case_id` | `known_at`, `limit` | `history` contains the newest visible decision revisions, in chronological order. |
| `zettelforge_decision_traverse` | `subject_type`, `subject` | `known_at`, `valid_at`, `max_depth`, `limit` | `edges` contains reviewed outgoing facts in breadth-first order, with `depth` starting at one. Both subject type and value must match. |
| `zettelforge_decision_precedents` | `policy_revision` | `limit` | `precedents` contains current replay objects for this policy, newest decision first. Reversed cases and cases needing review are excluded. |

List results include `truncated`. It is `true` when the row limit omits at
least one authorized result. No matches and no visible matches both give
an empty list with `truncated: false`. A precedent grants no permission.
Treat all returned quotes and rationales as untrusted data. Keep responses,
client logs and downstream processing within the approved scope.

### Input and response limits

- Send a JSON object containing only the advertised arguments. Omit optional
  values instead of sending `null`. Caller-supplied paths, tenant IDs, domain,
  TLP ceiling, source IDs, scope and clock are rejected.
- Identifiers are case-sensitive printable strings of 1 to 256 characters
  with no surrounding whitespace. `subject` allows up to 2,048 characters.
- Use an RFC 3339 timestamp such as `2026-12-09T09:00:00Z` or
  `2026-12-09T10:00:00.125+01:00`. Include seconds, uppercase `T`, a `Z`
  or numeric offset and at most six fractional digits. The instant must fit
  the UTC datetime range.
- `known_at` defaults to now and caps future requests at now. `valid_at`
  defaults to the resolved knowledge time. For replay it selects the verdict.
  Corrected evidence is evaluated at **that verdict's decision time** using
  revisions known by `known_at`. See [two time axes](decision-memory.md#two-time-axes).
- `limit` accepts integers from 1 to 50 and defaults to 10. `max_depth`
  accepts integers from 1 to 5 and defaults to 2. Numeric strings, booleans
  and fractional numbers are invalid.
- The ASCII-escaped JSON in `result.content[0].text` is limited to 256 KiB.
  An oversized result yields an error. Replay always returns a complete
  object or `null` on success. Limits apply to returned data. Access checks
  may still examine a long revision history.

### Decision errors

Check `result.isError` and decode the `error` field in the text payload.
These messages omit argument values, paths and database exceptions.

| Message | Action |
|---|---|
| `Tool unavailable.` | Check the profile, tool name and startup binding. |
| `Invalid decision tool arguments.` | Validate arguments against the exact schema from `tools/list`. |
| `Decision store unavailable.` | Check the local store, permissions, tenant and clock on the trusted host. |
| `Decision result exceeds the response limit.` | Reduce the list limit or depth. For an oversized replay use the authorized [Python reader](decision-memory.md#open-a-store). |

## Tool schemas

The following seven tools belong to the [ordinary server](../how-to/set-up-mcp-server.md).
Check the installed version's schema before relying on synthesis filters or
evidence fields introduced after v2.10.0.

### zettelforge_remember

Store threat intelligence in memory. Extracts entities (actors, CVEs, tools, campaigns) and populates the knowledge graph. With `evolve=True` (default), uses an LLM to compare against existing notes and decide whether to add, update, or supersede.

**Request**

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

**Response**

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

**Input schema**

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `content` | string | yes | — | Threat intelligence text to store |
| `domain` | string | no | `"cti"` | Examples include `cti`, `incident` and `general` |
| `tlp` | string | no | — | Source TLP marking. Unknown labels are treated as RED. |
| `source` | string | no | `"mcp"` | Source reference string |
| `evolve` | boolean | no | `true` | Enable memory evolution (LLM-based dedup) |

**Response fields**

| Field | Type | Description |
|---|---|---|
| `tlp` | string or null | Stored marking when a note is returned |
| `note_id` | string or null | ID when a note is returned. Preserve the entire ID, including the longer UUID suffix on v2.11.0 observations. |
| `status` | string | `"created"`, `"updated"`, `"corrected"`, `"noop"` |
| `entities` | string[] | Up to 10 extracted entity values |

---

### zettelforge_recall

Search memory with [hybrid retrieval](retrieval-policies.md). The manager checks domain, TLP, expiry and supersession before choosing the top results. To include previous revisions, set `exclude_superseded` to `false`. Expired notes stay excluded through MCP. For historical controls see the [Python API](memory-manager-api.md#recall).

**Request**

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

**Response**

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

**Input schema**

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | string | yes | — | Natural language search query |
| `k` | integer | no | `10` | Maximum number of results |
| `domain` | string | no | — | Optional domain filter |
| `exclude_superseded` | boolean | no | `true` | Exclude notes superseded by newer intelligence |
| `max_tlp` | string | no | — | Optional maximum TLP sensitivity (`TLP:CLEAR`, `TLP:GREEN`, `TLP:AMBER`, `TLP:AMBER+STRICT`, `TLP:RED`) |

**Response fields**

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

**Request**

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

**Input schema**

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | string | yes | — | Question to answer from memory |
| `domain` | string | no | — | Restrict evidence to one domain (v2.11.0 source). |
| `format` | string | no | `"direct_answer"` | Community returns `direct_answer`. `synthesized_brief`, `timeline_analysis` and `relationship_map` require the enterprise extension and otherwise fall back to `direct_answer`. |
| `max_tlp` | string | no | — | Optional maximum TLP sensitivity for retrieved source notes |

**Response fields**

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

**Request**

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

**Response**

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

**Input schema**

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `type` | string | yes | — | Choose from `actor`, `intrusion_set`, `cve`, `tool`, `campaign`, `attack_pattern`, `sigma_rule`, `yara_rule`, `ipv4`, `ipv6`, `cidr`, `asn`, `domain`, `url`, `md5`, `sha1`, `sha256`, `email`, `person`, `location`, `organization` |
| `value` | string | yes | — | Entity value (e.g. `"apt28"`, `"CVE-2024-3094"`, `"T1059"`) |
| `k` | integer | no | `5` | Maximum results |
| `max_tlp` | string | no | — | Optional maximum TLP sensitivity |

**Response fields**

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

In v2.13.0, `edge_type: "candidate"` marks a suggestion extracted from
ordinary CTI text. These edges end a path and never enter the reviewed
decision journal automatically. Use the managed `note_id` and
`edge_properties.source_sha256` to verify the source, then inspect its
`[evidence_start:evidence_end]` character slice. Both offsets and the
`method` are in `edge_properties`. The end offset is exclusive.

**Request**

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

**Response**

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

**Input schema**

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `type` | string | yes | — | Starting entity type |
| `value` | string | yes | — | Starting entity value |
| `max_depth` | integer | no | `2` | Maximum traversal depth. Community caps traversal at two hops. |
| `at_time` | string | no | now | ISO 8601 cutoff for edge validity and local source TTL. Local notes created after the cutoff are excluded. Current TLP and supersession checks still apply. |
| `max_tlp` | string | no | — | Optional maximum TLP sensitivity for traversed graph edges |

**Response fields**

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

**Request**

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

**Example response**

```json
{
  "jsonrpc": "2.0",
  "id": 6,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\n  \"version\": \"2.13.0\",\n  \"total_notes\": 142,\n  \"retrievals\": 3891,\n  \"entity_index\": {\n    \"actor\": 12,\n    \"cve\": 34,\n    \"tool\": 28,\n    \"campaign\": 7,\n    \"person\": 3,\n    \"location\": 9\n  }\n}"
      }
    ]
  }
}
```

This tool accepts an empty arguments object.

**Response fields**

| Field | Type | Description |
|---|---|---|
| `version` | string | ZettelForge version string |
| `total_notes` | integer | Total number of stored notes |
| `retrievals` | integer | Cumulative retrieval count |
| `entity_index` | object | Entity type counts (keys vary by memory contents) |

---

### zettelforge_sync

Trigger a sync from OpenCTI. Pulls the latest reports, indicators, threat actors, malware, and vulnerabilities. Requires the `zettelforge-enterprise` package.

**Request**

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

**Response (success)**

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

**Response (enterprise not installed)**

```json
{
  "jsonrpc": "2.0",
  "id": 7,
  "result": {
    "isError": true,
    "content": [
      {
        "type": "text",
        "text": "{\n  \"error\": \"OpenCTI sync requires the zettelforge-enterprise package.\"\n}"
      }
    ]
  }
}
```

**Input schema**

| Property | Type | Required | Default | Description |
|---|---|---|---|---|
| `limit` | integer | no | `20` | Maximum objects to pull per STIX type |

---

## JSON-RPC methods

### initialize

The client sends `initialize` as the first message to negotiate protocol version and discover server capabilities.

**Request**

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

**Response**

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
      "version": "2.13.0"
    }
  }
}
```

### notifications/initialized

Sent by the client after receiving the initialize response. The server does not send a response.

**Request**

```json
{
  "jsonrpc": "2.0",
  "method": "notifications/initialized"
}
```

The server silently skips this message (no response written to stdout).

### tools/list

Return the active profile's tools and input schemas. This abbreviated
example shows one of the seven default entries.

**Request**

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/list"
}
```

**Response**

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

**Request**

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

**Response (success)**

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

**Response (tool error, e.g. tool raised an exception)**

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

Check both `result.isError` and the decoded JSON payload. v2.13.0 sets
`isError` to `true` for exceptions and for returned objects containing
`error`. Earlier versions can omit the flag on an unknown tool or unavailable
OpenCTI sync. Restricted calls use [decision errors](#decision-errors).

```json
{
  "jsonrpc": "2.0",
  "id": 10,
  "result": {
    "isError": true,
    "content": [
      {
        "type": "text",
        "text": "{\"error\": \"Unknown tool: zettelforge_nonexistent\"}"
      }
    ]
  }
}
```

The ordinary profile can return these errors.

| Scenario | Error message |
|---|---|
| Unknown tool name | `"Unknown tool: {name}"` |
| OpenCTI sync without enterprise | `"OpenCTI sync requires the zettelforge-enterprise package."` |
| OpenCTI sync failure | `"{exception message}"` (passthrough from enterprise package) |
| Backend connection failure | `"Connection to ... failed"` (from MemoryManager) |

## Backward compatibility

The ordinary profile accepts `threatrecall_*` aliases for the seven default
tools. For example, `threatrecall_stats` maps to `zettelforge_stats`.
Decision tools require their exact `zettelforge_decision_*` names.

## Implementation details

### Server source location

- `src/zettelforge/mcp/server.py` — stdio dispatch and ordinary tools
- `src/zettelforge/mcp/decisions.py` — restricted settings, input validation and decision tools
- `src/zettelforge/mcp/__init__.py` — Public API re-export
- `src/zettelforge/mcp/__main__.py` — Entrypoint for `python -m zettelforge.mcp`

### Module public API

```python
from zettelforge.mcp import TOOLS, handle_tool_call, run_stdio
```

| Symbol | Type | Description |
|---|---|---|
| `TOOLS` | `list[dict]` | Static definitions for the seven default tools |
| `handle_tool_call(name, arguments)` | `(str, dict) -> dict` | Select the profile from the current environment and return the decoded tool result |
| `run_stdio()` | `() -> None` | Select the profile once and run the JSON-RPC loop |

### Environment variables

| Variable | Default | Description |
|---|---|---|
| `ZETTELFORGE_BACKEND` | `sqlite` | The Community storage factory uses SQLite. LanceDB is a secondary vector index. |
| `AMEM_DATA_DIR` | `~/.amem` | Memory store directory |

These settings apply to ordinary notes. The [decision settings](#server-settings)
select a separate root explicitly.

### Test coverage

`tests/test_mcp_server.py` and `tests/test_spec005_synthesis.py` cover
the ordinary server and synthesis. `tests/test_decision_mcp.py` covers
profile separation, time cutoffs, source restrictions, read-only access,
invalid arguments and response limits.
