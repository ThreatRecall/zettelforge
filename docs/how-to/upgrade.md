---
title: "Upgrade ZettelForge"
description: "Upgrade paths between ZettelForge releases, with required migration steps, breaking changes to watch for, and rollback instructions."
diataxis_type: "how-to"
audience: "Operator / Maintainer"
tags: [upgrade, migration, release, breaking-changes]
last_updated: "2026-12-16"
version: "2.13.1"
---

# Upgrade ZettelForge

Use this as a checklist whenever you move between releases. For
the full list of changes per release see
[CHANGELOG.md](https://github.com/ThreatRecall/zettelforge/blob/master/CHANGELOG.md).

## Upgrade matrix

| From -> To | Required action | Data migration? |
|-----------|-----------------|-----------------|
| 2.13.0 -> 2.13.1 | Update the package and any [dashboard checkout](use-web-interface.md#start-the-server). Set `ZETTELFORGE_WEB_API_KEY` before starting the web server. | No |
| 2.10.0 -> 2.13.1 | [Upgrade directly on a copy](#evaluate-v2131-on-a-copy). Check historical evidence, access and citation clients. | SQLite adds a candidate index and an invalidation trigger on open. The decision journal is optional. |
| 2.11.0 or 2.12.0 source -> 2.13.1 | Pin the reader version and verify the visible tool list | Same SQLite update. No migration of an existing 2.12.0 journal. |
| 2.11.0 source -> 2.12.0 source | Choose a private directory and tenant ID for decision memory | Optional new journal on first use |
| 2.10.0 -> 2.11.0 source | Evaluate on a copy and revisit citation clients | No automatic historical repair |
| 2.9.x -> 2.10.0 | Upgrade and review the historical evidence below | SQLite adds an index on open |
| 2.8.x -> 2.9.0 | **Python 3.11+** + fresh venv (`pip install -U zettelforge`); see [Security Update 2.9.0](../security-update-2.9.0.md) | No (auto-backfill on open) |
| 2.7.x -> 2.8.0 | `pip install -U zettelforge` | No |
| 2.6.x -> 2.7.0 | `pip install -U zettelforge` (MemSAD defense ships in `audit` mode) | No |
| 2.5.0 / 2.5.1 / 2.5.2 -> 2.6.0 | `pip install -U zettelforge` (read v2.6.0 notes below) | No |
| 2.4.x -> 2.5.x | `pip install -U zettelforge` (read v2.5.0/2.5.1/2.5.2 notes below) | No |
| 2.2.x -> 2.4.x | `pip install -U zettelforge` | No |
| 2.1.x -> 2.2.x | `pip install -U zettelforge` + run JSONL -> SQLite migration | **Yes** |
| 2.0.x -> 2.2.x | Upgrade in two hops via 2.1.x is recommended but not required | **Yes** |
| < 2.0 | Not supported -- export notes manually, fresh-install 2.2.x | **Yes** |

## Check actor aliases before upgrading

These checks apply to the unreleased source after v2.13.1. Stop writers
and work on a complete copy of the data directory. Check any local
`entity_aliases.json` overrides and TypeDB relations first. They can
change the [default mappings](resolve-aliases.md#verify-actor-identities).

1. For a store using the v2.13.1 defaults, no actor key migration is needed.
   APT27, APT31 and APT40 continue to use `threat-group-3390`, `zirconium`
   and `leviathan`. Look up an existing note by both the alias and the APT
   number and compare its ID.
2. To check graph continuity, choose an existing campaign with an edge to
   `actor:zirconium`. On the copy, save a test CTI note such as
   “Violet Typhoon used Cobalt Strike.” Call
   `mm.traverse_graph("campaign", campaign_name, max_depth=2)`. Check that
   the path reaches `cobalt-strike` through the same actor and the second
   edge cites the test note. A lookup starting at the actor alone cannot
   verify that path.
3. Review older APT41 evidence that mentions “Winnti” against the original
   text. If you tested an early revision of [PR #246](https://github.com/ThreatRecall/zettelforge/pull/246),
   also check APT40 evidence for HAFNIUM and APT30 evidence for Naikon.
   The upgrade leaves existing rows untouched. Reprocess verified originals
   in a separate store with their source references and handling labels.
   A bulk rename could move legitimate evidence to the wrong group.

## Evaluate v2.13.1 on a copy

You can upgrade directly from v2.10.0 to v2.13.1. The package includes
the evidence and retrieval changes from v2.11.0 and the optional decision
journal from v2.12.0. Neither intermediate source version is required.

1. Stop writers and back up the tenant's complete data directory, including
   SQLite sidecars, LanceDB, configuration, indexes and any journal. Keep
   the original environment. Point `AMEM_DATA_DIR` at a disposable copy
   before opening a store with the new version.
2. In a separate Python 3.11+ environment, run
   `python -m pip install zettelforge==2.13.1`. Check the interpreter with
   `python -c "import sys, zettelforge; print(sys.executable, zettelforge.__version__)"`.
   For ordinary MCP clients using npm, pin `npx --yes zettelforge@2.13.1`
   and [verify the running server](set-up-mcp-server.md#2-verify-discovery).
3. Complete the [evidence checks](#evaluate-the-2110-evidence-and-retrieval-changes).
   Ingest a new CTI report. [Check candidate edges](review-relationships.md)
   and their spans. Existing notes remain unchanged. Review clients must
   handle `edge_type="candidate"` separately from explicit assertions.
4. If using decision memory, [prepare the journal](#evaluate-v2120-decision-memory)
   before starting a separate [read-only MCP process](review-decisions-over-mcp.md).
   Verify v2.13.1, the exact four tools, an allowed case and a denied case.
   Servers through v2.12.0 ignore the decision settings and may expose ordinary tools.
   An invalid restricted configuration on v2.13.1 exposes no tools.
5. After verification, stop writers again, preserve any intervening
   changes and switch the approved environment to the intended store.
   Repeat the count and access checks before reconnecting clients.
6. For rollback, disconnect review clients, stop writers and restore
   the matching environment and backup. Keep subsequent evidence securely
   for reconciliation. Older clients may interpret candidate edges incorrectly.

## Evaluate v2.12.0 decision memory

These checks apply to the journal introduced in v2.12.0 and included in
v2.13.1. Use the separate environment and disposable store prepared above.

1. Choose a stable tenant ID and a private directory. Keep all notes, vector
   indexes, configuration, clock, logs and backups separate per tenant. The
   journal checks its tenant binding. The host enforces authorization.
2. Run the [decision replay example](replay-a-decision.md) before connecting a
   real feed. Verify both an allowed and a denied read after reopening the
   store. Existing mutable edges have no trustworthy knowledge timestamps.
   Start recording reviews now and preserve earlier source archives separately.
3. Opening a writable journal for the first time creates `decisions.sqlite3`.
   A read-only client requires an existing journal. Stop writers before copying or restoring the whole
   data directory. Include the journal and any SQLite companion files.
   Verify the original tenant binding and evidence access after restoration.
4. For rollback, stop clients and restore the matching environment and data
   snapshot. Older versions cannot read new decision history. Preserve it
   separately under the same access restrictions before restoring a backup.
   A vector rebuild cannot recover the journal.

**Concurrent edits.** A delayed consolidation in earlier source versions could
restore a stale snapshot. The SQLite path now changes only the tier after
checking the evidence and its lifecycle. Check earlier records against your
source archive if an edit or restriction appears to have disappeared. External
storage adapters must implement an atomic `promote_consolidated` operation.
The default skips promotion when this capability is absent.

## Evaluate the 2.11.0 evidence and retrieval changes

These checks cover changes introduced in v2.11.0. Review the [qualification results](../reference/qualification.md) before deciding whether to switch.

1. Confirm that `AMEM_DATA_DIR` points at the disposable copy. On Windows, use a local NTFS volume for LanceDB. Verify FTS5 and vector readback independently.
2. Treat note IDs as opaque strings. Existing short IDs remain readable. New generated IDs carry the full UUID. Supplying an existing ID explicitly still updates its row. Compare counts, original source references, handling labels and relationships against the source archive.
3. Review past collisions, missing relationships and prior deletions manually. An earlier overwrite may require recovery from the original sources. An edge without a local note can refer to external evidence. Deletion cleanup applies to new operations. Do not purge all such edges.
4. For new aliases, dates, spans and explicit relationships, reprocess original documents into an empty evaluation store. A [vector rebuild](maintain-lancedb.md) only restores the derived vector index. It cannot recover missing text or generate new entity mappings.
5. Verify ordinary reads, explicit historical reads, restricted sources, and at least one intentionally contradictory citation. Use the [Python API](../reference/memory-manager-api.md) or [MCP protocol](../reference/mcp-protocol.md) to inspect source IDs and offsets. Pass independently retrieved IDs to the validator. A matching ID does not establish support.
6. Keep the original environment and backup until the comparison is complete. For rollback, stop all clients, restore both together and verify counts and policy checks again.

## 2.9.x -> 2.10.0

1. Stop writers, back up the data directory including SQLite and LanceDB,
   then run `python -m pip install zettelforge==2.10.0` with Python 3.11+.
   Allow space for the new domain and time index on first open.
2. Historical supersession decisions and graph labels are preserved. Compare
   recall with `exclude_superseded=False` to check old replacements against
   the original reports. Prior automatic relationship labels can represent
   co-occurrence. New co-mentions use `CO_MENTIONED_WITH`.
3. Check source markings on older derived notes before enabling remote
   providers. The upgrade cannot infer missing TLP labels or re-extract
   previously missed aliases. To regenerate these, ingest the reviewed
   original reports into a fresh directory and compare before switching.
4. If embedding failures occurred, or the model changed, keep all clients
   stopped and run `python scripts/rebuild_index.py` from the tagged source
   checkout with the intended `AMEM_DATA_DIR` and provider. This replaces
   derived vectors only. After an interrupted maintenance run, keep clients
   stopped and rebuild from SQLite again or restore the backup.
   [Vector maintenance](maintain-lancedb.md) covers optional IVF_FLAT.
5. Restart clients and verify a marked write, source ID and permitted recall.
   For rollback, stop clients and restore both the prior environment and
   matching data backup. Preserve any newer reports for later replay.

## 2.8.x -> 2.9.0 (Python 3.11+, security update, RFC-008 salience/spacing/decay, Spec 002 CTI hardening, Neo4j seam)

### What's new

- **Python 3.11+ required.** Python 3.10 is no longer supported because patched dependency floors (Pillow, filelock, dnspython) require Python 3.11+.
- **Temporary Maigret restriction.** `maigret_collector` is disabled due to CVE-2026-126190 (SoupSieve). Other OSINT collectors remain available. See [Security Update 2.9.0](../security-update-2.9.0.md).
- **Memory Salience, Spacing Effects & Tiered Decay (RFC-008).** Enabled by default (`salience`, `spacing`, `decay`, `retrieval_weights` config sections). Existing notes default safely (`salience_score=0.5`, `memory_tier="warm"`, `reinforcement_counter=0`); durable CTI notes (`tier="A"`, CISA KEV, detection rules, `persistence_semantics="knowledge"`) are capped at `cold` and never auto-frozen. SQLite adds the new columns automatically on open.
- **CTI Hardening, TLP 2.0 & SQLite FTS5 BM25 (Spec 002).**
  - Existing SQLite databases automatically create and backfill the CTI-friendly FTS5 table (`notes_fts` + `notes_fts_map`) and `enrichment_jobs.owner_id` on open — no manual migration needed.
  - Read and graph APIs (`recall`, `recall_entity`, `recall_actor`, `get_context`, `synthesize`, `traverse_graph`, `get_entity_relationships`, `provenance_chain`, and MCP tools) support `max_tlp`; cloud-LLM synthesis enforces a fail-closed TLP egress guard (`ZETTELFORGE_CLOUD_MAX_TLP`, default `TLP:AMBER`).
  - 106 bundled MITRE ATT&CK / MISP aliases (`src/zettelforge/data/cti_aliases.json`) load automatically beneath any existing `~/.amem/entity_aliases.json` overrides.
  - Orphaned `queued`/`running` enrichment jobs are automatically replayed on startup when `ZETTELFORGE_ENRICHMENT_ENABLED=true`.
- **Opt-in Neo4j path-query backend (`zettelforge[neo4j]`).** Zero impact unless `ZETTELFORGE_NEO4J_PATHFINDING=true` is enabled. See [Configure Neo4j](configure-neo4j.md).
- **npm MCP wrapper (`npx --yes zettelforge`).** Optional alternative to `python -m zettelforge.mcp` for MCP clients.
- **Typed `DetectionMeta` & `sigma_rule` / `yara_rule` extraction.** Re-ingesting unchanged Sigma/YARA rules backfills `metadata.detection` automatically.

### Steps

1. Confirm Python 3.11, 3.12, or 3.13 is installed.
2. Create a **fresh virtual environment** (recommended so legacy Maigret dependencies are cleanly removed) and install:
   ```bash
   python3.11 -m venv .venv-2.9
   .venv-2.9/bin/python -m pip install --upgrade pip
   .venv-2.9/bin/python -m pip install 'zettelforge>=2.9.0'
   ```
3. Preserve your existing `~/.amem` data directory and `config.yaml` — no database migration is required (new SQLite columns and `notes_fts` backfill automatically on first open).
4. (Optional) Tune `salience`, `spacing`, `decay`, `retrieval_weights`, or `governance.cloud_max_tlp` in `config.yaml` (or via `ZETTELFORGE_CLOUD_MAX_TLP`).

## 2.7.x -> 2.8.0 (Prompt-injection guardrails + live OSINT enrichers + RFC-018 ledger)

- **AGE-127 prompt-injection guardrails** run automatically on `remember`, `recall`, `synthesize`, and LLM prompt builders.
- **Passive OSINT executor & live AGE-120 enrichers** (`pip install zettelforge[osint]`) are opt-in and never auto-triggered by `remember()`.
- **RFC-018 Phase 0 enrichment ledger** adds durable SQLite job-metadata tracking transparently on startup; no manual migration required.

## 2.6.x -> 2.7.0 (OSINT layer + MemSAD memory defense + CrewAI)

- **SEC-011 / MemSAD write-time memory defense** (`governance.memory_defense`) ships enabled in `audit` mode by default; no writes are blocked unless you switch `mode` to `block` or `quarantine`.
- **CrewAI integration** is available via `pip install zettelforge[crewai]`.
- **OSINT layer** is available via `pip install zettelforge[osint]`.

## 2.5.x -> 2.6.0 (content limits + config-driven token budgets)

### What's new

- **Configurable content size limits** (RFC-014). `GovernanceConfig.limits.max_content_length` (default 50 MB) prevents oversized content from exhausting memory or blocking the enrichment queue. Set to `0` to disable. Environment override: `ZETTELFORGE_LIMITS_MAX_CONTENT_LENGTH`.
- **Per-call-site `max_tokens` budgets moved to config.** `LLMConfig` now exposes `max_tokens_causal`, `max_tokens_synthesis`, `max_tokens_extraction`, `max_tokens_ner`, and `max_tokens_evolve` (defaults match v2.5.2 values). No more monkey-patching.
- **`llm.timeout` default remains 180 s** (set in v2.5.2). Now symmetrically overridable alongside per-call-site budgets.

### Steps

1. `pip install -U 'zettelforge>=2.6.0'`
2. If you had a custom `config.yaml` that overrode `llm.timeout`, it still works. No YAML changes required — existing configs are backward-compatible.
3. (Optional) Override per-call-site budgets in your `config.yaml`:

   ```yaml
   llm:
     max_tokens_causal: 12000     # default 8000
     max_tokens_synthesis: 4000   # default 2500
     max_tokens_extraction: 4000  # default 2500
   ```

   See the [Configuration Reference](../reference/configuration.md#per-call-site-max_tokens-budgets-v260-config-driven) for all knobs.

### Operational impact

- **None if you're on v2.5.2 defaults.** Budget values are unchanged. The only difference is they are now configurable instead of hardcoded.
- **If you had v2.5.0/v2.5.1:** this upgrade includes the v2.5.2 reasoning-model fix. Apply the same steps listed below in the v2.5.2 section.

## 2.5.x -> 2.5.2 (recommended for everyone on a reasoning model)

**Read first** if you're running ZettelForge against `qwen3.5+`, `qwen3.6`, `nemotron-3`, or any other model that emits `<think>...</think>` tokens. Pre-2.5.2 deployments with these models were silently failing every causal-extraction, synthesis, fact-extraction, and LLM-NER call — the per-call-site `max_tokens` budgets were too small for the reasoning phase, leaving the JSON answer empty.

### What changed

- **Per-call-site `max_tokens` budgets bumped** to give reasoning models headroom: causal extraction 300 → 8000, synthesis 800 → 2500, fact extraction 400 → 2500, LLM NER 300 → 2500, memory evolution 1024 → 2500. These were hardcoded until v2.6.0 moved them to `LLMConfig`.
- **`llm.timeout` default bumped 60 s -> 180 s** (`LLMConfig.timeout`, `OllamaProvider`, `config.default.yaml`). The 60 s default fired before causal extraction at 8000 tokens could complete on a 9B model.

### Operational impact you should know about

- **Causal extraction now takes 60-140 s per call on a 9B-Q4_K_M reasoning model.** `remember(sync=True)` blocks 1-3 minutes per note. Default async path (background enrichment queue) is unaffected — only `sync=True` and bulk-ingest workflows feel the latency. Switch to async if you weren't already.
- **`llm_call_empty_response` warnings should disappear** from your OCSF log. If they don't, see [LLM budgets and timeouts](../explanation/llm-budgets-and-timeouts.md) for the verification recipe.

### Steps

1. `pip install -U 'zettelforge>=2.5.2'`
2. If you have a custom `config.yaml` that explicitly sets `llm.timeout: 60.0`, raise it to `180.0` (or remove the override and inherit the new default).
3. Read [LLM budgets and timeouts](../explanation/llm-budgets-and-timeouts.md) if you operate on faster hardware or a non-reasoning model and want to tune downward.

## 2.4.x -> 2.5.1 (KG schema tolerance hotfix)

If you have a long-running deployment with mixed-schema entries in `kg_edges.jsonl` (legacy `{source_id, target_id, relation_type}` rows alongside canonical `{from_node_id, to_node_id, relationship}` rows), pre-v2.5.1 versions hard-failed `KnowledgeGraph._cache_edge` on the legacy entries with `KeyError: 'from_node_id'` — taking down every `recall()` and `synthesize()` at construction time.

The v2.5.1 hotfix added a normalize-on-load pass that remaps legacy keys and silently drops un-normalizable entries with a WARNING log. **No data migration required**; legacy rows continue to live in `kg_edges.jsonl` untouched, they just get translated in-memory.

### Steps

1. `pip install -U 'zettelforge>=2.5.1'`
2. (Optional) After first start-up, grep the log for the skip count:
   ```bash
   grep '"event":"kg_edges_skipped_malformed"' ~/.amem/zettelforge.log
   ```
   If `count` is non-zero, those rows are un-normalizable (typically missing `edge_id` or both source/target ids); they were not contributing useful data anyway.

## 2.2.x -> 2.5.x

No data migration required. The following new features are available as optional extras:

### Local LLM backend selection (RFC-011)

`provider: local` now supports two in-process inference engines via `local_backend`:

- **`llama-cpp-python`** (default) -- GGUF models. No config change needed if you already use `provider: local`.
- **`onnxruntime-genai`** -- ONNX models with AMD ROCm, Intel OpenVINO, Apple CoreML support. Requires `pip install zettelforge[local-onnx]` and `local_backend: onnxruntime-genai` in config.

The `LlamaCppBackend` code was extracted from `LocalProvider` into its own class. Behavior is identical for existing users. See the [Configuration Reference](../reference/configuration.md#llm) for example configs.

### LiteLLM unified provider (RFC-012)

A new `provider: litellm` option routes to 100+ LLM providers through a single interface, replacing the need for separate `openai_compat`, `anthropic`, `bedrock`, and `vertex` providers.

To use: `pip install zettelforge[litellm]`, then configure:

```yaml
llm:
  provider: litellm
  model: gpt-4o
  api_key: ${OPENAI_API_KEY}
```

Model name prefix routing determines the backend automatically: `gpt-4o` -> OpenAI, `claude-sonnet-4-20250514` -> Anthropic, `groq/llama-3.3-70b-versatile` -> Groq, etc.

### Steps

1. `pip install -U 'zettelforge>=2.5.0'`
2. (Optional) Install optional extras:
   ```bash
   pip install zettelforge[local-onnx]   # ONNX local inference
   pip install zettelforge[litellm]      # LiteLLM cloud provider routing
   pip install zettelforge[local-all]    # both local backends
   ```
3. Update `config.yaml` if you want to use new providers (existing configs continue to work unchanged).

## 2.1.x → 2.2.x

The headline change is the **SQLite default backend**. Notes, the
knowledge graph, and the entity index now live in
`<data_dir>/zettelforge.db` instead of a loose set of JSONL files.

### Steps

1. `pip install -U 'zettelforge>=2.2.0'`
2. Back up your data directory:
   ```bash
   cp -a ~/.amem ~/.amem.pre-2.2
   ```
3. Run the migration — see
   [Migrate JSONL to SQLite](migrate-jsonl-to-sqlite.md).
4. Confirm with `mm.get_stats()` that `total_notes` matches the
   migration log.

### What else changed in v2.2.0

- **Causal chain retrieval** now works for `why did X happen?` queries.
  If you relied on the old (silent) behaviour, audit existing
  downstream code — `edge_type="causal"` is now filterable.
- **Memory evolution is on by default** on `remember()` once the
  store has ≥ 3 notes. Pass `evolve=False` to opt out.
- **STIX alignment:** APT/UNC/TA/FIN groups now store as
  `intrusion_set`. `recall_actor()` remains backward-compatible and
  searches `actor`, `threat_actor`, and `intrusion_set`.
- **Governance controls consolidated** into
  `governance/controls.yaml`. CI now runs spec-drift detection
  automatically — no action required unless you have forked the
  governance test suite.
- **MCP server is now a first-class module:**
  `python -m zettelforge.mcp` replaces the v2.1.x shim at
  `web/mcp_server.py` (the shim still works for backward compat).

## 2.0.x → 2.1.x (interim notes)

- Dual-stream write path lands in 2.1.1. `remember()` now returns in
  ~45 ms; pass `sync=True` where you need the background enrichment
  complete before a subsequent `recall()`.
- P0 security fixes — SQL injection in `VectorMemory.search/delete`
  was fixed in 2.1.1. Upgrade immediately.
- File locking on JSONL and entity-index writes added in 2.1.1.

## Rollback

All of ZettelForge's state lives in the configured data directory,
plus the installed package. To roll back:

```bash
# 1. Pin the previous version
pip install 'zettelforge==2.1.1'

# 2. Restore the JSONL data directory (the SQLite file is ignored by
#    older releases)
rm -rf ~/.amem
cp -a ~/.amem.pre-2.2 ~/.amem
```

The SQLite database file (`zettelforge.db`) is harmless left in place
— older versions will not read it, and deleting it does not affect
JSONL data.

## Related

- [Migrate JSONL to SQLite](migrate-jsonl-to-sqlite.md)
- [Troubleshoot](troubleshoot.md)
- [CHANGELOG.md](https://github.com/ThreatRecall/zettelforge/blob/master/CHANGELOG.md)
