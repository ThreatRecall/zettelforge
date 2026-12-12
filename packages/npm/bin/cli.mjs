#!/usr/bin/env node

/**
 * Thin wrapper that launches the ZettelForge MCP server via uvx or Python.
 *
 * Requirements:
 *   - Python 3.11+ with `uv` (https://docs.astral.sh/uv/) available on PATH,
 *     OR the `zettelforge` Python package installed globally/in a virtualenv.
 *
 * The wrapper first attempts `uvx --from zettelforge==<version> zettelforge-mcp`
 * (zero-install from PyPI), then falls back to `python3 -m zettelforge.mcp`
 * and `python -m zettelforge.mcp` so it never re-invokes this npm wrapper.
 */

import { spawn } from "node:child_process";
import { createRequire } from "node:module";

const { version } = createRequire(import.meta.url)("../package.json");

const args = process.argv.slice(2);

const candidates = [
  ["uvx", ["--from", `zettelforge==${version}`, "zettelforge-mcp", ...args]],
  ["python3", ["-m", "zettelforge.mcp", ...args]],
  ["python", ["-m", "zettelforge.mcp", ...args]],
];

function launch(index) {
  if (index >= candidates.length) {
    console.error(
      "Error: Could not start zettelforge-mcp.\n" +
        "Please install Python 3.11+ and run: pip install zettelforge\n" +
        "Or install uv: https://docs.astral.sh/uv/getting-started/installation/"
    );
    process.exit(1);
  }

  const [command, commandArgs] = candidates[index];
  const child = spawn(command, commandArgs, {
    stdio: "inherit",
    env: process.env,
  });

  child.on("error", () => {
    launch(index + 1);
  });

  child.on("exit", (code) => {
    process.exit(code ?? 0);
  });
}

launch(0);
