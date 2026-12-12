# Decision review and relationship extraction in v2.13.0

**The read-only MCP profile passed all 19 controlled checks. Relationship
extraction improved on ATT&CK descriptions and missed the AZERG requirement.**
Production qualification remains open. Keep candidate edges subject to review.

[Spec 007](../../../specs/007-decision-mcp-relations/spec.md) ·
[Fresh baseline](baseline/inventory.json) · [Protocol](../PROTOCOL.md) ·
[Earlier comparison](../results-2.12/README.md)

## Can a reviewer inspect a case without ordinary note access?

| Controlled measurement | v2.12.0 | v2.13.0 |
|---|---:|---:|
| [Restricted MCP](decision-mcp-2.13.json) | [Unavailable](baseline/decision-mcp-2.12.json) | 19/19 passed |
| [Python journal](decisions-2.13.json) | [20/20](baseline/decisions-2.12.json) | 20/20 |
| Effective and knowledge time pairs | 49/49 exact | 49/49 exact |
| Future revisions returned | 0 | 0 |
| Python replay p50 / p95 | 0.957 / 1.050 ms | 0.966 / 1.183 ms |
| MCP replay p50 / p95 | Unavailable | 2.065 / 5.659 ms |

The [stdio scenario](../decision_mcp.py) uses four synthetic cases. It
checks tool discovery, current policy, a correction, a pinned historical
view, revision history, typed traversal and a precedent. It denies an
ordinary write, a caller-supplied access override and a revoked source
during an open session. It also checks the journal after initial reads.
Each timing covers 100 warmed calls. The MCP measurement includes JSON-RPC
serialization and local process communication. Startup is excluded.

The older server ignores the decision settings and can expose ordinary
tools. Confirm the version and exact restricted tool list before connecting
a reviewer. [Set up a dedicated reader](../../../docs/how-to/review-decisions-over-mcp.md).

## What did the parser recover?

| Measurement | v2.12.0 | v2.13.0 |
|---|---:|---:|
| [ATT&CK group-to-software USES](attack-relations-2.13.json) | [2/158](baseline/attack-relations-2.12.json) | 84/158 |
| Same descriptions, without scorer alias expansion | 2/158 | 83/158 |
| [AZERG mapped directed triples](azerg.json) | [0/243](baseline/azerg.json) | 0/243 |
| AZERG explicit negatives predicted | 0/73 | 0/73 |
| AZERG unjudged suggestions | 0 | 25 |
| AZERG valid candidate evidence | No candidates | 25/25 |
| AZERG passages stored and read back | 108/108 | 108/108 |

### ATT&CK descriptions

