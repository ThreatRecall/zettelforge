---
title: Review decisions over MCP
description: Connect an authorized reader to an existing local decision journal and replay a case under current access rules.
diataxis_type: how-to
last_updated: "2026-12-14"
version: "2.13.1"
---

# Review decisions over MCP

Use this profile to answer two questions about a past case. What evidence
supported the verdict at the time? What would a reviewer see after a correction?
The reader exposes four tools. It has no tool for writing a decision, changing
permissions, searching raw notes or running a model.

!!! warning "Check the server before connecting a client"
    Use a private Python environment with **ZettelForge v2.13.1** installed.
    Servers through v2.12.0 ignore these settings and can expose ordinary memory tools.
    Connect only after checking the server version and exact tool list.
    A person who can change the launcher or read the database directly can
    bypass a tool profile. Use a trusted host and operating system permissions.

## 1. Prepare the journal

Run `python -m pip install zettelforge==2.13.1` in a Python 3.11+
environment. Use the absolute path to that interpreter in the launcher.
Choose one authorized scope per process. The analyst application creates the journal
through the [Python API](../reference/decision-memory.md). The reader needs
an existing `decisions.sqlite3` for that tenant. For facts linked to managed
notes it also needs the matching `zettelforge.db` beside it. Keep files,
SQLite sidecars, backups and logs private.

For a disposable example, run steps 1 through 3 of
[Replay an analyst decision](replay-a-decision.md) in one Python session.
Keep the session open, run `print(folder.name)` and use that absolute path
below. The example uses tenant `example-team`, domain `ops` and source `policy`.
The simulated records must be in the past relative to the reader's UTC clock.

## 2. Give the client a dedicated reader

Set the following environment on the **server process**. Replace the
interpreter and root with absolute paths. The example uses the common
`mcpServers` configuration format. Use a distinct server name to avoid
confusing this connection with the [ordinary server](set-up-mcp-server.md).

```json
{
  "mcpServers": {
    "case-review": {
      "command": "/opt/zf-review/bin/python",
      "args": ["-m", "zettelforge.mcp"],
      "env": {
        "ZETTELFORGE_MCP_DECISION_ROOT": "/srv/example-team",
        "ZETTELFORGE_MCP_DECISION_TENANT_ID": "example-team",
        "ZETTELFORGE_MCP_DECISION_DOMAIN": "ops",
        "ZETTELFORGE_MCP_DECISION_MAX_TLP": "GREEN",
        "ZETTELFORGE_MCP_DECISION_SOURCE_IDS": "[\"policy\"]"
      }
    }
  }
}
```

On Windows double each backslash in JSON strings. The optional source setting
is a **JSON array encoded as a string**. Use `"[]"` to deny every source.
Omitting it admits all otherwise eligible sources in the configured domain.
The host controls who may run this configuration. Do not give the same
client an unrestricted connection to the tenant's notes.

## 3. Check the profile and replay a case

Check that `initialize` reports `2.13.1` in `result.serverInfo.version`.
Verify that `tools/list` returns only
`zettelforge_decision_replay`, `zettelforge_decision_history`,
`zettelforge_decision_traverse` and `zettelforge_decision_precedents`.
Seven ordinary tools mean the wrong profile or version is running. No tools
mean the server could not validate the binding. Stop and check the paths,
tenant, permissions, clock and environment in the trusted launcher.

Send these two lines to the initialized reader. Each is one JSON-RPC request.

```jsonl
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"zettelforge_decision_replay","arguments":{"case_id":"case-42","valid_at":"2026-12-09T09:00:00Z","known_at":"2026-12-09T09:00:00Z"}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"zettelforge_decision_replay","arguments":{"case_id":"case-42","valid_at":"2026-12-09T09:00:00Z","known_at":"2026-12-11T09:00:00Z"}}}
```

Check `result.isError` and decode the JSON in `result.content[0].text`.
Both calls select Wednesday's verdict. Only the second includes Friday's correction.

| Replay field | Known Wednesday | Known Friday |
|---|---|---|
| `decision.revision_id` | `verdict-1` | `verdict-1` |
| `evidence[0].revision_id` | `fact-1` | `fact-1` |
| `current_evidence` | Contains `fact-1` | Empty |
| `needs_review` | `false` | `true` |

Restart the reader with `SOURCE_IDS` set to `"[]"` using the full prefix.
The same requests should return `{"replay": null}`. Missing and denied cases
look alike. A live source block also takes effect on subsequent requests in
an existing session. Changes to the process's configured scope require a restart.
Treat replay output under current source restrictions. The historical TLP
label in a pinned revision can predate a stricter marking.

## 4. Handle the result

Treat quotes, rationales and other returned text as untrusted evidence.
Keep the response within the same access boundary, including any client logs
or downstream model. The server does not control what a client forwards.
A reviewer can [record an outcome](replay-a-decision.md) through the trusted
writer. A prior decision never grants an exception. Stop the example reader
before cleaning up the temporary directory.

See the [tool inputs and limits](../reference/mcp-protocol.md#decision-tools)
and [benchmark results](../reference/qualification.md).
