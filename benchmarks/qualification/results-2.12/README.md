# v2.12.0 decision memory and v2.11.0 comparison

**The new journal recovered the expected evidence at every tested cutoff.** All
20 controlled decision checks passed. Across 14 common tracks the two fresh
runs agreed on all 263 non-timing values in the comparison. These include
repeated measurements, source counts and diagnostic slices. They are neither
263 independent tests nor a measurement of analyst performance.

[Spec 006](../../../specs/006-decision-memory/spec.md) ·
[Candidate inventory](inventory.json) · [Fresh baseline inventory](baseline/inventory.json) ·
[All deltas](deltas.json) · [Earlier comparison](../results-2.11/README.md)

## The new behavior

An analyst closed a case on Wednesday using a recorded policy exception.
On Friday a correction moved the end of the exception back to Tuesday.
The original verdict is still inspectable under current restrictions. The
corrected projection has no valid exception for Wednesday. Precedent search
now excludes the case.

| Controlled check | [v2.11.0](baseline/decisions-2.11.json) | [v2.12.0](decisions-2.12.json) |
|---|---|---|
| Legacy same-ID edge lookup for Wednesday, before and after correction | 1 then 0 on SQLite and JSONL | 1 then 0 on both |
| Reviewed decision replay | Unavailable | 20/20 passed |
| Effective time × knowledge time | Unavailable | 49/49 exact revision sets, zero future revisions |
| Historical replay latency | Unavailable | 100 warmed calls, p50 1.10 ms and p95 2.43 ms |
| Simulated source reconciliation | Unavailable | Fresh at 46 hours, stale at 73 hours for a 72-hour interval |

The [probe](../decisions.py) exercises a synthetic case, typed traversal,
out-of-order corrections, competing writes with a clock tie, repeated delivery,
retraction, reversal, reopening, two stores with identical IDs, changed
access, unavailable embeddings and missing or conflicting sources. Simulated
ages exercise policy logic. A separate [restart test](../../../tests/test_decision_restart.py)
opens the journal after the writer process exits. The elapsed times describe one small journal.
Larger graphs, concurrent readers and real feed delivery need separate tests.

The [consolidation regression](../../../tests/test_consolidation_race.py) pauses
between enumeration and promotion. It edits an expiry, a marking, a supersession
and a source text, deletes one note and leaves one unchanged. The v2.11.0 engine
reported six promotions. The candidate promoted just the unchanged note and
preserved every edit and the deletion. This race surfaced during local testing.
The existing 32 controls alone did not detect it.

## Common workloads

The original [32 invariants](invariants.json) and 100 access decisions across
four paths passed on both versions, with zero disclosure, unexpected result or
miss. Each inventory contains all 16 tracks. [CTI-Rationale](rationale.json)
and [blinded analyst judgments](pilot.json) remain unverified on both.

CyberThreat-Eval used the same 182 reports and 306 queries per form. Recall@10
is mean recall against known report labels. The same report can satisfy many
queries, and unlabelled reports may also be relevant. The table uses reranking.

| Workload | v2.11.0 Recall@10 | v2.12.0 Recall@10 | v2.11.0 p95 | v2.12.0 p95 |
|---|---:|---:|---:|---:|
| [Full reports, technique ID](cyber.json) | 18.87% | 18.87% | 161.4 ms | 143.8 ms |
| [Full reports, technique name](cyber.json) | 19.19% | 19.19% | 196.8 ms | 176.7 ms |
| [Full reports, repeat, technique ID](cyber_repeat.json) | 18.87% | 18.87% | 363.9 ms | 90.8 ms |
| [Full reports, repeat, technique name](cyber_repeat.json) | 19.19% | 19.19% | 330.2 ms | 80.4 ms |
| [Chunked, technique ID](cyber_chunks.json) | 20.80% | 20.80% | 261.5 ms | 83.6 ms |
| [Chunked, technique name](cyber_chunks.json) | 20.54% | 20.54% | 97.9 ms | 93.0 ms |

The [depth probe](cyber_probe.json) reproduced name Recall@10 of 21.32% at
depth 32. The ordinary depth stayed at eight. Both [chunked runs](cyber_chunks.json)
retained 182 sources and 1,509 notes. Ingestion took 1,031.5 s and 888.5 s in these runs.
A larger candidate pool can improve retrieval at extra cost. Use independent
analyst judgments to choose the operating point.

