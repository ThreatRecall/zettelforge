---
title: "Set Up the MCP Server"
description: "Connect an MCP client to the ordinary note tools, verify the active server and choose a separate reader for reviewed decisions."
diataxis_type: "how-to"
audience: "AI agent developers, security engineers integrating ZettelForge with LLM agents"
tags: [mcp, claude-code, claude-desktop, npx, model-context-protocol, integration, stdio]
last_updated: "2026-12-14"
version: "2.13.1"
---

# Set Up the MCP Server

This guide connects an MCP client to the **seven ordinary tools** over
standard input and output. Use it for note storage, search, synthesis and
graph inspection. **v2.13.1** keeps the same seven ordinary tool names
as v2.10.0. Check the running version and input schemas before relying
on newer features.

!!! warning "For read-only case review, use a dedicated server"
    Follow [Review decisions over MCP](review-decisions-over-mcp.md) with
    a pinned v2.13.1 Python environment. Servers through v2.12.0 ignore the decision
    settings and can expose ordinary tools. The trusted host must control
    the launcher and verify the version and [four decision tools](../reference/mcp-protocol.md#decision-tools)
    before a reviewer connects. Do not give that client ordinary access
    to the tenant's notes.

## 1. Choose a launcher

For a temporary Python environment with [uv](https://docs.astral.sh/uv/),
select the MCP executable explicitly. The plain `zettelforge` executable
handles the demo and version commands.

```bash
uvx --from zettelforge==2.13.1 zettelforge-mcp
```

For Python 3.11 or later, install the public package into a virtual environment.

```bash
python -m pip install zettelforge==2.13.1
```

Check which Python executable and ZettelForge version the client will use.

```bash
python -c "import sys, zettelforge; print(sys.executable, zettelforge.__version__)"
```

The public npm wrapper requires Node.js 18+ and either [uv](https://docs.astral.sh/uv/)
or a Python environment containing ZettelForge. It tries `uvx` with a matching
Python package version first. If it cannot launch `uvx`, it tries `python3`
and then `python`. Those interpreters may load an older package. Check
the server version through MCP even when you pin the wrapper.

## 2. Verify discovery

Run the handshake using the same Python environment as your client.
To use the public npm wrapper, substitute `npx --yes zettelforge@2.13.1`
for `python -m zettelforge.mcp`.

```bash
python -m zettelforge.mcp <<'EOF'
{"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"local-check","version":"1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":1,"method":"tools/list"}
EOF
```

Expect two response lines. Check that the first reports `2.13.1` in `result.serverInfo.version`.
The second contains `result.tools`. The notification produces no response.
Ordinary discovery opens no memory manager. The first ordinary tool call
can take longer while the manager initializes models and storage.

| Ordinary tool | Purpose |
|---|---|
| `zettelforge_remember` | Store a note with source and marking. |
| `zettelforge_recall` | Search eligible notes and return provenance. |
| `zettelforge_synthesize` | Generate an answer from retrieved notes. |
| `zettelforge_entity` | Look up notes by entity or actor alias. |
| `zettelforge_graph` | Inspect relationships and their source IDs. |
| `zettelforge_stats` | Check counts and the installed version. |
| `zettelforge_sync` | Trigger OpenCTI synchronization with the enterprise extension. |

Four decision tools or an empty list on v2.13.1 can indicate a restricted
profile. Check the trusted launcher for variables beginning with
`ZETTELFORGE_MCP_DECISION_`. Keep the two profiles in separate processes.

## 3. Connect a client

In an MCP client such as Claude Code or Claude Desktop, add a server entry
to its MCP settings. For clients that accept `mcpServers`, replace the
interpreter path and storage directory in this example. Use an empty private
directory for the first test. Escape Windows backslashes in JSON.

```json
{
  "mcpServers": {
    "zettelforge": {
      "command": "/home/user/.venvs/zettelforge/bin/python",
      "args": ["-m", "zettelforge.mcp"],
      "env": {
        "AMEM_DATA_DIR": "/home/user/zf-example"
      }
    }
  }
}
```

For the public npm wrapper, use `"command": "npx"` and
`"args": ["--yes", "zettelforge@2.13.1"]`. Community stores ordinary notes in
SQLite and uses LanceDB for vectors. `AMEM_DATA_DIR` defaults to `~/.amem`.
Only allow authorized clients to use this profile. Caller-selected filters
such as `max_tlp` cannot enforce a server-side access policy.

## 4. Verify a round trip

Restart your client and confirm the seven names. In your private test
directory, send the following three requests to the initialized server,
one per line. The first call creates a test note.

```jsonl
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"zettelforge_remember","arguments":{"content":"The report mentions APT28.","domain":"cti","source":"manual-test","tlp":"TLP:GREEN","evolve":false}}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"zettelforge_recall","arguments":{"query":"APT28","domain":"cti","max_tlp":"TLP:GREEN","k":3}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"zettelforge_stats","arguments":{}}}
```

Check `result.isError` and parse the JSON in `result.content[0].text`.
Compare the stored `note_id` with the returned note's `id`. Check its
`source_ref` and `tlp`. If the source or version differs, verify the
interpreter and directory in the client configuration.

See [MCP troubleshooting](troubleshoot.md#mcp) or the [protocol reference](../reference/mcp-protocol.md)
for individual tool schemas and errors.
