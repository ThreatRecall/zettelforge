---
title: "Web API Reference"
description: "Authentication, requests, responses and status codes for the ZettelForge web interface."
diataxis_type: "reference"
audience: "Developer / Integrator"
tags: [reference, api, rest, endpoints, web-ui]
last_updated: "2026-12-14"
version: "2.13.0"
---

# Web API Reference

The [web interface](../how-to/use-web-interface.md) runs at `http://127.0.0.1:8088` by default.

---

## Authentication

The `/api/` routes below and `GET /config` use the same access checks.
The app shell at `GET /` and static assets load without a key.

Set `ZETTELFORGE_WEB_API_KEY` before starting the server. Every client,
including local browsers, must provide it in `X-API-Key` or
`Authorization: Bearer <key>`. Missing or invalid credentials return HTTP 401.
Without a configured key, the CLI refuses to start and an independently
hosted ASGI app returns HTTP 503 on protected routes. Use HTTPS for network
access and forward the authentication header through any reverse proxy.

```bash
curl -H "X-API-Key: $ZETTELFORGE_WEB_API_KEY" http://127.0.0.1:8088/api/health
```

The default limit for these protected routes is 60 requests per minute shared by all clients using the configured key. Set `ZETTELFORGE_WEB_RATE_LIMIT_PER_MINUTE` to adjust it.

---

## Memory and edition

### `POST /api/recall`

Blended vector, graph and SQLite FTS5 lexical retrieval. Results include
earlier versions. Check `superseded` before using a result as current evidence.
Each result includes a preview of up to 500 characters and up to 10 entities.
A `truncated` value of `true` means more text is available in the original note.

**Request**

```json
{"query": "What tools does APT28 use?", "k": 10, "domain": "cti"}
```

**Response**

```json
{
  "query": "What tools does APT28 use?",
  "results": [
    {
      "id": "zf-03f1a2b4",
      "content": "The report mentions APT28 and Cobalt Strike.",
      "truncated": false,
      "source_ref": "report-42",
      "tlp": "TLP:GREEN",
      "superseded": false,
      "domain": "cti",
      "tier": "B",
      "confidence": 0.84,
      "created_at": "2026-04-12T15:47:00Z",
      "entities": ["APT28", "Cobalt Strike"],
      "context": "Tools mentioned in report 42."
    }
  ],
  "count": 1,
  "latency_ms": 47
}
```

### `POST /api/remember`

Store a single note. The optional `source_ref` accepts up to 500 characters.
If auto-evolution writes multiple facts, the response identifies the first
note written, skipping unchanged facts. If all facts are unchanged, the
response includes `"status": "noop"`,
`"note_id": null` and an empty `entities` array.

**Request**

```json
{"content": "The report mentions APT28 and Cobalt Strike.", "domain": "cti", "source_type": "manual", "source_ref": "report-42", "evolve": true}
```

**Response**

```json
{"note_id": "zf-abc123", "status": "created", "entities": ["APT28", "Cobalt Strike"], "latency_ms": 45}
```

### `POST /api/synthesize`

Generate an answer using retrieved notes.

**Request**

```json
{"query": "What do we know about APT28?", "format": "synthesized_brief", "k": 10}
```

The response reports the `format` used. Community falls back to
`direct_answer` for `synthesized_brief`, `timeline_analysis` and `relationship_map`.
The top-level `sources` list contains the retrieved passages and their offsets.
Use `citation_verification` to check ID membership independently of the
generated `synthesis`. Claim support still requires review. The top-level
`tlp` reports the highest marking across the query and retrieved notes.

**Example response excerpt**

```json
{
  "format": "direct_answer",
  "synthesis": {"answer": "Report 42 mentions APT28.", "confidence": 0.84, "sources": ["zf-03f1a2b4"]},
  "sources": [
    {
      "note_id": "zf-03f1a2b4",
      "source_ref": "report-42",
      "quote": "The report mentions APT28 and Cobalt Strike.",
      "quote_start": 0,
      "quote_end": 44
    }
  ],
  "sources_count": 1,
  "citation_verification": {
    "status": "verified",
    "scope": "retrieved_note_ids",
    "claim_support": "unverified",
    "cited_ids": ["zf-03f1a2b4"],
    "unknown_ids": []
  },
  "tlp": "TLP:GREEN",
  "latency_ms": 1240
}
```

### `GET /api/stats`

Memory counts and entity index statistics grouped by type.

**Response**

```json
{
  "version": "2.13.0",
  "edition": "community",
  "edition_name": "ZettelForge",
  "total_notes": 4060,
  "notes_created": 4060,
  "retrievals": 1247,
  "entity_index": {
    "actor": {"unique_entities": 12, "total_mappings": 41},
    "cve": {"unique_entities": 35, "total_mappings": 90}
  }
}
```

