---
title: "Reproduce the Published Benchmarks"
description: "Run the CTI Retrieval, LOCOMO, MemPalace, RAGAS, and CTIBench benchmarks locally and compare your numbers against the published report."
diataxis_type: "how-to"
audience: "Researcher / Benchmark reviewer"
tags: [benchmarks, reproducibility, cti, locomo, ragas, ctibench]
last_updated: "2026-12-14"
version: "2.13.1"
---

# Reproduce the Published Benchmarks

Every benchmark referenced in [BENCHMARK_REPORT.md](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/BENCHMARK_REPORT.md)
ships as an adapter script in `benchmarks/`. This guide shows how to
run each one against a fresh install and compare your results.

## Prerequisites

- A clone of the repo (the benchmarks live under `benchmarks/`, not in
  the installed package).
- `pip install -e .[dev]` from the repo root.
- Optional: Ollama running locally if you want to reproduce the v2.1.1
  LOCOMO 22 % result with a cloud judge.

## Shared setup

```bash
git clone --branch v2.13.1 https://github.com/ThreatRecall/zettelforge.git
cd zettelforge
python -m venv .venv && source .venv/bin/activate
pip install -e .[dev]
```

## Independent public benchmarks

The [qualification report](../reference/qualification.md) compares the
[Spec 007 snapshot](https://github.com/ThreatRecall/zettelforge/commit/005c8e104ef4d8dcfd56a80ca9e85551bde6ea06)
with a fresh 2.12.0 run. The v2.13.0 tag also contains later web and telemetry
changes. To reproduce the archived candidate, install the linked snapshot in
a separate checkout and use the [paired instructions](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.13/README.md#reproduction).
The v2.13.1 commands below produce new measurements. Record the exact commit
for a new comparison. Run from a clean checkout with Git tags, the editable
package and the dependencies in the [protocol](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/PROTOCOL.md).
Keep the input directory outside the repository. A minimal controlled run is available without research corpora.

```bash
python -m benchmarks.qualification.run --data ../zf-data --output ../zf-check --tracks invariants
```

For authorized noncommercial research, run all tracks and compare the two inventories.

```bash
python -m benchmarks.qualification.run --data ../zf-data --output ../zf-candidate --noncommercial-research
python -m benchmarks.qualification.compare benchmarks/qualification/results-2.13/baseline ../zf-candidate --output ../zf-deltas.json
```

The comparison expects the public evidence set. The runner records missing restricted data and analyst judgments as unverified.
Review `failed_checks`, `omitted`, `partial` and `unverified` before interpreting deltas. A completed run alone cannot certify a deployment.

## Directed relationships in v2.13.1 source

Inspect `azerg.json` for judged matches, explicit negatives and candidate
evidence. The separate ATT&CK probe uses descriptions of published group
and software links. It measures recall on positives only. Keep its results
separate from the AZERG requirement.

```bash
python -m benchmarks.qualification.attack_relations --expect-version 2.13.1 --data ../zf-attack --output ../attack-relations.json
```

### Independent relationship judgments in Spec 008

The two public probes cannot estimate precision across all displayed
suggestions. The [manual review guide](judge-relationship-precision.md)
describes the proposed study and includes a blank worksheet. Keep completed
votes private. The current runner has no importer for these votes. Its
`pilot` track measures analyst search relevance and citation support.

## Decision replay and MCP in v2.13.1 source

Run the controlled scenario with synthetic evidence. It uses temporary stores,
a simulated clock and no hosted service.

```bash
python -m benchmarks.qualification.decisions --expect-version 2.13.1 --output ../decisions.json
python -m benchmarks.qualification.decision_mcp --expect-version 2.13.1 --output ../decision-mcp.json
```

Check `failed_checks` as well as the grid of effective and knowledge times.
See the [paired run instructions and results](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/qualification/results-2.13/README.md)
to reproduce v2.12.0 controls. Both versions include the journal. Only the
candidate has the restricted MCP reader. Blinded analyst judgments remain outstanding.

## Source retrieval and storage cost in v2.10.0

Run the following from the tagged checkout. Both scripts print results to the terminal.

```bash
python benchmarks/cti_source_recall.py
python benchmarks/cti_index_cost.py
```

The first script needs a working local fastembed model. It compares retrieved
source IDs with 20 labeled questions. The second uses synthetic data to
measure SQLite ordering and the cost of approximate vector search. See the
[comparison with v2.9.0](https://github.com/ThreatRecall/zettelforge/blob/v2.10.0/benchmarks/cti-2.10.md)
for the baseline command and parameters.

The historical benchmarks below use separate scoring methods.

## 1. CTI Retrieval (domain benchmark)

```bash
python benchmarks/cti_retrieval_benchmark.py
# writes benchmarks/cti_retrieval_results.json
```

Published reference: **75.0 %** accuracy, p50 620 ms over 8 reports / 20 queries.

## 2. LOCOMO (ACL 2024)

```bash
# Baseline with the local llama-cpp judge
python benchmarks/locomo_benchmark.py

# v2.1.1 cloud-judge run (requires Ollama + a suitable model pulled)
LLM_JUDGE=ollama python benchmarks/locomo_benchmark.py
```

Published references: **18.0 %** with the local judge, **22.0 %** with
the Ollama cloud judge. Both runs emit `benchmarks/locomo_results.json`.

## 3. MemPalace comparison

```bash
python benchmarks/mempalace_benchmark.py
# writes benchmarks/mempalace_results.json
```

Published reference: MemPalace 26.0 % vs ZettelForge 18.0 % on LOCOMO.

## 4. RAGAS retrieval quality

```bash
python benchmarks/ragas_benchmark.py
# writes benchmarks/ragas_results.json
```

Published reference: **78.1 %** keyword presence.

## 5. CTIBench ATE (NeurIPS 2024)

```bash
python benchmarks/ctibench_benchmark.py
# writes benchmarks/ctibench_results.json
```

Published reference: **F1 = 0.146** (v2.2.0, after fixing the ingestion
pipeline and dropping ICS matrix noise). The v2.0.0 result was
**F1 = 0.000** — see [BENCHMARK_REPORT §5](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/BENCHMARK_REPORT.md)
for the methodology change.

## 6. MemoryAgentBench (ICLR 2026, optional)

```bash
python benchmarks/memoryagentbench.py
# writes benchmarks/memoryagentbench_results.json
```

Requires a cloud-grade judge (we used `nemotron-3-super:cloud` via
Ollama). Expect a day-scale run on larger splits.

## Interpreting differences

If your numbers differ from the published ones, check:

- **LLM backend** — local llama-cpp runs will underperform cloud
  judges on LOCOMO by a wide margin (see
  [BENCHMARK_REPORT §6](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/BENCHMARK_REPORT.md)).
- **Embedding dimensions** — all published runs use 768-dim
  `nomic-embed-text-v1.5-Q`. Switching to another embedding changes
  vector space. Stop clients before following the [offline rebuild guide](configure-lancedb.md).
- **Backend** — SQLite vs a lingering JSONL data directory changes
  entity-index behaviour. Ensure `ZETTELFORGE_BACKEND=sqlite` (the
  v2.2.0 default).
- **Governance** — record the policy in effect and any rejected fixtures
  alongside the scores.

## Related

- [BENCHMARK_REPORT.md](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/BENCHMARK_REPORT.md) — full methodology and published numbers
- [LOCOMO_BENCHMARK_COMPARISON.md](https://github.com/ThreatRecall/zettelforge/blob/master/benchmarks/LOCOMO_BENCHMARK_COMPARISON.md) — head-to-head vs MemPalace / Mem0 / LangMem
