# Spec 005 · ZettelForge 2.11.0 source compared with 2.10.0

**All three controlled release blockers cleared. Production qualification remains open.**
Generated IDs survived the forced collision, actor lookup and synthesis excluded
expired evidence, and the full-report search recovered more known positives.
The clearest remaining gaps are directed relationship extraction, incomplete
source recall, slow tail latency on some workloads and independent evidence of
claim support.

[Spec 005](../../../specs/005-evidence-integrity/spec.md) · [Baseline report](../README.md) ·
[Methods and input licenses](../PROTOCOL.md) · [Inventory](inventory.json) ·
[Numeric changes](deltas.json) · [Operator guide](../../../docs/reference/qualification.md)

## What was compared

The [v2.10.0 baseline](../results/inventory.json) is the archived Spec 004 run at
`cce4044c401f87b063c0c51462ce54c51c8e9ac5`. A [fresh controlled replay](control-2.10.json)
from that tag reproduced every original check, handling matrix and collision count.
The candidate has source fingerprint
`e021215e3e077608b332e357347153a46ffcdea8a157afc4f5a4a30183fcda7b`.
Both use Python 3.12.13, SQLite 3.50.4, FastEmbed 0.9.1 and LanceDB 0.42.1
on a shared 16-logical-CPU Windows host. The manager used local Nomic embeddings
and MiniLM reranking where enabled. Enrichment and external generation were off.
Runs overlapped. Timings describe these runs only.

The runner accounted for all 16 tracks. The comparison checked artifact hashes,
input pins, model settings and sample sizes before subtracting baseline metrics.
Fourteen tracks yielded measurements. Two lacked inputs. The public workloads
were visible during development, so these are exploratory results.
Do not use them as an independent confirmation set.

## Integrity and provenance

| Observation | v2.10.0 | v2.11.0 source |
|---|---:|---:|
| [Controlled checks](invariants.json) passed | 29/32 | 32/32 |
| Sources readable under a forced shared UUID prefix | 1/2 | 2/2 |
| Actor and synthesis paths hiding expired notes | 0/2 | 2/2 |
| Correct source decisions under five handling ceilings | 100/100 | 100/100 |
| Forged citation with matching untrusted source list | Verified | Unverified |
| [EuRepoC](eurepoc.json) claims in SQLite | 1,562/1,562 | 1,562/1,562 |
| EuRepoC claims in legacy graph | 1,041/1,562 | 1,562/1,562 |
| [CTIConnect](cticonnect.json) questions retaining every supplied source | 333/341 | 333/341 |

- The collision check injects a shared timestamp and UUID prefix. It does not
  estimate occurrence in production. The handling matrix covers 60 permitted and
  40 denied decisions. It does not test authenticated service isolation.
- The new citation check uses independent retrieval IDs. A contradictory answer
  with a real ID still passes membership. Claim support stays **unverified**.
  CTIConnect returned 1,007 quotes from the supplied sets. Every interval matched
  the original note and 208 began at offset 500 or later. One of 158 requested
  report instances was guarded. There were no distractors or outside-set hits.
  The complete-body context diagnostic rose from 1/157 to 157/157 in a queryless
  single-report check. Multi-report responses remain bounded.
- EuRepoC supplied structured assertions. Both candidate stores returned the exact
  expected claims at all 1,838 cutoffs after reopening, with zero unexpected claims.
  This establishes dated readback for those inputs. It cannot establish attribution truth.

## Search quality and latency

[CyberThreat-Eval](cyber.json) contains 182 distinct reports, 306 techniques
and 1,511 known positive pairs. Report text excluded the labels. Queries were
derived from technique IDs and names. Each score averages per-query performance
over the first ten results, counting each report once. Unjudged results have
unknown relevance. The candidate recognizes IDs using an independent offline
vocabulary, reserves literal candidates, prioritizes lexical results for known
techniques and selects distinct chunk sources before backfill.

| Manager with reranking | Recall@10, old → new | MRR@10, old → new | p95 ms, old → new |
|---|---:|---:|---:|
| Article, ID | 0.0549 → 0.1887 | 0.0616 → 0.2506 | 127 → 160 |
| Article, name | 0.1735 → 0.1919 | 0.1767 → 0.2460 | 108 → 173 |
| Chunked, ID | 0.0586 → 0.2080 | 0.0923 → 0.2798 | 208 → 74 |
| Chunked, name | 0.1855 → 0.2054 | 0.2142 → 0.2748 | 175 → 67 |

With ID queries the share returning at least one known report rose from 20.59%
to 43.14%. On 121 singleton queries, ID recall rose from 5.79% to 19.01%,
while name recall stayed at 19.83%. For 96 techniques with five or more
positives, name recall rose from 16.57% to 20.12%. FTS5 alone still beat
the candidate on overall name recall (20.27% vs 19.19%). Reranking the head
improved the first relevant rank without adding sources to the ten.

The [repeat on fresh indexes](cyber_repeat.json) matched all 160 candidate
quality measurements. ID and name p95 were 87 and 95 ms, versus 91 and 89 ms
in the baseline repeat. Article ingestion went from 179.55 to 140.26 seconds
on the first runs and from 98.45 to 109.62 on the repeats. The two runs
illustrate why shared-host timings cannot establish a deployment budget.

