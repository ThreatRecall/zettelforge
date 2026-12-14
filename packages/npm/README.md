# ZettelForge MCP Server (npm)

This npm package is a thin wrapper that launches the [ZettelForge](https://github.com/ThreatRecall/zettelforge) MCP server.

ZettelForge provides agentic memory for cyber threat intelligence — STIX graphs, actor aliasing, offline RAG, Sigma/YARA rule management, and more.

## Quick Start

```bash
npx --yes zettelforge@2.13.1
```

## Requirements

Use Node.js 18+ and one of the following options.

- **[uv](https://docs.astral.sh/uv/)** (recommended) — the wrapper invokes `uvx --from zettelforge==<version> zettelforge-mcp` automatically.
- **Python 3.11+** with the matching package installed (`python -m pip install zettelforge==2.13.1`).

If the wrapper cannot start `uvx`, it tries `python3` and then `python` on
your path. The fallback can run a different version. Verify
`serverInfo.version` and the [seven ordinary tools](https://docs.threatrecall.ai/how-to/set-up-mcp-server/)
before using this connection.

For [read-only decision review](https://docs.threatrecall.ai/how-to/review-decisions-over-mcp/),
point the trusted launcher at an absolute Python path in a dedicated
2.13.1 environment. Check that only the four decision tools appear.
Servers through v2.12.0 can ignore the restrictions and expose ordinary tools.

## Configuration

Use this configuration for an ordinary MCP connection.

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

## License

MIT
