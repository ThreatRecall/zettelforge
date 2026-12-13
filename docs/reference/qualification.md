---
title: Evidence and benchmark results
description: MCP decision review, directed relationship extraction, comparisons across v2.10.0 through v2.13.0 and outstanding deployment checks.
diataxis_type: reference
last_updated: "2026-12-12"
---

# Evidence and benchmark results

## Decision review and relationship extraction in v2.13.0 source

**The reader passed the controlled checks. Relationship extraction still
misses the AZERG target.** The [v2.13.0 comparison](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.13/README.md)
compares v2.12.0 with the [v2.13.0 source snapshot](https://github.com/ThreatRecall/zettelforge/commit/005c8e104ef4d8dcfd56a80ca9e85551bde6ea06).
The subsequent web and telemetry fixes are outside that run. Package
installation and MCP startup checks do not establish production qualification.

| Measurement | v2.12.0 | v2.13.0 |
|---|---:|---:|
| Restricted MCP reader | Unavailable | 19/19 checks passed |
| Journal behavior in Python | 20/20 | 20/20 |
| Published ATT&CK group-to-software links recovered | 2/158 (1.27%) | 84/158 (53.16%) |
| Mapped AZERG triples recovered | 0/243 | 0/243 |
| Predictions on AZERG explicit negatives | 0/73 | 0/73 |
| Unjudged AZERG suggestions | 0 | 25 |

### What the tests establish

The [MCP probe](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.13/decision-mcp-2.13.json)
exercised discovery, replay, corrections, history, traversal, precedents and
denials, including revocation while the process remained open. For 100 warmed
local calls with a small synthetic journal, median historical replay took
1.914 ms and p95 was 4.155 ms. Host authentication and performance on a large
deployment require separate checks. [Try the reader](../how-to/review-decisions-over-mcp.md).

The [ATT&CK probe](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.13/attack-relations-2.13.json)
used Enterprise ATT&CK 20.1. Of 1,166 active group-to-software links,
1,003 had citations alone and five had no description. For the remaining 158,
the parser recovered two exact source assertions and 82 additional candidates.
The scoring step allowed unambiguous aliases. Without that expansion 83
links matched. This measures recall on positive descriptions. The product
uses ATT&CK vocabulary, some reporting may overlap development material,
and the two additional predictions are unjudged.

The [AZERG test](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.13/azerg.json)
exercised actual storage and readback on 108 passages. All 25 suggestions
had valid source bindings. Six came from directed wording and 19 from
technique tables, including four capability statements. None landed on a
judged pair. Precision is unknown. The test split was evaluated repeatedly
during development, so a fresh blinded evaluation is still necessary.
The separate ATT&CK result cannot satisfy the AZERG requirement.
[Review an extracted relationship](../how-to/review-relationships.md).

### Rerun against v2.12.0

The [paired measurements](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.13/deltas.json)
cover 14 shared workloads. Both versions passed 32 controls and 100 access
decisions. All compared retrieval quality scores were unchanged. Across
306 CyberThreat-Eval technique ID queries, reranked Recall@10 stayed at
18.87% for whole reports and 20.80% for 1,000-character chunks. Ingestion
of 1,509 notes took 1,224.3 s and 1,008.0 s respectively. Concurrent work
limits timing comparisons. CTI-Rationale and blinded analyst judgments
remain unverified. [Reproduce the suite](../how-to/reproduce-benchmarks.md).

## Spec 008 evaluation plan

**Proposed, awaiting independent judgments.** The
[specification](https://github.com/ThreatRecall/zettelforge/blob/master/specs/008-entity-resolution-precision/spec.md)
separates three questions so an error at one stage is visible at the next.

| Question | Evidence available in v2.13.0 | Planned measure |
|---|---|---|
| Which names did the system find? | AZERG name hits include 0/113 identities, 0/90 infrastructure names, 13/286 tools, 36/171 malware names and 9/38 threat actors. | Exact mention boundaries and type against independently marked spans, by class. |
| Which entities did those names identify? | The ordinary index contained both names for 4/243 mapped relationships. This count ignores predicted type. The parser can find names outside the index. | Correct ordered identities for both endpoints, first with supplied mentions and then from raw text. |
| Did the cited words support the entire relationship? | All 25 suggestions fell outside the judged AZERG pairs. Independent precision is unknown. | Two blinded reviewers check identities, types, direction, predicate, mode and evidence. A third resolves disagreements. |

The [review guide](../how-to/judge-relationship-precision.md) shows how
to record unsupported claims and missing judgments separately. A separate
source sample captures missed claims, including reports that yield no edges.
The AZERG match requirement remains open.

## Decision memory in v2.12.0 source

**Production qualification remains open.** The opt-in
[decision memory API](decision-memory.md) preserves what the analyst knew
and separately projects the effect of later corrections.
[Run the Wednesday case](../how-to/replay-a-decision.md) to see both answers.

| Controlled comparison | v2.11.0 | v2.12.0 |
|---|---|---|
| Reviewed decision replay | Unavailable | 20 of 20 checks passed |
| Effective and knowledge time pairs | Unavailable | 49 of 49 exact, zero future revisions |
| Legacy edge lookup before and after a late correction | 1 then 0 | 1 then 0 |
| Concurrent consolidation test, one eligible note | 6 promotions reported | Only the unchanged note promoted |

The ordinary graph still replaces a mutable edge. Only the new reviewed
journal preserves the original revision. A tighter current marking can still
prevent access. The synthetic benchmark includes stale and conflicting feeds,
out-of-order corrections, retractions, duplicate delivery, restart, unavailable
embeddings, concurrent writes and identical case IDs in separate stores.

The [replay experiment](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.12/decisions-2.12.json)
timed 100 warmed historical lookups for one synthetic case. Median latency
was 1.10 ms and p95 was 2.43 ms. The simulated feed ages of 46 and 73 hours
exercise a 72-hour refresh interval. They say nothing about actual feed delivery.

See the [paired results](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.12/README.md)
and [reproduction instructions](../how-to/reproduce-benchmarks.md). The
[original proposal](https://github.com/ThreatRecall/zettelforge/blob/master/specs/005-evidence-integrity/decision-replay.md)
drew on [Torq’s discussion of SOC context graphs](https://torq.io/blog/ai-soc-context-graph/).
The proposed blinded analyst study remains unverified.

### Public and controlled regression results

We reran both versions from source on the same available noncommercial
research inputs. The 14 shared tracks agreed on all 263 compared non-timing
values, including retrieval scores, repeated slices and source counts.
All 32 controlled checks and 100 access decisions passed on both.
CTI-Rationale and the blinded analyst study remain unverified.

| Reranked lookup | Recall@10 on both | v2.11.0 p95 | v2.12.0 p95 |
|---|---:|---:|---:|
| Full report, ID | 18.87% | 161.4 ms | 143.8 ms |
| Full report, name | 19.19% | 196.8 ms | 176.7 ms |
| Chunked, ID | 20.80% | 261.5 ms | 83.6 ms |
| Chunked, name | 20.54% | 97.9 ms | 93.0 ms |

The runs overlapped other jobs on the same host. The latency figures describe
these runs only. Automatic extraction recovered zero of 243 mapped AZERG
triples in both versions. The new journal relies on reviewed assertions.
The benchmark provides no evidence yet of faster or better analyst decisions.

## Earlier comparison with the v2.10.0 package

**The v2.11.0 source candidate cleared the three controlled failures in v2.10.0.
Production qualification remains open.** The v2.13.0 packages include those fixes.
The comparison uses public data for noncommercial research, a local embedding model
and a mock generator. No model-generated answers were graded.

[See the results and raw aggregate scores](https://github.com/ThreatRecall/zettelforge/tree/master/benchmarks/qualification/results-2.11)
· [Reproduce the suite](../how-to/reproduce-benchmarks.md)
· [Evaluate an upgrade](../how-to/upgrade.md)

### Can I trace a result back to its source?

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

### Does lookup recover more relevant reports?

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
| ID lookup p95 | 127 ms | 160 ms |
| Name lookup p95 | 108 ms | 173 ms |

Exact IDs keep a literal candidate pool. Known identifiers also use the
[offline ATT&CK vocabulary](../how-to/resolve-aliases.md). Reranking looks for
a relevant passage inside long text. The repeat matched all 160 quality measurements. Repeat p95 was 87 ms for IDs and 95 ms for names. Searching by name with FTS5 alone still
recovered **20.27%**, ahead of the candidate's reranked results. Label-based
search is a proxy for analyst relevance. Unlabeled results may be useful.

The candidate's wider search experiment raised name Recall@10 from 19.19% to
21.32%. Increasing both the pool and reranking depth to 32 increased p95 from
81 to 187 ms within that probe. The bounded default remains unchanged.

With 1,509 chunks from the same 182 reports, reranked ID Recall@10 rose from
5.86% to 20.80% and name Recall@10 from 18.55% to 20.54%. Candidate ingestion
took 881 seconds. The baseline resumed from a checkpoint without a wall timer,
so the end-to-end speed change is unknown. See the
[workload comparison](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.11/README.md).
The [retrieval reference](retrieval-policies.md) explains the tradeoff between depth,
source diversity and cost.

### Where are the limits?

- **Automatic extraction.** AnnoCTR date matches rose from 0 to 114 of 272.
  Exact group titles improved from 32 to 48 of 213 and tool titles from 0 to 17 of 52.
  The conservative relationship rules still recovered **0 of 243** mapped AZERG
  triples. Review proposed relationships against the original reports.
- **Speed.** On the CCRB advisory collection, FTS5 p95 fell from 628 to 324 ms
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
