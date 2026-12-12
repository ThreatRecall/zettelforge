"""Compare complete, content-verified Spec 004 inventories without pooling workloads."""

import argparse
import hashlib
import json
from pathlib import Path

from .common import BASELINE, CANDIDATE, write_result
from .rationale import DATASET, OBJECTS
from .run import TRACKS

# Compare identical samples, including the slices used for diagnostic experiments.
SAMPLES = {
    "invariants": "markings_low_to_high",
    "guide": "source scope run.queries run.k metrics.no_memory",
    "azerg": "inputs split entity_annotations relation_annotations mapped_annotations metrics.explicit_negative_pairs.gold metrics.mapped_directed_triples.gold",
    "annoctr": "inputs split sentences metrics.date_surfaces.gold_date_spans",
    "smah": "inputs split annotated_spans",
    "ccrb": "sha256",
    "sql_probe": "sha256",
    "trec": "inputs topics selected_rows candidate_rows judgments",
    "cticonnect": "sha256 context_sets corpus_reports counts.qa_rows counts.requested_report_instances",
    "eurepoc": "sha256 counts.cutoffs counts.unique_claims counts.expected_claim_cutoff_pairs",
    "rationale": "source git_blob_ids sha256 counts.reports counts.test_chunks counts.technique_queries counts.mappings counts.span_present_in_original",
    **{
        k: "sha256 chunk_size queries_per_form known_pairs ingestion.source_count ingestion.body_chars"
        for k in TRACKS
        if k.startswith("cyber")
    },
}


def field(row, path):
    for part in path.split("."):
        row = row[part]
    return row


