---
title: Evidence and benchmark results
description: What changed between the v2.10.0 package and v2.11.0 source, how each benchmark was measured and what still needs independent review.
diataxis_type: reference
last_updated: "2026-12-11"
---

# Evidence and benchmark results

**The v2.11.0 source candidate cleared the three controlled failures in v2.10.0.
Production qualification remains open.** The published packages still use v2.10.0.
The comparison uses public data for noncommercial research, a local embedding model
and a mock generator. No model-generated answers were graded.

[See the results and raw aggregate scores](https://github.com/ThreatRecall/zettelforge/tree/master/benchmarks/qualification/results-2.11)
· [Reproduce the suite](../how-to/reproduce-benchmarks.md)
· [Evaluate an upgrade](../how-to/upgrade.md)

## Can I trace a result back to its source?

| Check | v2.10.0 | v2.11.0 source |
|---|---:|---:|
| Independent notes readable after a forced ID collision | 1 of 2 | 2 of 2 |
| Actor lookup and synthesis exclude expired notes | 0 of 2 | 2 of 2 |
| Allowed and denied source decisions correct | 100 of 100 | 100 of 100 |
| EuRepoC claims retained in SQLite | 1,562 | 1,562 |
| EuRepoC claims retained in the legacy graph | 1,041 | 1,562 |
| CTIConnect questions retaining every supplied source | 333 of 341 | 333 of 341 |

The handling checks used explicit ceilings across ordinary recall, actor lookup,
graph traversal and synthesis. Both candidate graphs reproduced all 1,838 tested
historical cutoffs after reopening. The claims were supplied to the product.
Extracting a relationship from prose is a separate task.

In the candidate, all 1,007 CTIConnect quotes matched the stored text at their
reported character offsets. Of those, 208 began at or beyond character 500.
The reports came from small supplied sets without distractors. One report
instance triggered a guard. A quote can still be irrelevant or contradict an answer.

!!! warning "What verified means"
    A verified citation ID belongs to the trusted set of retrieved notes. A matching
    list supplied in the response alone is unverified. Even a contradictory answer
    can cite a real source. Check the quoted passage and assess each claim separately.
    See the [Python API](memory-manager-api.md) and [MCP protocol](mcp-protocol.md).

## Does lookup recover more relevant reports?

CyberThreat-Eval supplies technique labels. We used each of the 306 technique IDs
and names as queries over the same 182 reports. Recall@10 is the average share of
known positive reports recovered within ten results. For a technique with many
positives, returning ten reports can still miss much of the evidence.

| Full reports, reranking enabled | v2.10.0 | v2.11.0 source |
|---|---:|---:|
| Technique ID Recall@10 | 5.49% | **18.87%** |
| Technique name Recall@10 | 17.35% | **19.19%** |
| ID queries with at least one hit in ten | 20.59% | **43.14%** |
| Name queries with at least one hit in ten | 41.50% | **43.46%** |
| ID lookup p95 | 127 ms | 142 ms |
| Name lookup p95 | 108 ms | 191 ms |

Exact IDs keep a literal candidate pool. Known identifiers also use the
[offline ATT&CK vocabulary](../how-to/resolve-aliases.md). Reranking looks for
a relevant passage inside long text. The repeat matched all 160 quality measurements. Repeat p95 was 97 ms for IDs and 103 ms for names. Searching by name with FTS5 alone still
recovered **20.27%**, ahead of the candidate's reranked results. Label-based
search is a proxy for analyst relevance. Unlabeled results may be useful.

The candidate's wider search experiment raised name Recall@10 from 19.19% to
21.32%. Increasing both the pool and reranking depth to 32 increased p95 from
84 to 173 ms within that probe. The bounded default remains unchanged.

With 1,509 chunks from the same 182 reports, reranked ID Recall@10 rose from
5.86% to 20.80% and name Recall@10 from 18.55% to 20.54%. Candidate ingestion
took 857 seconds. The baseline resumed from a checkpoint without a wall timer,
so the end-to-end speed change is unknown. See the
[workload comparison](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.11/README.md).
The [retrieval reference](retrieval-policies.md) explains the tradeoff between depth,
source diversity and cost.

## Where are the limits?

- **Automatic extraction.** AnnoCTR date matches rose from 0 to 114 of 272.
  Exact group titles improved from 32 to 48 of 213 and tool titles from 0 to 17 of 52.
  The conservative relationship rules still recovered **0 of 243** mapped AZERG
  triples. Review proposed relationships against the original reports.
- **Speed.** On the CCRB advisory collection, FTS5 p95 fell from 628 to 358 ms
  with unchanged nDCG@10. In the ordering experiment all 232 query results
  preserved ordered IDs and scores. These runs overlapped on one Windows host.
  Neither the faster searches nor the slower reranked reads establish a service budget.
- **General search and triage.** Query-aware excerpts changed TREC passage
  nDCG@10 by less than 0.001 compared with prefixes. GUIDE incident macro-F1
  stayed at 0.870. The estimated benefit over a no-memory baseline included zero.
- **Missing evidence.** CTI-Rationale v2 inputs and blinded analyst judgments
  were unavailable. Production approval also requires an independent later
  confirmation set, claim-support review and agreed limits for quality, latency
  and workload on the deployment host.

See the [original findings](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/README.md)
and [qualification protocol](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/PROTOCOL.md)
for dataset versions, terms, measurement details and the analyst study design.

## Proposed experiment for analyst decisions

The current graph can test a validity window. It cannot reconstruct every
revision an analyst knew about at a particular time. If a correction arrives
on Friday with an effective date of Tuesday, a review should be able to show
both Wednesday’s original evidence and the corrected history.

Drawing on [Torq’s discussion of SOC context graphs](https://torq.io/blog/ai-soc-context-graph/),
the [decision replay proposal](https://github.com/ThreatRecall/zettelforge/blob/master/specs/005-evidence-integrity/decision-replay.md)
would record the rationale, policy version, evidence revisions and later outcome.
It includes tests for expired exceptions, stale sources, tighter access and
cross-tenant isolation. These are proposed tests for a future version.