In the [depth and query experiment](cyber_probe.json), increasing both the
candidate pool and head to 32 for names raised candidate Recall@10 from
0.1919 to 0.2132. Of 306 queries, 49 improved and 34 got worse. Within this
probe p95 went from 81 to 187 ms. The baseline moved in the opposite
direction on quality (0.1735 to 0.1256). The explicit ID-plus-name prompt
regressed slightly at normal depth (0.1717 to 0.1706). Its wider arm improved
from 0.1308 to 0.1955 across versions. Keep the bounded default until
independent workloads justify the cost.

## Entity and relationship coverage

| External annotation | v2.10.0 | v2.11.0 source |
|---|---:|---:|
| [AnnoCTR](annoctr.json) exact group title | 32/213 | 48/213 |
| Exact tool title | 0/52 | 17/52 |
| Group title and report pair | 8/30 | 14/30 |
| Tool title and report pair | 0/12 | 5/12 |
| Matched calendar mentions | 0/272 | 114/272 |
| [SMAH-CTI](smah.json) actor mentions | 69/499 | 94/499 |
| Malware or tool mentions | 6/569 | 45/569 |
| Infrastructure indicators | 12/985 | 12/985 |
| Technique IDs | 11/922 | 11/922 |
| [AZERG](azerg.json) mapped directed triples | 0/243 | 0/243 |
| Explicitly unrelated pairs asserted | 0/73 | 0/73 |

AnnoCTR report lookup is exhaustive. Exact title counts avoid measuring agreement
with each version's own alias resolver. Calendar matches do not establish valid event intervals. AZERG malware names rose from 5 to 36 of 171 and tool names
from 4 to 13 of 286. Both endpoint names were present for only 4 of 243 mapped
triples. The narrow affirmative-statement rule emitted **zero** assertions.
Its precision on this sample is undefined. Absence of false assertions here
is a consequence of abstention.

## Component costs and generalization

| [CCRB](ccrb.json) FTS5 corpus | Documents | Queries | nDCG@10, both | p95 ms, old → new |
|---|---:|---:|---:|---:|
| ATT&CK | 1,493 | 480 | 0.1202 | 43.5 → 8.4 |
| CVE | 24,296 | 456 | 0.8049 | 474.2 → 107.8 |
| Advisories | 69,369 | 456 | 0.4241 | 627.5 → 324.3 |

In the [paired SQL experiment](sql_probe.json) all 232 queries returned
identical ordered IDs and scores using both sort expressions on the candidate.
Advisory p95 fell from 976 to 334 ms in this sample. The full-corpus
comparison also includes changes to decoding and eligibility.

The [chunked run](cyber_chunks.json) retained all 182 sources in 1,509 notes.
It verified text after whitespace normalization and matched the SQLite, FTS5
and LanceDB ID multisets. Candidate ingestion took 881 seconds. The resumed
baseline has no wall timer. Mean anomaly-check time fell from 540 to 445 ms
over 1,509 events and remained the largest component. It merits profiling on
high-diversity inputs. Per-note vector timings cover enqueueing in the candidate
and omit the batch flush, so they cannot establish a speedup.

The [vector write probe](writes-2.11.json) isolates 64 synthetic precomputed
vectors on new tables. Three timed trials after warm-up gave medians of
1,715 ms [on v2.10.0](writes-2.10.json), 2,690 ms for candidate single writes
and 62 ms for two candidate batches of 32. Every trial verified all fields
after readback. This timing excludes embedding, anomaly checks and graph writes.

On [TREC DL 2020](trec.json), the fixed prefix control stayed at 0.286666 nDCG@10
over 54 topics. Query-aware excerpts gave 0.286751, improving three topics,
hurting four and tying 47. Component p95 went from 38 to 19 ms. The 32-passage
arm scored 0.418369 at 134 ms. A larger head needs separate workload evaluation.

[GUIDE](guide.json) used 704 historical incidents and 330 queries in 22 organizations
from a third-party training-data projection. Both versions scored 0.8701 macro-F1
with retrieval and 0.8637 without it. The within-version organization-bootstrap
95% interval for the gain was −0.0080 to +0.0298, including zero. Manager p95
went from 132 to 92 ms. This incident-outcome proxy needs prospective validation.

## What to do next

1. Improve entity and endpoint coverage before relaxing assertion rules. Test
   negation, attribution, dates and abstention on independently adjudicated claims.
2. Compare lexical-only, hybrid and selective reranking on blinded analyst queries.
   Preserve exact identifiers and measure missed sources alongside tail latency.
3. Obtain authorized [CTI-Rationale v2](rationale.json) evidence and the
   [analyst pilot](pilot.json). Require a later campaign-disjoint confirmation set,
   adjudicated citation support, deployment-host budgets and concurrent recovery
   tests before claiming production readiness.

A [proposed decision replay experiment](../../../specs/005-evidence-integrity/decision-replay.md)
would test whether historical decisions remain explainable when corrections arrive late.
