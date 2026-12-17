---
title: Review a past hunt with a newer Sigma rule
description: Match a public threat hunt to a later Sigma rule by ATT&CK technique, record a simulated review and replay the evidence through a scoped MCP reader.
diataxis_type: how-to
last_updated: "2026-12-16"
version: "2.13.1"
---

# Review a past hunt with a newer Sigma rule

Last year's supply chain hunt found nothing. A new Sigma rule covers a technique
from that hunt. Should the team revisit its coverage?

In this example a fictional analyst decides to check whether the team collects
the Windows file events the rule requires. The original finding stays intact.
An MCP client can later replay the review if it can read both sources.

## Run the example

From a ZettelForge checkout containing
[the example](https://github.com/ThreatRecall/zettelforge/blob/master/examples/review_hunt.py)
and its sibling `athf_bridge.py`, run this command with [uv](https://docs.astral.sh/uv/).

```bash
uv run --no-project examples/review_hunt.py
```

On first use, uv may download Python 3.11 or later, ZettelForge 2.13.1 and its
dependencies. Each run fetches two public files from `raw.githubusercontent.com`
and checks their SHA-256 digests before parsing. The exercise creates a temporary
local journal and removes it on exit. It needs no API key, embedding model or LLM.

## Expected output

```text
H-0004 ended 2025-06-22 with a negative finding.
Sigma cd6386fa-bb9a-4b67-b006-786b6ab5d2ba dated 2026-04-01 is experimental.
Shared ATT&CK technique: T1195.002
Both sources allowed: T1195.002 and attack.t1195.002
ATHF only: null
Simulated decision: Review file-event coverage. Keep the earlier negative finding intact.
```

## Check why the reviewer linked the records

1. Open [ATHF hunt H-0004](https://github.com/Nebulock-Inc/agentic-threat-hunting-framework/blob/7fd72a1b2a7378bee4a0e3b2bf8272b8abc1b9da/hunts/production/2025/Q2/H-0004.md).
   Its front matter includes `T1195.002`. The hunt ended in June 2025.
2. Check [the SigmaHQ rule](https://github.com/SigmaHQ/sigma/blob/f4a212d3de9f708b25982eac20488578be00dc20/rules-emerging-threats/2026/Malware/Axios-NPM-Compromise/file_event_win_axios_npm_compromise_indicators.yml).
   Its tags include `attack.t1195.002`. Its log source calls for Windows file events.
3. Compare the dates and telemetry. The example matches normalized technique
   IDs explicitly and records each original tag as a separate evidence revision.
   The April 2026 rule could not have informed the original hunt. Sharing a
   technique does not establish a shared incident. This example never runs the rule.

## Check who can replay the review

The Python writer records a new training decision citing both revisions. Each
reader runs in a separate process. Before sending the case ID, the client checks
the protocol, server name, version and complete set of four decision tools.

| Sources allowed by the launcher | What the client receives |
|---|---|
| ATHF and Sigma | The decision and both original tags. |
| ATHF alone | `null`. The reader hides the entire case, including its rationale. |

A missing case also returns `null`. The example controls the local launcher and
its journal for teaching purposes. In a deployment, the host must enforce who
can start a reader or access the underlying files. See
[review decisions over MCP](review-decisions-over-mcp.md) for that boundary.

If a download fails, check access to GitHub's raw file host. If a digest differs,
stop and inspect the pinned input. If the tool inventory differs, check that the
launcher uses the pinned package and decision profile before proceeding.

To explore what happens when evidence changes, try
[replaying a decision after a correction](replay-a-decision.md).
To store rules as notes, see [Sigma rule ingestion](configure-sigma-ingestion.md).
