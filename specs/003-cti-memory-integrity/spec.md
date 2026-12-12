# 003 — CTI memory integrity and retrieval performance

Target release v2.10.0. Baseline v2.9.0 Community at 3d2dcfe.
This specification amends [Spec 002](../002-cti-memory-agent-hardening/spec.md).
The symbolic store owns the evidence. Semantic retrieval and synthesis may
propose associations, while source markings and attribution constrain their use.
Keep SQLite and FTS5 authoritative and Neo4j optional for path finding.

## Acceptance criteria

1. **Retention.** Independent observations sharing a campaign, actor or CVE
   remain available to default recall, including observations from different
   domains. Supersession requires a specific replacement decision. Preserve
   history and reject unrelated or cross-domain replacements. Never relabel
   all historical links automatically, since some represent real corrections.
2. **Markings.** Carry explicit TLP from Python, chunks, report extraction and
   MCP writes onto all derived notes. Honor a leading report TLP header.
   Unknown markings fail closed. Evolution and corrections preserve the most
   restrictive source marking. Check marked content before model calls,
   including enrichment and cloud fallback. Exercise blocked and allowed
   paths with stubs. Read adapters must support ceilings and return markings.
3. **Attribution.** Recognize bundled aliases in standalone text without an
   LLM. Verify Fancy Bear to APT28 and the reverse, including graph lookup.
   Keep co-mentions distinguishable from asserted relationships. Preserve
   source note IDs and supplied temporal constraints on graph reads.
4. **Agent evidence.** Preserve the seven MCP tools. Return the actual
   retrieved source list and citation verification result with synthesis.
   Flag fabricated IDs. An ID match alone cannot prove textual entailment.
5. **Embedding failure.** Production failures leave vectors absent and
   uncached. Keep graph and lexical recall available and surface degraded
   operation. Only explicit test mode may synthesize deterministic vectors.
   Test provider recovery and ensure mock mode makes no embedding HTTP calls.
6. **Index recovery.** Rebuild from authoritative SQLite, re-embed with the
   configured model, and validate before replacing an existing index. Preserve
   legacy JSONL as an explicit input. Failed rebuilds must preserve the live
   index. Make vector fallback use current notes and refresh changed vectors.
7. **Cost and quality.** Avoid full-domain sorting on bounded recent-note reads.
   Keep exact vector search for small stores. Provide explicit, measurable
   ANN indexing for larger stores and document its maintenance. Compare
   recall and latency on the same labeled workload. Record model, corpus,
   sample count, p50 and p95. Report synthetic measurements separately from
   analyst relevance. Avoid a default threshold based solely on synthetic data.
8. **Portability.** Import and run local memory and MCP on native Windows and
   Linux. Preserve interprocess locking. Check initialization, write and recall
   with source provenance through stdio.

## Release checks

Run regression tests against fresh and existing stores, the full Linux suite,
Ruff lint and format checks, coverage at the current CI floor, and package
builds. Verify matching Python, npm and MCP registry versions. Record optional
provider limitations, migration instructions and measured results. Submit a
versioned branch through normal protected-branch checks.
