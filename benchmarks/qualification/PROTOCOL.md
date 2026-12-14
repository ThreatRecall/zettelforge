# Reproducing Specs 004 through 007

The [runner](run.py) supports the tagged [v2.10.0 release](https://github.com/ThreatRecall/zettelforge/tree/v2.10.0)
and v2.11.0 through v2.13.1 source. [Spec 004](../../specs/004-independent-benchmarks/spec.md)
defines the [baseline](README.md). [Spec 005](../../specs/005-evidence-integrity/spec.md)
defines the [candidate comparison](results-2.11/README.md). [Spec 006](../../specs/006-decision-memory/spec.md) adds a
[paired v2.11.0 and v2.12.0 run](results-2.12/README.md) and a separate
controlled replay benchmark. [Spec 007](../../specs/007-decision-mcp-relations/spec.md)
adds the [v2.12.0 and v2.13.0 comparison](results-2.13/README.md), stdio MCP
checks and an ATT&CK description probe. Only aggregate data belongs in Git.

[Spec 008](../../specs/008-entity-resolution-precision/spec.md) proposes
an additional [blinded relationship study](../../specs/008-entity-resolution-precision/review-protocol.md).
Its [worksheet](../../docs/assets/relationship-review.csv) supports a manual
pilot. No current runner command ingests it. Keep it separate from the
search pilot, original AZERG score, ATT&CK diagnostic and archived inventories.

## Run

The v2.13.1 commands below produce new measurements. For the archived
v2.13.0 comparison, use the [Spec 007 snapshot](https://github.com/ThreatRecall/zettelforge/commit/005c8e104ef4d8dcfd56a80ca9e85551bde6ea06)
in a separate checkout and follow the [paired instructions](results-2.13/README.md#reproduction).
The v2.13.0 tag includes later web and telemetry changes.

From the repository root, in a fresh Python 3.12 environment with the
`v2.10.0` Git tag available, install the project in editable mode. For the
measured environment, use fastembed 0.9.1, lancedb 0.42.1 and pyarrow 26.0.1.
The first run needs network access for the pinned public inputs and model weights.
Set `HF_HUB_OFFLINE=1` for a populated model cache. Use the research option only
for noncommercial research with permission to use all selected datasets.

```sh
python -m pip install -e ".[dev]" fastembed==0.9.1 lancedb==0.42.1 pyarrow==26.0.1
python -m pytest tests -q -k "spec004 or spec005 or spec006 or spec007 or decision or consolidation"
python -m benchmarks.qualification.run --data ../zf-data --output ../zf-candidate --noncommercial-research
python -m benchmarks.qualification.compare benchmarks/qualification/results-2.13/baseline ../zf-candidate --output ../zf-deltas.json
python -m benchmarks.qualification.decisions --expect-version 2.13.1 --output ../zf-decisions.json
python -m benchmarks.qualification.decision_mcp --expect-version 2.13.1 --output ../zf-decision-mcp.json
python -m benchmarks.qualification.attack_relations --expect-version 2.13.1 --data ../zf-attack --output ../zf-attack-relations.json
```

For a fresh v2.12.0 baseline use the [paired instructions](results-2.13/README.md).
For the earlier comparison use the [v2.11.0 baseline instructions](results-2.12/README.md).
Keep the history containing `e289768`, `826ff36` and the `v2.10.0` tag.
To repeat the earlier v2.10.0 to v2.11.0 comparison use
`python -m benchmarks.qualification.compare benchmarks/qualification/results benchmarks/qualification/results-2.11 --output ../zf-previous.json`.

To remeasure the original baseline, use a separate clean clone at tag `v2.10.0` and a separate
virtual environment. Copy only this branch's `benchmarks/qualification` directory
into that clone, install the released checkout in editable mode with the same
dependencies, then run the suite with a new output directory. The product guard
checks the tag, tracked package, metadata and default configuration. Do not replace
the committed [original inventory](results/inventory.json).

The comparison expects the 14 public or controlled measurements. If both runs
include authorized CTI-Rationale results, it compares chunk and quote recall on
the same pinned sample. A single available run is listed under `unpaired`. It verifies result hashes, product identity, sample counts, pinned
inputs and model settings. Deltas are candidate minus baseline. A negative latency
delta means a shorter observation. A null delta means a measurement is missing.
An authorized analyst study is inventoried separately as partial until independent
review. Neither the CLI nor a completed comparison grants production approval.

Each adapter runs in its own process. Add `--tracks` and any space-separated
names from the table for a subset. The runner checks the tag, tracked product
source, default config and imported package path. It strips inherited product
overrides, runs sequentially and keeps inputs and process logs outside Git.
Use a new results directory per run. Inspect `inventory.json` for omitted and
unverified work and for invariant failures. The process exit status indicates
whether measurement succeeded. A successful invocation cannot authorize
release. A checksum failure or unexpected exception stops the run. Rebuilding
an inventory with `--inventory-only` hashes existing output without running it.

| Track | Inputs and evidence |
|---|---|
| `invariants` | Synthetic policy grid, historical reads, provenance, outages, forced write collision and citation semantics. |
| `cyber`, `cyber_repeat`, `cyber_chunks`, `cyber_probe` | [CyberThreat-Eval](https://huggingface.co/datasets/xse/CyberThreat-Eval), MIT on the card. The [paper](https://arxiv.org/html/2603.09452v1) describes the annotations. Technique lookup is a derived task. |
| `guide` | [Microsoft GUIDE](https://www.kaggle.com/datasets/Microsoft/microsoft-security-incident-prediction), CDLA-Permissive-2.0. The [public aggregation](https://github.com/salma-1212/poc-soc-triage/blob/f7eb79f0543ab4a5de33aa3b9bee5573ee153b0b/01_extract_and_simulate.py) is grade and organization stratified. |
| `azerg` | [QCRI AZERG](https://huggingface.co/datasets/QCRI/AZERG-Dataset), Apache-2.0. Use the consolidated and directed T3 test labels. |
| `annoctr` | [Bosch AnnoCTR](https://github.com/boschresearch/anno-ctr-lrec-coling-2024), CC BY-SA 4.0. Reconstruct specialized test reports from tokens. |
| `smah` | [SMAH-CTI](https://github.com/davidmohaisen/SMAH-CTI), CC BY-NC 4.0 data. Use published test report IDs. |
| `eurepoc` | [EuRepoC attribution v1.3](https://zenodo.org/records/14965395), CC BY-NC 4.0. Replay the dated subset as structured claims. |
| `cticonnect` | [CTIConnect](https://github.com/peng-gao-lab/CTIConnect/tree/554797d69a51147f1f98fad7198cb2d2b183d0e9), CC BY 4.0 data. Use the supplied report sets and preprocessed text. |
| `ccrb`, `sql_probe` | [CCRB](https://huggingface.co/datasets/continuum-oss/ccrb) has [generated queries and judgments](https://huggingface.co/datasets/continuum-oss/ccrb/blob/43e2585f9afaf41844eb120fad25de9c9569fa56/scripts/build_queries_and_qrels.py). Apache-2.0 covers original materials. Respect the per-source terms. Selected tracks cover structured techniques, CVEs and advisory text. |
| `trec` | [TREC DL 2020](https://trec.nist.gov/data/deep2020.html), [passage candidates](https://microsoft.github.io/msmarco/TREC-Deep-Learning-2020.html) and [mirror of NIST grades](https://huggingface.co/datasets/dmrau/trec_dl20-qrels/tree/2e1a1ff81bed6a4bac2a243b836845ba230115d5). [MS MARCO terms](https://microsoft.github.io/msmarco/) specify noncommercial research. |
| `rationale` | [CTI-Rationale v2](https://huggingface.co/datasets/EbruResul/CTI-Rationale) requires access. CC BY 4.0 annotations, underlying text rights separate. The adapter only reads authorized local files. |
| `pilot` | Authorized, de-identified judgments in the format below. Never commit this input or the assessment key. |

The suite does not redistribute the underlying data. Each measured public track
records the URLs, revisions or file hashes in its JSON. TREC uses the pinned
mirror because the direct grades download was inaccessible during this run.
A dataset license does not establish rights to republish third-party text.

## Measurement rules

- Use the SQLite backend of the version under test. The manager uses actual local Nomic
  embeddings and the configured MiniLM cross-encoder where enabled. Disable
  generative enrichment, LLM-based named entity extraction and remote fallback.
  A mock generator allows inspection of source selection. No generated answer
  is scored. Local audit logs may contain query text. Keep them private.
- In CyberThreat-Eval, hash trimmed bodies, reject contradictory duplicates,
  union distinct technique IDs and exclude all labels from note content.
  Use the technique ID or its published name as the entire query. Triage scores
  are a separate coverage audit. No fitting or random report split is involved.
- Run sorted queries on a separate SQLite copy per arm and query form with
  a common vector index. Clear the embedding cache and execute an unscored
  warm-up. Access and reinforcement can accumulate *within* each replay.
  IDs and timestamps generated by the product can vary. Wall times use
  `perf_counter`, median and nearest-rank p95. Each timed query runs once
  per arm. A component timing excludes some manager work.
- Score the first ten returned notes, keeping the first occurrence of each
  source without backfilling. A hit is a known positive report. Average the
  per-query fraction recovered at five and ten. MRR@10 is the mean reciprocal
  rank of the first hit, with zero for a miss. Singletons have one known
  positive, common queries have five or more. Missing pairs are unjudged.
  Paired comparisons use queries in the same order in both arms.
- Repeat the full-article run in a fresh process. Compare the five quality
  metrics across both query forms, four retrieval modes and all four groups.
  Use the original run for the primary table. The passage variant uses
  `remember_chunked` with a 1,000-character target. Separate exploratory
  runs vary query wording, reranking depth and FTS ordering.
- If a passage run stops after the final write, the `cyber` adapter accepts
  `--chunk-size 1000 --resume-from PATH` with a trusted, complete local
  benchmark store. It copies the SQLite snapshot, vector index and entity
  index into disposable storage. Verify all 1,509 timing events, exact
  identity sets across indexes, and every ordered article after whitespace
  normalization. No ingestion wall time is inferred on a resumed run.
  A fresh run uses the ordinary `cyber_chunks` track.
- Use linear gain for TREC and analyst nDCG@10, exponential gain for CCRB.
  Discount position *r* by log2(*r* + 1). The ideal ranking uses all available
  judgments for the query. Unjudged items receive zero gain. Report the
  fraction of ten slots judged and use grades 2 and 3 for binary relevance.
- For CTI-Rationale, place `cti_rationale_chunks_v2.jsonl`,
  `cti_rationale_gold_v2.jsonl` and `report_split.csv` under
  `DATA/rationale/` only with appropriate access. Check the Git blob IDs,
  100 reports, 15 test reports, 4,494 chunks and 1,740 mappings. Compare
  within-report chunk hits with correct-chunk quotes containing the verbatim
  evidence span. The schema has only been exercised with synthetic fixtures.

## Spec 007 controls and relationship scoring

- Run [decision MCP](decision_mcp.py) against an isolated existing journal
  over stdio. Verify both tool inventories, scope enforcement, current
  restrictions, historical behavior and unchanged evidence. Treat unsupported
  features as unavailable. Time warmed requests separately from startup.
- [AZERG](azerg.py) stores one note per test passage and scores directed
  relationships from the graph after readback. Keep the T3 mapping, order,
  eligibility and normalization fixed. Count suggestions together with
  assertions, giving exact source assertions priority. Report other or
  unjudged predictions separately. A missing judged denominator gives null
  precision. Verify each candidate’s method, digest and character bounds
  against the original passage for its stored note. Test live markings in
  the separate access controls. The match criterion requires at least one
  correctly mapped candidate. Reject explicit negative hits, invalid evidence
  and incomplete readback. Repeated development runs are disclosed with the
  [results](results-2.13/README.md). Preserve the test labels for scoring only.
- [ATT&CK descriptions](attack_relations.py) use the vocabulary builder's
  pinned Enterprise ATT&CK 20.1 file. Score active intrusion-set to software
  `uses` links with visible prose, after removing citations and link URLs.
  Resolve only unique names or aliases within each endpoint family in the
  scorer. Report the result without alias expansion too. The parser receives
  no STIX IDs or answer keys. This positive-only diagnostic shares vocabulary
  with the product and cannot replace AZERG or establish precision.
- The two supplemental probes and journal checks have separate receipts.
  The common inventory retains its original 16 tracks. Inspect failures
  even when the runner or comparison process exits successfully.

## Candidate instrumentation

The v2.11.0 aggregate results use the original inputs, split, query order and
scoring functions. The following additions leave the historical controls intact.

- A normalized SHA-256 fingerprint covers the package source, bundled text data,
  project metadata and default config. Each measured result carries this identity.
  When scheduling subsets independently, use separate output directories and
  assemble exactly one file per track. Recompute the inventory with the runner's
  `--inventory-only` option in the same clean source checkout.
- Check the new citation status with the independent retrieval set. Probe forged
  self-reported sources separately. CTIConnect compares returned offsets with
  the exact stored note. Its single-report complete-body diagnostic has no query.
- Repeat EuRepoC cutoffs after reopening SQLite and the compatibility graph.
  The SQL experiment compares the original sort expression and rank ordering
  using the same build's eligibility predicates for both arms.
- TREC preserves the original prefix arm and reports query-aware excerpts
  separately. The wider and longer arms remain diagnostic only.
- The candidate batches LanceDB writes. Per-note vector timings count queue work.
  Use wall time for complete ingestion. The resumed baseline lacks a chunk wall
  timer, so a chunk speedup cannot be calculated from those logs.

The supplemental vector write probe has no public corpus dependency. In each
editable checkout with the benchmark overlay, run the following in a fresh
process with local storage. Choose a distinct output name for each version.

```sh
python -m benchmarks.qualification.write_probe --output ../writes.json
```

The probe verifies all fields of 64 precomputed synthetic vector rows per
trial. It times the per-row write path in both builds and the batch path on
the candidate. The probe and baseline invariant replay are supplementary
artifacts outside the 16-track inventory.

## Blinded analyst study

Collect at least 100 authorized pilot questions, including unanswerable cases,
disputed attributions, aliases and corrections. Freeze the query, corpus snapshot,
time, access rules and eligibility decisions in the research environment. Use
two predeclared systems per comparison. Pool each system's top ten distinct
eligible sources and the analyst's additional sources. Randomize the pool,
hide rank and system identity and collect two independent judgments from
analysts outside development. Resolve disagreement with a third reviewer.
Grade 0 means irrelevant, 1 background, 2 supporting and 3 decisive.

Store one JSON object per line in `DATA/pilot/reviews.jsonl`. This formatted
example is synthetic. Opaque IDs must remain stable across phases. The importer
does not need question text, answer text, evidence text or analyst identities.

```json
{
  "phase": "pilot", "id": "q1", "campaign": "c1", "investigation": "i1",
  "authorized": true, "blinded": true, "snapshot": "frozen-1",
  "as_of": "2025-01-02T00:00:00Z", "ceiling": "GREEN", "answerable": true,
  "analyst_sources": ["s1"],
  "reviews": {
    "s1": {
      "available_at": "2025-01-01T00:00:00Z", "tlp": "CLEAR", "eligible": true,
      "votes": {"r1": 2, "r2": 3}, "resolved": 3, "adjudicator": "r3"
    }
  },
  "runs": {
    "baseline": {"top": [], "ms": 20, "abstain": true, "claims": []},
    "candidate": {
      "top": ["s1"], "ms": 25, "abstain": false,
      "claims": [{"citations": ["s1"], "supported": true}]
    }
  }
}
```

Use a timezone offset. Valid ceilings and markings in ascending order are
`CLEAR`, `GREEN`, `AMBER`, `AMBER+STRICT`, `RED`. The external review must
check the actual sharing rules and frozen eligibility, beyond this ordered
ceiling. Record every claim including those without citations. The support
flag is the independent adjudication of whether the cited passages support
that claim. An abstention has no claims. Require complete pooled judgments,
distinct reviewers, resolved conflicts, eligible sources, and citations in
the corresponding returned list. Treat a pool without grade 2 or 3 as
unanswerable only when the analyst agrees. Reject inconsistent records.

Score answerable questions separately from correct abstention. Report exact
pre-adjudication agreement, judged counts and the fraction of all claims
supported. Missing denominators are null. For paired quality differences,
resample whole investigations 2,000 times with seed 4 and use percentile
bounds. Require multiple investigations for an interval. Use pilot variance
to size a later `confirmation` phase with no shared campaign, investigation
or reviewed source. Before revealing its labels, freeze systems, thresholds,
minimum evidence coverage, latency budget, target hardware and load.
Verify authorization, reviewer independence, blinding, snapshot integrity,
confirmation size and all release gates outside this importer.