### `GET /api/edition`

Returns `version`, `edition`, `edition_name` and a `features` object.
Check the `format` in a synthesis response to see which format the server used.

### `GET /api/version`

Returns `version`, `edition` and the default memory store's note count as `notes`.

### `POST /api/sync`

OpenCTI sync (Enterprise only). Returns `501` in Community edition.

---

## Health and configuration

### `GET /api/health`

Reports provider settings, uptime, graph size and the enrichment queue.
`queue_status` is `idle` at zero depth and `active` at positive depth.
If the queue is unavailable, the depth is `null` and the status is `unknown`.

**Response**

```json
{
  "status": "ok",
  "version": "2.13.0",
  "edition": "community",
  "edition_name": "ZettelForge",
  "storage_backend": "sqlite",
  "embedding_provider": "fastembed",
  "embedding_model": "nomic-ai/nomic-embed-text-v1.5-Q",
  "llm_provider": "ollama",
  "llm_model": "qwen3.5:9b",
  "llm_local_backend": "llama-cpp-python",
  "enrichment_queue_depth": 0,
  "queue_status": "idle",
  "governance_enabled": true,
  "pii_enabled": false,
  "uptime_seconds": 3600.5,
  "data_dir": "~/.amem",
  "graph_node_count": 47,
  "graph_edge_count": 89
}
```

### `GET /api/config`

Returns the running configuration as JSON. The server masks values under the
exact keys `api_key`, `password`, `token` and `license_key` as `"***"`,
ignoring case. Review other fields before sharing the response.

**Example excerpt**

```json
{
  "storage": {"data_dir": "~/.amem"},
  "backend": "sqlite",
  "embedding": {"provider": "fastembed", "model": "nomic-ai/nomic-embed-text-v1.5-Q", "dimensions": 768},
  "llm": {"provider": "ollama", "api_key": "***", "local_backend": "llama-cpp-python"},
  "governance": {"enabled": true, "pii": {"enabled": false}}
}
```

### `GET /api/config/meta`

Returns `restart_required_fields`, a sorted array of dotted setting paths used by the editor.

### `PUT /api/config`

Send nested JSON or dotted paths to update the running configuration.
Changes last for the current process. Set persistent values in the
[configuration file or environment](configuration.md) before restarting.

**Request**

```json
{"retrieval.default_k": 5, "synthesis": {"tier_filter": ["A", "C"]}}
```

**Response**

```json
{
  "applied": ["retrieval.default_k", "synthesis.tier_filter"],
  "pending_restart": [],
  "message": "Config updated in-memory."
}
```

The server lists fields requiring a restart in `pending_restart`. A change to `backend` alone produces this response.

```json
{
  "applied": [],
  "pending_restart": ["backend"],
  "message": "Config updated in-memory. Some changes require a restart."
}
```

## Graph and entities

### `GET /api/graph/nodes`

Returns nodes from the web graph. In Community, this is the separate
JSONL graph. The dashboard link count uses the same graph. New SQLite
notes can appear in `/api/entities` while this graph is empty.

**Response**

```json
{
  "nodes": [
    {
      "id": "apt28",
      "label": "APT28",
      "type": "actor",
      "tier": "B",
      "aliases": ["Fancy Bear", "Sofacy", "STRONTIUM"],
      "confidence": 0.85,
      "created_at": "2026-04-10"
    }
  ],
  "count": 1
}
```

### `GET /api/graph/edges`

Returns edges from the same web graph. The payload omits review status,
source bindings and evidence spans. Use the [relationship review guide](../how-to/review-relationships.md)
to inspect SQLite candidates.

**Response**

```json
{
  "edges": [
    {
      "id": "edge-001",
      "source": "apt28",
      "target": "cobalt_strike",
      "relationship": "uses",
      "created_at": "2026-04-10"
    }
  ],
  "count": 1
}
```

### `GET /api/entities`

Returns one page of the current memory index. `note_count` and `connected_count`
both count associated notes. The index returns empty `aliases` and `null`
confidence. Use the graph endpoint for any recorded aliases.

**Query parameters**

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `offset` | int | 0 | Pagination offset |
| `limit` | int | 50 | Page size from 1 to 500 |
| `type` | str | -- | Exact entity type, such as `actor` or `cve` |
| `tier` | str | -- | Sets the returned tier label, defaulting to `b`. All matching rows are included regardless of tier. |
| `q` | str | -- | Case-insensitive substring of the indexed name |

**Response**

```json
{
  "entities": [
    {
      "id": "actor:apt28",
      "name": "apt28",
      "type": "actor",
      "entity_type": "actor",
      "entity_value": "apt28",
      "tier": "b",
      "confidence": null,
      "aliases": [],
      "note_count": 3,
      "connected_count": 3
    }
  ],
  "total": 1,
  "offset": 0,
  "limit": 50
}
```

