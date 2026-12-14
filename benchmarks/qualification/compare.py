"""Compare complete, content-verified Spec 004 inventories without pooling workloads."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from ._graph import ratio
from .common import (
    BASELINES,
    PREVIOUS,
    SPEC007_CANDIDATES,
    verify_digest,
    verify_identity,
    write_result,
)
from .rationale import DATASET, OBJECTS
from .run import TRACKS, failures

# Compare identical samples, including the slices used for diagnostic experiments.
SAMPLES = {
    "invariants": "markings_low_to_high forced_collision.input_sources",
    "guide": "source scope run.queries run.calls run.k run.backend run.enrichment run.rerank metrics.no_memory",
    "azerg": "inputs split relation_mapping ingestion.reports entity_annotations relation_annotations mapped_annotations metrics.explicit_negative_pairs.gold metrics.mapped_directed_triples.gold",
    "annoctr": "inputs split sentences ingestion.reports metrics.date_surfaces.gold_date_spans",
    "smah": "inputs split entity_mapping ingestion.reports annotated_spans",
    "ccrb": "sha256",
    "sql_probe": "sha256",
    "trec": "inputs topics topics_with_full_32 selected_rows candidate_rows judgments",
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


def load(directory, *versions):
    index = json.loads((directory / "inventory.json").read_bytes())
    version = index["release"]
    if (
        version not in BASELINES
        or version not in versions
        or index["baseline"] != BASELINES[version]
        or index.get("production_qualified") is not False
        or index["omitted"]
        or set(index["results"]) != set(TRACKS)
    ):
        raise ValueError(f"Expected a complete {' or '.join(versions)} inventory")
    verify_digest(version, index.get("source_sha256"))
    if version != "2.10.0" and not re.fullmatch(r"[a-f0-9]{64}", index.get("source_sha256") or ""):
        raise ValueError(f"Invalid source digest for {version}")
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
        verify_identity(name, row, version, index.get("source_sha256"))
        if name == "azerg":
            validate_relations(row)
        out[name] = row
    failed = {f for name, row in out.items() for f in failures(version, name, row)}
    if index["failed_checks"] != sorted(failed):
        raise ValueError(f"Inconsistent failed checks for {version}")
    for status in ("unverified", "partial"):
        names = sorted(k for k, v in index["results"].items() if v["status"] == status)
        if sorted(index.get(status, [])) != names:
            raise ValueError(f"Inconsistent {status} list for {version}")
    return index, out


def validate_relations(row):
    """Abstention leaves precision undefined. Unjudged predictions cannot raise it."""
    metrics = row["metrics"]
    triples = metrics["mapped_directed_triples"]
    negative = metrics["explicit_negative_pairs"]
    matched, judged, gold = (triples[k] for k in ("matched", "judged_predictions", "gold"))
    relations = triples["by_relation"]
    if (
        not 0 <= matched <= min(judged, gold)
        or set(relations) != set(row["relation_mapping"].values())
        or any(not 0 <= v["matched"] <= v["gold"] for v in relations.values())
        or sum(v["matched"] for v in relations.values()) != matched
        or sum(v["gold"] for v in relations.values()) != gold
        or not 0 <= negative["asserted"] <= min(negative["gold"], row["assertions"])
        or negative["rate"] != ratio(negative["asserted"], negative["gold"])
        or metrics["other_or_unjudged_assertions"] < 0
        or row["assertions"] != judged + metrics["other_or_unjudged_assertions"]
        or triples["precision"] != ratio(matched, judged)
        or triples["recall"] != ratio(matched, gold)
        or triples["f1"] != ratio(2 * matched, judged + gold)
    ):
        raise ValueError("Inconsistent AZERG relation counts or scores")


def comparable(name, before, after):
    paths = SAMPLES[name].split()
    if name == "invariants":
        if any(before[k].keys() != after[k].keys() for k in ("checks", "matrix")):
            raise ValueError("Different sample for invariants")
        for method in before["matrix"]:
            paths.extend(f"matrix.{method}.{key}" for key in ("allowed", "denied"))
    elif name.startswith("cyber"):
        for form, variants in before["metrics"].items():
            for variant, groups in variants.items():
                paths.extend(f"metrics.{form}.{variant}.{s}.calls" for s in groups)
    elif name == "trec":
        for label, scores in before["metrics"].items():
            paths.extend(
                f"metrics.{label}.{key}" for key in ("head", "chars", "calls") if key in scores
            )
        if "excerpt_experiment" in before:
            paths.extend(f"excerpt_experiment.metrics.{key}" for key in ("head", "chars", "calls"))
    elif name == "cticonnect":
        paths.extend(f"tasks.{task}.rows" for task in before["tasks"])
    elif name == "annoctr":
        for label in before["metrics"]["entity_links"]:
            for key in ("isolated_mentions.all.gold", "report_lookup.gold_title_document_pairs"):
                paths.append(f"metrics.entity_links.{label}.{key}")
    elif name in {"azerg", "smah"}:
        section = (
            "entity_names_by_gold_type" if name == "azerg" else "standalone_sentence_extraction"
        )
        paths.extend(f"metrics.{section}.{label}.gold" for label in before["metrics"][section])
        if name == "azerg":
            paths.extend(
                f"metrics.mapped_directed_triples.by_relation.{label}.gold"
                for label in before["metrics"]["mapped_directed_triples"]["by_relation"]
            )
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
        try:
            same = field(before, path) == field(after, path)
        except KeyError as exc:
            raise ValueError(f"Missing sample for {name}.{path}") from exc
        if not same:
            raise ValueError(f"Different sample for {name}.{path}")
    left, right = (r.get("runtime", r.get("config")) for r in (before, after))
    for key in (
        "embedding",
        "embedding_provider",
        "embedding_threads",
        "reranker",
        "rerank_threads",
        "rerank_k",
        "rerank_chars",
        "enrichment",
        "generative_llm",
        "llm",
        "backend",
    ):
        if left.get(key) != right.get(key):
            raise ValueError(f"Different configuration for {name}.{key}")


def metrics(name, row, *, include_211=False, include_213=False):
    """Select numeric outcomes. The sign of a delta is independent of desirability."""
    if include_211:
        # These fields first appeared in 2.11. Preserve the older comparison exactly.
        extra = {
            "trec": "excerpt_experiment.metrics.ndcg10 excerpt_experiment.metrics.p95_ms",
            "cticonnect": "counts.exact_quote_offsets counts.source_quotes counts.quotes_after_prefix",
            "eurepoc": "counts.legacy_reopened_exact_cutoffs counts.sqlite_reopened_exact_cutoffs counts.legacy_reopened_unexpected counts.sqlite_reopened_unexpected",
        }
        for path in extra.get(name, "").split():
            yield path, field(row, path)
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
        if include_213:
            yield "assertions", row["assertions"]
            yield "other_or_unjudged_assertions", row["metrics"]["other_or_unjudged_assertions"]
            triples = row["metrics"]["mapped_directed_triples"]
            for key in ("judged_predictions", "precision", "recall", "f1"):
                yield key, triples[key]
            for label, scores in triples["by_relation"].items():
                yield f"{label}.matched", scores["matched"]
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
    release = json.loads((baseline / "inventory.json").read_bytes())["release"]
    successors = {"2.10.0": ("2.11.0",), "2.11.0": (PREVIOUS,), PREVIOUS: SPEC007_CANDIDATES}.get(
        release
    )
    if not successors:
        raise ValueError(f"Unsupported baseline {release}")
    previous, before = load(baseline, release)
    current, after = load(candidate, *successors)
    paired = before.keys() & after.keys()
    if not (SAMPLES.keys() - {"rationale"}) <= paired:
        raise ValueError("Expected the same public evidence on both versions")
    deltas = {}
    for name in sorted(paired):
        row = before[name]
        comparable(name, row, after[name])
        a, b = (
            dict(metrics(name, r, include_211=release != "2.10.0", include_213=release == PREVIOUS))
            for r in (row, after[name])
        )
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
    if release != "2.10.0":
        result["baseline_commit"] = current["baseline"]
        result["baseline_source_sha256"] = previous["source_sha256"]
    if release == PREVIOUS:
        # The baseline made no predictions. Its precision and the delta are both null.
        result["azerg_judged_precision"] = {
            key: row["azerg"]["metrics"]["mapped_directed_triples"]["precision"]
            for key, row in (("baseline", before), ("candidate", after))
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
