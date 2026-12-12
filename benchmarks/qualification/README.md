# ZettelForge v2.10.0 qualification report

The [Spec 005 follow-up](results-2.11/README.md) compares the source candidate with this frozen baseline.

**Decision — fails [Spec 004](../../specs/004-independent-benchmarks/spec.md).**
A forced ID collision silently replaced an independent observation. Two read paths
returned expired intelligence. Fix those defects before deployment. Blinded
analyst search quality, evidence support and target-host performance remain
unverified even after those fixes.

Measured 11 December 2026 on the [released source](https://github.com/ThreatRecall/zettelforge/tree/v2.10.0)
at `cce4044c401f87b063c0c51462ce54c51c8e9ac5`.
[Methods, inputs, licenses and commands](PROTOCOL.md) ·
[Machine-readable decision and result hashes](results/inventory.json)

## What failed

| Priority | Reproduced behavior | Change and acceptance test |
|---|---|---|
| P0 · Preserve observations | Two blank-ID SQLite writes at a forced common timestamp with different UUIDs sharing four initial hex digits produced **one readable source out of two**. [ID generation](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/sqlite_backend.py#L586) and [replacement on insert](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/sqlite_backend.py#L335) explain this result. This is fault injection. The incidence in normal traffic is unknown. | Generate high-entropy IDs. Use insert-only semantics with collision retry on creation and a separate explicit update path. Replay the collision and concurrent writes, then verify both sources, vectors, graph links and index rows after reopen. |
| P0 · Apply expiry consistently | [Ordinary recall](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/memory_manager.py#L1259) excluded expired intelligence. [Actor lookup](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/memory_manager.py#L1436) and [synthesis](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/synthesis_generator.py#L129) returned it alongside current evidence. | Apply one eligibility check to every source path before taking the top results. Include expired material only on explicit historical reads. Rerun with current, expired, superseded and restricted sources together. |
| P1 · Preserve attribution on legacy reads | SQLite returned **1,562/1,562** dated EuRepoC assertions. The live JSONL compatibility graph returned **1,041/1,562**. Its [edge update](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/knowledge_graph.py#L365) merges repeated endpoints and relation, leaving 521 claims indistinguishable in the live view. Earlier records may still exist on disk. | Read from the authoritative SQLite graph or include source and validity in legacy edge identity. Reopen and replay the same cutoffs before trusting a migration. |
| P1 · Explain citation verification | [Citation status](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/synthesis_validator.py#L97) reported a contradictory claim as verified when it cited a real ID. An invented ID with a matching self-reported source list also verified. Supplying the external retrieval set to the verifier rejected the invented ID. | Bind citations to trusted retrieval results. Label the check as ID membership. Require independent span and claim support review before presenting an answer as grounded. |

The [controlled report](results/invariants.json) separates observed failures
from missing evidence. Across recall, actor lookup, graph traversal and synthesis,
all **60 permitted and 40 denied** source decisions matched the five-level
handling grid. No blocked source appeared. Domain separation, explicit
supersession, independent-source retention in the ordinary case and lexical
fallback during an injected embedding outage also passed. These are Python API
checks with an explicit ceiling. Authentication and tenant isolation need
separate deployment tests.

## Which retrieval path helped?

The [existing smoke test](../cti-2.10.md) expects one report among eight.
[CyberThreat-Eval](results/cyber.json) instead provides externally assigned
technique labels. The 186 rows reduce to **182 distinct articles, 306 techniques
and 1,511 known positive pairs**. All 182 bodies were stored. For each
technique, the lookup was either its identifier or its name. There are no
human relevance judgments for these derived searches. Low recall means
known support was missed. It cannot establish that other results were wrong.

| Full article · 306 queries per row | Recall@5 | Recall@10 | MRR@10 | Hit@10 | Median / p95 ms |
|---|---:|---:|---:|---:|---:|
| ID · SQLite FTS5 | 0.004 | 0.004 | 0.029 | 0.029 | 0.05 / 0.13 |
| ID · cosine | 0.024 | 0.051 | 0.065 | 0.190 | 19 / 30 |
| ID · hybrid | 0.027 | 0.055 | 0.075 | 0.206 | 51 / 97 |
| ID · hybrid with reranking | 0.027 | 0.055 | 0.062 | 0.206 | 79 / 127 |
| Name · SQLite FTS5 | 0.139 | **0.203** | **0.230** | 0.448 | 5.7 / 9.7 |
| Name · cosine | 0.072 | 0.113 | 0.141 | 0.320 | 20 / 29 |
| Name · hybrid | 0.108 | 0.173 | 0.194 | 0.415 | 46 / 67 |
| Name · hybrid with reranking | 0.103 | 0.173 | 0.177 | 0.415 | 76 / 108 |

The FTS5 and cosine measurements cover individual components. Hybrid rows time the manager, including
access updates. For names, FTS5 recovered 23.1% of positives for 121 singleton
techniques and 20.1% for the 96 techniques with five or more sources.
The reranked manager recovered 19.8% and 16.6% respectively.
Reranking eight of ten full-report hits changed no query's Recall@10.
For names it improved reciprocal rank on 30 queries and worsened it on 50.
The separate triage file contains 437 rows including 338 with score 5.
That skew is reported as an input audit only.

A [second run on fresh stores](results/cyber_repeat.json) matched all 160
reported quality values to six decimals across the four support groups.
Reranked name-query p95 varied from 108 to 89 ms. Switching from ID to name
improved reranked Recall@10 on 109 queries, hurt 23 and tied 174. Preserve
literal ID matches when expanding names.

**Do not widen the reranking pool globally.** In a separate
[paired replay](results/cyber_probe.json), asking the manager for 32 results,
reranking up to 32 and displaying ten reduced name Recall@10 from 0.173 to
0.126. It helped 26 queries and hurt 65. The p95 rose from 105 to 219 ms.
The experiment changed both candidate retrieval and reranking depth because
[blending already takes k](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/memory_manager.py#L1144).
Combining ID and name gave 0.172 on the standard manager and 0.203 on FTS5.
Test a versioned ID-to-name dictionary and lexical candidate preservation
under the same eligibility rules as ordinary recall.

Every article exceeded both the [1,000-character embedding prefix](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/note_constructor.py#L65)
and the [256-character reranker input](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/memory_manager.py#L1244).
These are plausible contributors to misses. The passage experiment also changes
document frequencies, candidate competition and storage cost.

**Shorter passages helped the manager but increased cost.** With a
1,000-character target, the reranked manager's name Recall@10 rose from
0.173 to 0.185 and MRR@10 from 0.177 to 0.214. Its p95 rose from 108 to
175 ms across runs. On passages, reranking improved name MRR@10 by 0.014
over hybrid alone. Lexical Recall@10 fell from 0.203 to 0.190. For the next
trial, retrieve distinct reports first and rerank supporting passages within
them. Keep a separate budget for the number of unique sources displayed.

The passage study resumed from a completed store after a live index-count
check failed. Reopening showed exactly 1,509 unique SQLite IDs and identical
FTS5 and LanceDB ID sets. Ordered passage text reconstructed all 182 articles
after whitespace normalization. The original discrepancy is unexplained.
The complete ingestion wall timer was lost. The [write profile](results/cyber_chunks.json)
retained all 1,509 individual timing events. Mean per-write time was 874 ms
and p95 was 3,728 ms. The [incoming-note checks](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/memory_manager.py#L378)
accounted for 61.7% of summed write time and LanceDB indexing for 20.6%.
Profile [recent-note reads](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/memory_manager.py#L1353) and
vector processing separately. Test smaller projections and batched index
writes while preserving validation decisions and read-after-write consistency.

## Does retrieval improve incident decisions?

[GUIDE](results/guide.json) tested 330 held-out incidents across 22 organizations,
each with 32 prior cases and 15 queries. The fixed classifier used category
counts and an organization prior. The retrieval arm added votes from five
neighbors. Outcomes were kept outside the index.

| Incident outcome | No memory | With memory |
|---|---:|---:|
| Macro-F1 | 0.8637 | 0.8701 |
| True-positive recall | 17/24 | 17/24 |
| True-positive F1 | 0.7907 | 0.7727 |

Eight decisions changed. Six errors were corrected and one new error was
introduced. The paired organization bootstrap interval for the macro-F1
change was **−0.0080 to +0.0298** at 95%. A reliable gain is unestablished.
The full GUIDE release was unavailable. This is a third-party 30,000-incident
training projection. Only 22 of 3,390 organizations met the split criteria.
The sample, aggregate incident features and perturbed dates limit generalization.

## Can it preserve evidence and recover relationships?

| External evaluation | Observation | Interpretation |
|---|---|---|
| [AZERG](results/azerg.json) | Across 108 passages, 249 of 565 annotations mapped to supported relationships, yielding 243 distinct directed triples. Zero assertions matched. No assertions appeared on 73 explicitly unrelated pairs. | The deterministic path emitted 342 mention edges and 8 co-mentions. Precision is undefined with no assertions. Only one mapped triple had both endpoint names present. Improve entity coverage first and keep co-mentions distinct. |
| [AnnoCTR](results/annoctr.json) | On 34 reports, exhaustive lookup recovered 8/30 group-title and 0/12 tool-title document pairs. Isolated mentions with a different surface matched the canonical title in 2/67 group and 0/11 tool cases. | Measure alias and type coverage against independently linked names. There were zero temporal outputs for 272 date spans, consistent with [optional LLM extraction](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/entity_indexer.py#L590) being off. |
| [SMAH-CTI](results/smah.json) | All 862 intelligence-bearing sentences survived across 20 reports, including 852 intact in one chunk. All 1,569 other sentences survived too. | Standalone sentence extraction matched 69/499 actor names, 6/569 malware or tool names and 12/985 infrastructure or indicator strings. The external types are broader than the product types. Text retention alone says little about searchability. |
| [EuRepoC](results/eurepoc.json) | From 5,217 rows, 1,562 unique dated claims met the criteria across 866 incidents. All 1,838 SQLite snapshots matched, with zero future claims and complete retention in 83 multi-initiator incidents. | Explicit claims were supplied through the structured API. The study does not test automatic attribution or determine which source is correct. |
| [CTIConnect](results/cticonnect.json) | 333/341 questions retained all requested sources across 54 supplied contexts. One of 158 report instances was guarded. Zero outside-set sources appeared. | These context sets contain no distractors. The [500-character context prefix](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/synthesis_generator.py#L168) included only 1/157 stored bodies in full. Complete-body inclusion is a truncation diagnostic. No answer quality or entailment score was assigned. |

## Where is optimization worthwhile?

**Test SQLite's built-in rank ordering first.** The [paired SQL experiment](results/sql_probe.json)
changed only [the ordering expression](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/sqlite_backend.py#L712)
to [FTS5's rank column](https://www.sqlite.org/fts5.html#sorting_by_auxiliary_function_results).
All **232/232** sampled queries returned identical ordered IDs and scores.
The runner alternated which arm ran first on the same index. On the advisory
sample the median fell from 377 to 222 ms and p95 from 659 to 331 ms. A
separate synthetic case covers filtering. Verify ties, mixed permissions,
concurrent load and target SQLite versions before changing the product.

| [CCRB](results/ccrb.json) separate FTS5 indexes | Documents | Test queries | nDCG@10 | Judged slots | Full test p95 ms | Paired sample p95 ms, released → rank |
|---|---:|---:|---:|---:|---:|---:|
| Techniques | 1,493 | 480 | 0.120 | 36.8% | 44 | 9.3 → 6.7 |
| CVEs | 24,296 | 456 | 0.805 | 27.9% | 474 | 94 → 58 |
| Advisories | 69,369 | 456 | 0.424 | 28.3% | 628 | 659 → 331 |

These **95,158 documents** and **1,392 queries** span three selected
generated-label tracks. The sampled experiment used every sixth test query
in a separate run. Compare durations only within a paired experiment.
Different host contention and query selection affect the full-run figures.

The [publisher's BM25 results](https://huggingface.co/datasets/continuum-oss/ccrb/blob/43e2585f9afaf41844eb120fad25de9c9569fa56/results/bm25_test.json)
for the same test queries report nDCG@10 of 0.182, 0.947 and 0.876 respectively.
The largest gap is on advisory text. Compare tokenization, punctuation,
field weighting and [the first 24 OR terms](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/src/zettelforge/sqlite_backend.py#L697)
one at a time. The published scores are external reference points. Differences
in preprocessing prevent assigning the gap to a single cause.

**Treat general passage ranking separately.** [TREC DL 2020](results/trec.json)
provided 11,386 grades over 54 topics. The test used 50,024 candidate rows for
those topics and ordered each pool using SQLite FTS5. nDCG@10 rose from
0.236 to 0.287 with the shipped eight-passage, 256-character reranker.
Increasing text to 512 characters gave 0.285. Reranking up to 32 passages
gave 0.418, improving 32 topics and hurting eight. Reranker-only p95 increased
from 24 to 146 ms. The direction reversed on full CTI reports.

## What remains unverified?

- [CTI-Rationale v2](results/rationale.json) requires authorized files. The
  adapter was tested on synthetic input only. No span recall is reported.
- [Analyst study](results/pilot.json) lacks blinded, double-reviewed judgments,
  the later campaign-disjoint confirmation set and owner-approved deployment
  budgets. The [protocol](PROTOCOL.md#blinded-analyst-study) defines the import.
- This was one shared Windows host with 16 logical CPUs, Python 3.12.13,
  SQLite 3.50.4, fastembed 0.9.1 and LanceDB 0.42.1. Public tracks overlapped.
  Timing is descriptive. There is no sustained concurrency, durability under
  crash, authenticated service or deployment certification here.
- No external LLM received the input. Generative enrichment and model answer
  quality were outside the measured scope. Real local embedding and ranking
  models were used on paths requiring them. Operational pilot data and
  human-verified grounding remain prerequisites for a production claim.

## Verification

The local Python 3.12 regression run with SQLite, FastEmbed and a mock LLM
passed 1,019 tests, with 34 skipped and 75.62% line coverage. All 44
Spec 004 tests passed, including synthetic grading, metric, policy and
readback checks. Ruff passed on the suite. The controlled checks returned
the same three failures in a separate process. A passing test suite confirms
that the scorer detects these outcomes. It does not clear the release gates.