| Other public or controlled evidence | Result in both runs |
|---|---|
| [EuRepoC](eurepoc.json) | 1,562 structured claims retained, all 1,838 reopened cutoffs exact in both stores, zero future claims |
| [CTIConnect](cticonnect.json) | 1,007/1,007 quote offsets exact, all requested sources retained on 333/341 questions |
| [AnnoCTR](annoctr.json) | 114/272 dates matched |
| [SMAH-CTI](smah.json) | 18.84% threat-actor recall, 1.19% technique-ID recall |
| [AZERG](azerg.json) | 0/243 directed triples recovered. Abstention also produced zero assertions on 73 explicit negatives. |
| [CCRB](ccrb.json) | ATT&CK, CVE and advisory nDCG@10 of 0.1202, 0.8049 and 0.4241 |
| [SQL ordering](sql_probe.json) | 232/232 ordered results and scores identical across the two sort expressions |
| [TREC DL 2020](trec.json) | Prefix nDCG@10 of 0.286666, query-aware excerpts 0.286751 and wider pool 0.418369 |
| [GUIDE](guide.json) | Incident macro-F1 0.8701 with memory and 0.8637 without. The organization-bootstrap interval for the gain includes zero. |

The [vector write control](writes-2.12.json) compares 64 precomputed vectors.
The [baseline](baseline/writes-2.11.json) measured median single-write and
two-batch times of 3,524 and 88 ms. The candidate measured 2,114 and 51 ms.
This excludes embedding and graph work. CCRB advisory p95 measured 384.6 ms and 339.3 ms.
GUIDE p95 measured 69.9 ms and 104.1 ms. All timing pairs list the baseline first.

**Timing caveat.** Workloads ran concurrently on a shared 16-logical-CPU
Windows host. The baseline also overlapped development trials. The degree
of contention varied across the two runs. Timing differences cannot establish
a product speedup, a regression or a deployment budget. Interpret the
94 timing values separately from quality and count comparisons.

## Reproduce the comparison

We used Python 3.12.13, SQLite 3.50.4, FastEmbed 0.9.1 and LanceDB 0.42.1.
The manager used local Nomic embeddings with MiniLM for reranking where
enabled. Enrichment and external generation were disabled. See the
[protocol](../PROTOCOL.md) for input provenance, noncommercial research
terms, configuration and the independent review procedure.

- The v2.11.0 baseline is [commit 826ff36](https://github.com/ThreatRecall/zettelforge/commit/826ff366694351e7e64e74659ba2f5bbbed1dc78).
  Its original runner records its own parent, v2.10.0, in the `baseline`
  field. Its source fingerprint matches the [archived run](../results-2.11/inventory.json).
- The v2.12.0 product was measured at [f269f11](https://github.com/ThreatRecall/zettelforge/commit/f269f11cb37edd6cc83762a7cf0b2c9d29835271).
  The [comparison](deltas.json) includes both source digests. The runner checks
  tracked product files, package version, configuration and import location.
  Each inventory hashes the track receipts. Supplemental decisions and write
  probes carry the same product digests and sit outside the 16-track inventories.

Run in a clean candidate checkout with full Git history, the protocol's
dependencies and authorized noncommercial research inputs. Keep generated
data outside Git. Use the same Python environment in both commands. The
following POSIX example selects the pinned product for the standalone
decision control without replacing the candidate runner.

```sh
git clone . ../zf-211
git -C ../zf-211 checkout --detach 826ff366694351e7e64e74659ba2f5bbbed1dc78
(
  cd ../zf-211
  export PYTHONPATH="$PWD/src"
  python -m benchmarks.qualification.run --data ../zf-data --output ../out211 --noncommercial-research
  python -m benchmarks.qualification.write_probe --output ../out211/writes-2.11.json
)
PYTHONPATH="$PWD/../zf-211/src" python -m benchmarks.qualification.decisions --expect-version 2.11.0 --output ../out211/decisions-2.11.json
python -m benchmarks.qualification.run --data ../zf-data --output ../out212 --noncommercial-research
python -m benchmarks.qualification.write_probe --output ../out212/writes-2.12.json
python -m benchmarks.qualification.decisions --expect-version 2.12.0 --output ../out212/decisions-2.12.json
python -m benchmarks.qualification.compare ../out211 ../out212 --output ../out212/deltas.json
python -m pytest tests/test_consolidation_race.py -q
```

To check the negative control, run the same regression test with
`PYTHONPATH="$PWD/../zf-211/src"`. The v2.11.0 assertion fails with six
promotions instead of one. For parallel track groups use separate logs and
output folders, then collect the track JSON files per version and run
`benchmarks.qualification.run` with `--inventory-only` in the matching checkout.
Never combine measurements from different source digests.

**Production qualification remains open.** The replay fixture demonstrates
mechanics. It does not establish a reduction in missed contradictions, review
time or overturned decisions. The next evaluation needs independently judged
cases, a later confirmation set, support review and agreed deployment budgets.