## History and ingestion

### `GET /api/history`

Recent activity from telemetry JSONL files, starting with the newest entries.

**Query parameters**

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `limit` | int | 100 | Number of entries from 1 to 500 |
| `days` | int | 5 | Server calendar days including today, from 1 to 30 |

The response is an array of events. Timestamps use Unix seconds. Query text
is limited to 200 characters, or 500 with debug logging. The `intent` field
appears on debug recall events. Feedback events can omit `query`.

**Example response**

```json
[
  {
    "query_id": "a1b2c3d4",
    "actor": null,
    "caller": null,
    "query": "What tools does APT28 use?",
    "event_type": "recall",
    "timestamp": 1745612345.67,
    "result_count": 3,
    "duration_ms": 47
  }
]
```

### `POST /api/ingest`

Process 1 to 100 notes. Each item accepts an optional `source_ref` up to 500 characters.
Results follow input order. The `succeeded` count includes items processed
without a change (`noop`). Check each item's status to identify actual writes.

**Request**

```json
{
  "items": [
    {"content": "APT28 used X-Agent.", "source_type": "report", "source_ref": "report-42", "domain": "cti", "evolve": false},
    {"content": "Lazarus targeted defense contractors.", "source_type": "report", "domain": "cti", "evolve": false}
  ]
}
```

**Response**

```json
{
  "total": 2,
  "succeeded": 2,
  "failed": 0,
  "results": [
    {"note_id": "zf-abc123", "status": "created", "entities": ["APT28", "X-Agent"], "success": true, "error": null},
    {"note_id": "zf-def456", "status": "created", "entities": ["Lazarus"], "success": true, "error": null}
  ]
}
```

The server acquires a write slot per item. The default concurrency is two,
configured with `ZETTELFORGE_WEB_WRITE_CONCURRENCY`. An item returns
`skipped` if capacity is exhausted or `error` if processing fails. Both
count toward `failed` even when the HTTP response is `200`.

## Telemetry, storage and logs

### `GET /api/telemetry`

Aggregated telemetry summary from today's data.

**Response**

```json
{
  "total_queries": 142,
  "queries_today": 142,
  "recall_count": 114,
  "synthesis_count": 28,
  "syntheses_today": 28,
  "avg_latency_ms": 47,
  "p50_ms": 35,
  "p95_ms": 210,
  "top_intents": {"factual": 40, "temporal": 31, "causal": 24, "relational": 14, "exploratory": 5}
}
```

The server counts only recorded intent labels. When today's telemetry file
is absent, all numeric fields are zero and `top_intents` is `{}`.

### `GET /api/storage`

Storage statistics.

**Response**

```json
{
  "total_notes": 4060,
  "entity_count": 47,
  "graph_node_count": 47,
  "graph_edge_count": 89
}
```

### `GET /api/logs`

Read the tail of the configured log file, then filter by level.
If the file is missing or unconfigured, the server returns `200` with an empty
`logs` array and an `error` message.

**Query parameters**

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `lines` | int | 100 | Number of lines to read, from 1 to 10,000 |
| `level` | str | -- | Case-insensitive level, such as `WARNING` or `ERROR` |

**Response**

```json
{
  "logs": [
    {"event": "note_stored", "level": "INFO", "logger": "zettelforge.memory_manager", "note_id": "zf-abc", "timestamp": "2026-04-12T15:47:00Z"}
  ],
  "truncated": false
}
```

### `GET /api/logs/stream`

Streams new log lines as server-sent events. Polls the log file every 100 ms.

```
data: {"event": "note_stored", "level": "INFO"}

data: {"event": "recall_completed", "level": "INFO"}
```

### `GET /api/telemetry/stream`

Streams events from the start of today's telemetry file, then polls it every
100 ms. Reconnect after the server date changes to follow the new file.

```
data: {"event_type": "recall", "query_id": "abc", "duration_ms": 47}

data: {"event_type": "synthesis", "query_id": "def"}
```

## Browser routes

### `GET /`

Serves the ZettelForge app from `web/ui/index.html`.

### `GET /config`

Serves the standalone configuration editor. The same access checks apply as for `GET /api/config`.

---

## Status Codes

| Code | Meaning |
|:-----|:--------|
| `200` | Success |
| `400` | Unsupported synthesis format or unconfigured log stream |
| `401` | Unauthorized (missing or invalid API key) |
| `422` | Request body or query parameter failed validation |
| `429` | Rate limit or write capacity exceeded |
| `500` | Internal server error. Use `error_id` when present to find the exception in server logs. |
| `501` | Feature requires zettelforge-enterprise (OpenCTI sync) |
| `503` | The server has no API key configured for protected routes |
