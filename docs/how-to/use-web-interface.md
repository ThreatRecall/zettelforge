---
title: "Use the ZettelForge Web Management Interface"
description: "Start the web app, add a note, search and check sources, inspect the graph, and manage settings."
diataxis_type: "how-to"
audience: "SOC Analyst / CTI Practitioner"
tags: [how-to, web-ui, gui, dashboard, configuration]
last_updated: "2026-12-14"
version: "2.13.1"
---

# Use the ZettelForge Web Management Interface

Save a report, find it again and check where a result came from. The screenshots
show a fictional **Silver Finch** exercise with sample data. A new store starts
empty. Select any screenshot to open it at full size.

## Start the server

The dashboard runs from the [v2.13.1 source](https://github.com/ThreatRecall/zettelforge/tree/v2.13.1).
Installing the wheel with the `web` extra adds dependencies only. The
dashboard files live in the source tree's `web/` directory. Before opening an
existing store with newer source, stop writers, back up the store and follow
the [upgrade guide](upgrade.md). For a fresh checkout, use Python 3.11 or
later in a virtual environment and run the following commands.
If you already have the v2.13.1 source, start at the install command in its root.

Generate a unique random key in a password manager. The Bash prompt below
hides the key as you enter it. In PowerShell 7.1 or later, replace the two Bash key
commands with `$env:ZETTELFORGE_WEB_API_KEY = Read-Host "Web API key" -MaskInput`.

```bash
git clone --branch v2.13.1 --depth 1 https://github.com/ThreatRecall/zettelforge.git
cd zettelforge
python -m pip install -e ".[web]"
read -rsp "Web API key: " ZETTELFORGE_WEB_API_KEY
export ZETTELFORGE_WEB_API_KEY
python web/app.py
```

Leave the terminal running and open [the dashboard](http://127.0.0.1:8088/).
If the port is busy, run `python web/app.py --port 9000` and open
[port 9000](http://127.0.0.1:9000/). Press **Ctrl+C** in the terminal to stop the server.

The default server listens on loopback. Enter the same key when the browser asks.
New keys stay in page memory unless you select
**Remember on this browser**, which saves the key in local storage. If the
browser blocks storage, the key still works in the current tab. See
[API authentication](../reference/web-api.md#authentication) before enabling network access.

Look for **API connected** in the sidebar. Use **Add note** to start a new
entry or **Search memory** to look up an existing one.

[![Desktop dashboard with Search memory, Add note, four memory counts and activity panels](../assets/web-ui/dashboard.png)](../assets/web-ui/dashboard.png)

<details markdown="1">
<summary>Find the menu and search on a narrow screen</summary>

On narrow screens, open the menu beside the ZettelForge logo. Press **Esc**
to close it. The menu shows the connection status at the last statistics check.

[![Mobile dashboard with the menu at the top left and Add note above the search field](../assets/web-ui/mobile.png)](../assets/web-ui/mobile.png)

</details>

## Add your first note

For this exercise you can copy the following text into **Single note**.

```text
Silver Finch (SF-7) is the exercise actor for Blue Lantern.

The exercise team used mail.example and portal.example as training labels. Both appear in the scenario brief for Northwind Lab.
```

1. Choose **Add note** on the dashboard or open **Ingest**.
2. Paste text or choose **Load file**. A `.txt`, `.md` or `.json` file loads as text for review. **Append file** adds to an existing draft.
3. Set **Domain** to **CTI** and **Source type** to **Report**. Enter `EX-1042 · Exercise report` in **Source reference** so you can trace the result later.
4. Clear **Auto-evolve** for this walkthrough to store the original text. When enabled, the configured model can split the report into facts and update related notes. Check [provider and enrichment settings](../reference/configuration.md) before handling marked material.
5. Select **Save note** and check the result for the note ID. If Auto-evolve writes several facts, the result identifies the first note written. A no-change response keeps your draft.

[![Ingest form filled with the Silver Finch report, CTI domain, Report source type and EX-1042 source reference](../assets/web-ui/ingest.png)](../assets/web-ui/ingest.png)

Note drafts survive switching views in the current page. Reloading or closing the page clears unsaved drafts.

### Process multiple notes

In **Bulk ingest**, enter up to 100 nonblank lines. Plain text uses the General
domain with auto-evolution enabled. For per-note settings, enter one JSON object
per line.

```json
{"content":"Morning review completed.","source_ref":"Case 481","domain":"cti","evolve":false}
```

Select **Process notes** and expand **Results by original line**. If the server
returns a mix of successes and failures, only the failed lines remain in the
editor. If the outcome is unconfirmed, check your notes before resubmitting.

## Search and review evidence

1. Return to **Dashboard** and press **/** to focus **Search memory**.
2. Type `Silver Finch` and press **Enter**. The query opens in **Search** with **Recall** selected.
3. Find **EX-1042 · Exercise report** and compare the passage with the text you saved. The screenshot also shows a second note from a separate analyst handoff.

[![Recall results for Silver Finch with EX-1042 and EX-1038 shown above their respective passages](../assets/web-ui/recall.png)](../assets/web-ui/recall.png)

### Choose a search mode

- **Recall** shows matching notes. Check the source, timestamp and TLP marking when available. **Preview** marks text shortened to 500 characters. **Superseded** marks an earlier version. Select an entity to search for it.
- **Synthesize** sends your question through the configured synthesis provider. Community returns a direct answer for all formats. Expand **Review sources** to compare the response with retrieved passages. A matching citation ID only establishes that the note was retrieved. Check the passage for support.
- **Remember** lets you save a CTI note with an optional source reference and auto-evolution enabled.

### Reopen a previous query

Open **History** to review up to 500 recent events from the last 30 days.
Filter by date or query. Expand a row and select **Open in Recall** to search
the recorded text again. Long queries may have been shortened. Older
synthesis records can contain a previous Recall question, so check the
text before running it again. **Export JSON**
downloads the filtered events.

## Explore entities and relationships

Open **Entities** and filter by indexed name, ID or type. Filters and sorting
apply to loaded records. Use **Load more** to fetch the next batch.
Check note tiers in Recall. The entity index supplies a placeholder tier
and no alias list.

Open a row with **Enter** or **Space**. Select **Open in Recall** to find the
related notes. **Esc** closes the details.

In **Knowledge Graph**, drag to rotate and scroll to zoom. To inspect a node
by keyboard, filter by label, alias, type or ID and press **Enter** for the first
match, or use **Inspect node** to choose among the matches.

In the sample graph, selecting **Silver Finch** reveals the alias **SF-7**.
In Community, the graph view and dashboard link count read the separate
JSONL graph. A new SQLite note can appear in **Recall** and **Entities**
while this view remains empty. To check SQLite suggestions, follow
[Review extracted relationships](review-relationships.md) using Python
or the ordinary MCP graph tool.

[![Knowledge Graph with Silver Finch selected and its SF-7 alias in the node details](../assets/web-ui/graph.png)](../assets/web-ui/graph.png)

## Check activity and settings

**Refresh dashboard** updates memory counts, entity types, daily activity
and system information. Missing data appears as a dash or an error. Intent
breakdowns appear when the telemetry records include intent labels.

**Logs & Telemetry** shows up to 200 recent log lines. Filter by level,
message or logger. Auto-refresh polls every three seconds and pauses when
you inspect a row.

In **Configuration**, use **Find a setting** to filter by name or description.
Review the pending count before selecting **Apply changes**. **Revert** restores
the last loaded values. The **YAML Editor** provides a second way to edit the
running configuration. Applying changes updates server memory. To keep changes
across restarts, update your [configuration file or environment](../reference/configuration.md).
