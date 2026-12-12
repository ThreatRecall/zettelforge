# Retrieval measurements for v2.10.0

Measured on 2026-12-11, Ryzen 7 9800X3D under WSL2 Linux, Python 3.11.18,
SQLite 3.54.1, LanceDB 0.42.1 and fastembed 0.9.1. Times are milliseconds
per call on one host. Repeat with your own reports before selecting an index.

## Expected report retrieval

Use the same [harness](cti_source_recall.py) for both versions. From the
tagged checkout with dependencies installed on Linux, run the following.

```sh
baseline=$(mktemp -d)
git archive 3d2dcfe src | tar -x -C "$baseline"
PYTHONPATH="$baseline/src" python benchmarks/cti_source_recall.py
PYTHONPATH="$PWD/src" python benchmarks/cti_source_recall.py
```

We ingested eight fixture reports in separate fresh stores, using local
`nomic-ai/nomic-embed-text-v1.5-Q`, SQLite and exact LanceDB search.
Enrichment and cross-encoder reranking were off. Each of the 20 questions
has one expected source. After one warmup pass, three passes produced 60
timed queries at k=3. Repeats do not increase the number of unique questions.

| Version | Expected source first | In top three | p50 | p95 |
|---|---:|---:|---:|---:|
| 2.9.0 | 85% | 85% | 6.88 | 7.89 |
| 2.10.0 | 100% | 100% | 7.56 | 8.80 |

The expected source ranked first for three more questions. Median latency
increased by 0.68 ms on this small fixture. This measures source presence.
It cannot establish answer accuracy, analyst relevance on new reports, or
end-to-end speed at production scale.

## Synthetic index measurements

Run `python benchmarks/cti_index_cost.py`. Both comparisons use five warmup
queries. They isolate storage work and exclude model inference.

| Workload | Index | p50 | p95 | Agreement with baseline |
|---|---|---:|---:|---|
| Recent 200, 50 calls | Domain | 63.975 | 73.817 | Baseline |
| Recent 200, 50 calls | Domain and descending time | 0.614 | 0.656 | Identical ordered IDs |
| Cosine top 10, 100 queries | Exact | 5.448 | 6.010 | Baseline |
| Cosine top 10, 100 queries | IVF_FLAT | 2.217 | 2.407 | 90.4% recall@10 |

SQLite held 100,000 in-memory rows, 75,000 in the requested domain.
The composite index avoids a temporary sort. This improvement applies to
the bounded SQL query only. The vector test used 10,000 independent
768-dimensional random vectors, 100 partitions and default probing.
Approximation missed 96 of 1,000 exact neighbor positions in aggregate.
Exact search stays the default. The optional rebuild threshold should
reflect acceptable recall loss on representative queries, including
rare aliases and high-value indicators.