The [supplemental scorer](../attack_relations.py) uses the pinned
[Enterprise ATT&CK 20.1 data](https://github.com/mitre-attack/attack-stix-data/blob/f59b03ecf828579d5f9e93683ce25b7e2e5fd9d7/enterprise-attack/enterprise-attack-20.1.json).
Of 1,166 active group-to-software links, 1,003 had only citations and five
had no description. The extractor received the remaining descriptions
without link destinations, citations or STIX relationship fields. The
scorer compared directed names, accepting unique aliases within each
endpoint family. It did not score type accuracy, storage or retrieval.

Recall rose from 1.27% to 53.16% (+51.90 percentage points using unrounded
values). Both original assertions matched and 82 additional links matched
through candidates. Two more predictions were unjudged. The data has only
positive reference links, so precision cannot be estimated. The product
shares ATT&CK vocabulary and sources may overlap development material.
This probe was added after inspecting AZERG coverage. Its first candidate
run used the completed extraction rules.

### AZERG end-to-end requirement

The [original mapped labels](../azerg.py) contain 141 uses, 64 targeting,
28 exploitation and ten attribution links. Scores require exact normalized
endpoints, relation and direction in the same passage. Only four gold
triples had both endpoint names in the ordinary mention index. The index
found 36 of 171 malware names, nine of 38 actor names, zero of 113 identity
names and zero of 90 infrastructure names. This is a coverage diagnostic.
The candidate parser can recognize names outside that index.

The new graph held six suggestions from directed wording, 15 from reported
procedures and four from technique capabilities. All 25 had a matching
note digest and valid nonempty range. This verifies the binding to the
text. It cannot establish that the text supports the claim. None landed on
a judged pair. Precision is undefined, and `no_directed_candidate_matches`
remains a **failed check**. The ATT&CK probe cannot clear this check.

The split was used repeatedly. Development included training examples,
synthetic tests, aggregate errors and inspection of masked passage structure.
The product receives no benchmark labels. Do not treat this as a blind
confirmation. Earlier aggregate observations are retained separately.

| Development observation | Suggestions | Judged matches |
|---|---:|---:|
| [Direct clauses](development/direct.json) | 0 | 0 |
| [Formatted prose](development/formatted.json) | 3 | 0 |
| [Technique tables](development/tables.json) | 22 | 0 |
| [Procedure arguments and lists](development/procedures.json) | 25 | 0 |

### Next evaluation

Prioritize mention coverage for identities, infrastructure and malware,
then test explicit report-local aliases and entity resolution on new sources.
Independently adjudicate candidate direction, endpoints, markings and
capability versus actual use. Include rejected examples and blinded negative
pairs. Measure how often analysts correct suggestions and whether review
time changes before considering any promotion into ranked retrieval.

## Reproduction

The baseline is [v2.12.0 source at e289768](https://github.com/ThreatRecall/zettelforge/commit/e289768d254b4de31c653a3231fe4f5bdcfd9628).
The v2.13.0 product was measured at [62e4a19](https://github.com/ThreatRecall/zettelforge/commit/62e4a195ddf74ce9f3da9d44334a822c2a0d31bc).
The baseline's own runner records its previous version, v2.11.0.
Use the [protocol](../PROTOCOL.md) dependencies, Git history and tags,
authorized noncommercial research inputs and separate output directories.
These POSIX commands run from the v2.13.0 checkout. Both use the same Python
environment with each product selected explicitly.

```sh
git clone . ../zf-212
git -C ../zf-212 checkout --detach e289768d254b4de31c653a3231fe4f5bdcfd9628
(
  cd ../zf-212
  export PYTHONPATH="$PWD/src"
  python -m benchmarks.qualification.run --data ../zf-data --output ../out212 --noncommercial-research
  python -m benchmarks.qualification.write_probe --output ../out212/writes-2.12.json
)
export PYTHONPATH="$PWD/src"
python -m benchmarks.qualification.run --data ../zf-data --output ../out213 --noncommercial-research
python -m benchmarks.qualification.write_probe --output ../out213/writes-2.13.json
for v in 2.12 2.13; do
  src="$PWD/src"
  out="../out213"
  if [ "$v" = 2.12 ]; then src="$PWD/../zf-212/src"; out="../out212"; fi
  PYTHONPATH="$src" python -m benchmarks.qualification.decisions --expect-version "$v.0" --output "$out/decisions-$v.json"
  PYTHONPATH="$src" python -m benchmarks.qualification.decision_mcp --expect-version "$v.0" --output "$out/decision-mcp-$v.json"
  PYTHONPATH="$src" python -m benchmarks.qualification.attack_relations --expect-version "$v.0" --data ../zf-attack --output "$out/attack-relations-$v.json"
done
python -m benchmarks.qualification.compare ../out212 ../out213 --output ../out213/deltas.json
```

The runs used Windows, Python 3.12.13, SQLite 3.50.4, FastEmbed 0.9.1
and LanceDB 0.42.1 with local Nomic embeddings and MiniLM reranking where
enabled. Generative inference and remote fallback were disabled. Parallel
track groups had distinct output directories. Collect their JSON files
by version and run `benchmarks.qualification.run` with `--inventory-only`
in the corresponding checkout. Each inventory hashes its track files.
Supplemental probes carry matching product digests separately. Concurrent
workloads affected timing. Use isolated repeated trials for capacity planning.
