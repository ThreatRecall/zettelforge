# 004 — Independent benchmarks and production qualification

Baseline **ZettelForge Community v2.10.0**, commit
`cce4044c401f87b063c0c51462ce54c51c8e9ac5`. This study extends
[Spec 003](../003-cti-memory-integrity/spec.md). It evaluates the released
code without tuning it. The operator authorized noncommercial research.

[Run the suite](../../benchmarks/qualification/PROTOCOL.md) ·
[Read the qualification decision](../../benchmarks/qualification/README.md) ·
[Inspect aggregate evidence](../../benchmarks/qualification/results/inventory.json)

## Decision

Can an analyst retrieve independent supporting sources, distinguish evidence
from co-occurrence and respect handling rules at an acceptable cost? Separate
production outcomes, expert annotations, derived queries and engineering
fixtures. The eight-report regression remains a smoke test. No weighted
score can compensate for losing evidence or exceeding a disclosure ceiling.

## Study design

1. Pin the revision, input files and hashes. Keep corpora, local credentials,
   model caches, prompts and raw outputs outside Git. Record data rights,
   access failures and split selection. Use disposable isolated stores and
   local inference. Do not submit data to a remote model. Never silently
   substitute a mock score for a real model or human judgment.
2. Hold outcomes, gold IDs, rationales, subject names supplied only as
   answers and future decisions out of the inputs. Group exact duplicates,
   campaign relatives and shared evidence when splitting. Follow published
   test partitions where available. Report exclusions, unmapped classes,
   sampling and actual denominators. Treat missing positives as unjudged.
3. Use the unmodified manager for end-to-end recall. Test lower-level
   components separately and label their scope. Use SQLite, local fastembed,
   no generative enrichment and deterministic input order for the primary
   retrieval comparison. Measure ingestion, rejects and retrieval separately.
   Keep source IDs stable through chunking. A source can score once per query.
4. Run each variant on identical inputs. Avoid state contamination from
   reinforcement, cold model startup and uneven query caching. Report
   model, query count, ranking depth, median and p95 wall time, scope and
   host. Report paired changes by query. Do not extrapolate from a single
   host or from a sample to production load.

## Required evidence

| Track | Unit and required evaluation |
|---|---|
| CyberThreat-Eval | Reproduce the 182 distinct article bodies, 306 technique IDs and 1,511 known positive pairs from the frozen release. Query each ID and name separately. Compare FTS5, pure cosine, hybrid and hybrid with the shipped reranker. Report known-positive macro Recall@5/10, MRR@10, hit rate and rare versus common support. Audit the triage release separately. |
| Microsoft GUIDE | Test whether retrieval helps an incident-level classifier against a fixed no-memory baseline. Isolate organizations, exclude the target incident and mask outcome fields. Report macro-F1 and true-positive recall. Perturbed dates preclude operational replay claims. |
| AZERG | Evaluate held-out directed STIX relationships and explicitly unrelated pairs. Distinguish assertions and co-mentions and report mapping coverage. |
| CTI-Rationale v2 | Use the released test reports and adjudicated spans. Score evidence coverage separately from entailment and citation ID checks. Unknown chunks cannot count as negatives. |
| AnnoCTR and SMAH-CTI | Quantify canonical entity linking, date support, retained intelligence-bearing sentences and entity coverage on held-out material. Separate unavailable annotations from incorrect ones. |
| EuRepoC | Test source-attributed, time-bounded claims with competing attributions. Distinguish a persisted explicit claim from a fact inferred automatically. |
| CTIConnect | Audit all multi-document references. Supply the question context for ambiguous wording. Measure source coverage separately from the quality of synthesized answers. |
| CCRB and TREC DL 2020 | Test scale with generated labels and general passage ranking with NIST grades. Identify the selected corpus, candidates, judgments and latency scope. Neither gives production CTI analyst relevance. |
| Controlled invariants | Exercise permitted and denied reads, provenance, explicit supersession, retention, separation of domains and unavailable embeddings. Check citation IDs independently of whether a claim is supported. |
| Blinded analyst pilot | Provide an importable scoring protocol. Require at least 100 authorized de-identified questions, time and access snapshots, pooled top-10 candidates plus analyst sources, two independent reviews blind to system identity, adjudication, graded relevance, citation support, unanswerable cases and agreement. Freeze a later campaign-disjoint confirmation set and report uncertainty by investigation. |

## Qualification and reproducibility

- Report measured, partial and blocked work explicitly. Include a runnable
  command for each adapter, aggregate JSON, metric tests with known answers
  and a source-linked findings report. Tests must run without a network.
- Any unauthorized disclosure or loss of an independent observation in a
  controlled case blocks release qualification. A blocked dataset, missing
  human judgments, unresolved review conflicts, absent confirmation set or
  missing target-host budgets prevents a production pass. No automatic
  release or product optimization is part of this study.
- Compare alternatives by quality and latency together. Before any future
  confirmation run, pre-register acceptable recall loss, coverage, p95
  latency and workload with deployment owners. Require paired confidence
  bounds meeting those limits. Publish failures alongside favorable results.
- Rank follow-up work by measured harm. Distinguish reproduced failures from
  plausible mechanisms and proposals requiring a separate experiment.