def load(directory, version):
    index = json.loads((directory / "inventory.json").read_bytes())
    if (
        index["release"] != version
        or index["baseline"] != BASELINE
        or index["omitted"]
        or set(index["results"]) != set(TRACKS)
    ):
        raise ValueError(f"Expected a complete {version} inventory")
    out = {}
    for name, entry in index["results"].items():
        raw = (directory / f"{name}.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"Checksum mismatch for {name}")
        row = json.loads(raw)
        status = row.get("status", "measured")
        if (
            status == "partial"
            and name == "pilot"
            and entry["status"] == status
            and row.get("phases")
            and row.get("production_qualified") is False
        ):
            continue
        if status != entry["status"] or status not in ("unverified", "measured"):
            raise ValueError(f"Invalid status for {name}")
        if status == "unverified":
            if name not in {"pilot", "rationale"}:
                raise ValueError(f"Missing public track {name}")
            continue
        if name == "pilot":
            raise ValueError("Analyst reviews are partial evidence only")
        if name == "rationale" and (
            row.get("source") != DATASET
            or row.get("git_blob_ids") != OBJECTS
            or set(row.get("sha256", {})) != set(OBJECTS)
        ):
            raise ValueError("Unpinned CTI-Rationale sample")
        meta = row.get("runtime", row.get("config", {}))
        if meta.get("baseline") != BASELINE or meta.get("product") != version:
            raise ValueError(f"Invalid release for {name}")
        if version == CANDIDATE and (
            not index.get("source_sha256") or meta.get("source_sha256") != index["source_sha256"]
        ):
            raise ValueError(f"Mixed source revisions for {name}")
        out[name] = row
    return index, out


def comparable(name, before, after):
    paths = SAMPLES[name].split()
    if name in {"ccrb", "sql_probe"}:
        for track in ("attack", "cve", "advisories"):
            if name == "ccrb":
                paths.extend(f"tracks.{track}.{key}" for key in ("calls", "documents", "judgments"))
            else:
                paths.extend(
                    f"metrics.{track}.{key}"
                    for key in ("documents", "released.calls", "rank.calls")
                )
    for path in paths:
        if field(before, path) != field(after, path):
            raise ValueError(f"Different sample for {name}.{path}")
    left, right = (r.get("runtime", r.get("config")) for r in (before, after))
    for key in (
        "embedding",
        "reranker",
        "rerank_k",
        "rerank_chars",
        "enrichment",
        "generative_llm",
        "backend",
    ):
        if left.get(key) != right.get(key):
            raise ValueError(f"Different configuration for {name}.{key}")


def metrics(name, row):
    """Select numeric outcomes. The sign of a delta is independent of desirability."""
    if name == "invariants":
        yield "failed_checks", len(row["failed_checks"])
        yield "sources_read_back", row["forced_collision"]["sources_read_back"]
        for key in ("disclosures", "misses", "unexpected"):
            yield key, sum(v[key] for v in row["matrix"].values())
    elif name.startswith("cyber"):
        for form, variants in row["metrics"].items():
            for variant, strata in variants.items():
                for stratum, stats in strata.items():
                    for key in (
                        ("recall10", "mrr10", "hit10", "p50_ms", "p95_ms")
                        if stratum == "all"
                        else ("recall10",)
                    ):
                        yield f"{form}.{variant}.{stratum}.{key}", stats[key]
        for key in ("seconds", "stored_sources", "notes"):
            yield f"ingestion.{key}", row["ingestion"][key]
        if name == "cyber_chunks":
            profile = row["ingestion"]["phase_profile"]
            for phase, times in profile.get("times", {}).items():
                yield f"profile.{phase}.mean_ms", times["mean_ms"]
    elif name in ("ccrb", "trec"):
        for label, scores in row["tracks" if name == "ccrb" else "metrics"].items():
            for key in ("ndcg10", "recall10", "mrr10", "p50_ms", "p95_ms"):
                if key in scores:
                    yield f"{label}.{key}", scores[key]
    elif name == "sql_probe":
        for label, scores in row["metrics"].items():
            yield f"{label}.identical_order_and_scores", scores["identical_order_and_scores"]
            for mode in ("rank", "released"):
                yield f"{label}.{mode}.p95_ms", scores[mode]["p95_ms"]
    elif name == "smah":
        for label, scores in row["metrics"]["standalone_sentence_extraction"].items():
            yield f"{label}.recall", scores["recall"]
    elif name == "annoctr":
        yield "date_recall", row["metrics"]["date_surfaces"]["recall"]
        for label, scores in row["metrics"]["entity_links"].items():
            yield (
                f"{label}.equivalent_recall",
                scores["isolated_mentions"]["all"]["equivalent_recall"],
            )
            yield f"{label}.report_recall", scores["report_lookup"]["recall"]
            yield f"{label}.exact_title", scores["isolated_mentions"]["all"]["exact_title"]
    elif name == "azerg":
        for label, scores in row["metrics"]["entity_names_by_gold_type"].items():
            yield f"{label}.found", scores["found"]
        yield "directed_matches", row["metrics"]["mapped_directed_triples"]["matched"]
        yield "asserted_negatives", row["metrics"]["explicit_negative_pairs"]["asserted"]
    else:
        selected = {
            "guide": "metrics.with_memory.macro_f1 metrics.delta_macro_f1 run.p95_ms",
            "cticonnect": "counts.all_sources_retained counts.outside_set_sources source_recall_macro_by_question counts.guarded_reports",
            "eurepoc": "counts.final_matched counts.legacy_final_matched counts.future_claims_returned as_of_precision as_of_recall",
            "rationale": "known_positive_recall.chunk_5 known_positive_recall.chunk_10 known_positive_recall.quote_5 known_positive_recall.quote_10",
        }
        for path in selected[name].split():
            yield path, field(row, path)


def compare(baseline, candidate):
    previous, before = load(baseline, "2.10.0")
    current, after = load(candidate, CANDIDATE)
    paired = before.keys() & after.keys()
    if not (SAMPLES.keys() - {"rationale"}) <= paired:
        raise ValueError("Expected the same public evidence on both versions")
    deltas = {}
    for name in sorted(paired):
        row = before[name]
        comparable(name, row, after[name])
        a, b = dict(metrics(name, row)), dict(metrics(name, after[name]))
        if a.keys() != b.keys():
            raise ValueError(f"Different metric coverage for {name}")
        deltas[name] = {
            k: round(b[k] - v, 6) if v is not None and b[k] is not None else None
            for k, v in a.items()
        }
    result = {
        "baseline": previous["release"],
        "candidate": current["release"],
        "source_sha256": current["source_sha256"],
        "production_qualified": False,
        "unverified": sorted(
            k for k, v in current["results"].items() if v["status"] == "unverified"
        ),
        "partial": sorted(k for k, v in current["results"].items() if v["status"] == "partial"),
        "failed_checks": current["failed_checks"],
        "candidate_minus_baseline": deltas,
    }
    if "rationale" in before.keys() ^ after.keys():
        # Keep candidate status separate from availability of a paired measurement.
        result["unpaired"] = {
            "rationale": {
                "baseline": previous["results"]["rationale"]["status"],
                "candidate": current["results"]["rationale"]["status"],
            }
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.baseline, args.candidate)
    write_result(args.output, result)


if __name__ == "__main__":
    main()
