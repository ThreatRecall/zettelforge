"""AZERG test passages. Score directed evidence independently of co-mentions."""

import hashlib
import json
import re
from collections import Counter

from ._graph import normalize, ratio, run, store_reports

BASE = "https://huggingface.co/datasets/QCRI/AZERG-Dataset/resolve/7c2abf6913a95430165e431c27980b1f592a7782/"
FILES = {
    "data": (
        BASE + "consolidated/test.json",
        "f6cd0f327d3a0ab70475f7332462d6a2230b4b8d95978e20f47cabaf71b984b1",
    ),
    "pairs": (
        BASE + "test/azerg_T3_test.json",
        "f89c4271bec57fe7e1eb27f6ca6d66e2d91bc7e4c526b543e2d0f5e98ed59300",
    ),
}
RELATIONS = {
    "use": "uses",
    "uses": "uses",
    "targets": "targets",
    "exploits": "exploits",
    "is attributed to": "attributed_to",
}


def labels(rows, pairs):
    docs = {row["paragraph"].strip(): i for i, row in enumerate(rows)}
    if len(docs) != len(rows):
        raise ValueError("Ambiguous passage IDs")
    annotated = Counter()
    positives = set()
    negatives = set()
    for row in pairs:
        a, b, text = re.fullmatch(
            r"### Source Entity:\s*(.*?)\s*### Target Entity:\s*(.*?)\s*### Text Passage:\s*(.*)",
            row["input"],
            re.S,
        ).groups()
        pair = docs[text.strip()], normalize(a), normalize(b)
        if row["output"] == "<related>YES</related>":
            positives.add(pair)
        elif row["output"] == "<related>NO</related>":
            negatives.add(pair)
        else:
            raise ValueError("Unknown T3 label")
    gold = set()
    all_pairs = set()
    for i, row in enumerate(rows):
        for r in row["relations"]:
            kind = r["relationship_type"]
            annotated[kind] += 1
            pair = i, normalize(r["source_ref"]), normalize(r["target_ref"])
            all_pairs.add(pair)
            if kind in RELATIONS:
                gold.add((*pair, RELATIONS[kind]))
    if all_pairs != positives or positives & negatives:
        raise ValueError("T3 and consolidated directed labels disagree")
    return gold, positives, negatives, annotated


def score(gold, positives, negatives, assertions, mentions):
    predictions = {
        a for a in assertions if a[:3] in positives | negatives and a[3] in RELATIONS.values()
    }
    tp = len(predictions & gold)
    false = sum(any(a[:3] == pair for a in assertions) for pair in negatives)
    return {
        "mapped_directed_triples": {
            "gold": len(gold),
            "judged_predictions": len(predictions),
            "matched": tp,
            "precision": ratio(tp, len(predictions)),
            "recall": ratio(tp, len(gold)),
            "f1": ratio(2 * tp, len(predictions) + len(gold)),
            "both_endpoint_names_present": sum(
                (i, a) in mentions and (i, b) in mentions for i, a, b, _ in gold
            ),
            "by_relation": {
                r: {
                    "gold": sum(a[3] == r for a in gold),
                    "matched": sum(a[3] == r for a in predictions & gold),
                }
                for r in set(RELATIONS.values())
            },
        },
        "explicit_negative_pairs": {
            "gold": len(negatives),
            "asserted": false,
            "rate": ratio(false, len(negatives)),
        },
        "other_or_unjudged_assertions": len(assertions - predictions),
    }


def valid_evidence(properties, text):
    """Verify binding to raw input independently of the extraction code."""
    start = properties.get("evidence_start")
    end = properties.get("evidence_end")
    return (
        properties.get("method") in {"directed_text", "technique_capability", "technique_procedure"}
        and type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(text)
        and bool(text[start:end].strip())
        and properties.get("source_sha256") == hashlib.sha256(text.encode("utf-8")).hexdigest()
    )


def evaluate(inputs, manager):
    rows = json.loads(inputs["data"])
    _, ingest = store_reports(
        manager, {i: row["paragraph"] for i, row in enumerate(rows)}, chunked=False
    )
    note_ids = {
        note.id: int(note.content.source_ref.removeprefix("report_"))
        for note in manager.store.iterate_notes()
    }
    mentions = set()
    assertions = set()
    candidates = set()
    methods = {}
    invalid = set()
    edges = Counter()
    for edge in manager.store.get_all_kg_edges():
        kind = edge["relationship"].lower()
        edges[kind] += 1
        if kind == "co_mentioned_with":
            continue
        source = normalize(edge["from_value"])
        if kind == "mentioned_in":
            mentions.add((note_ids[edge["to_value"]], source))
        else:
            origin = edge["note_id"] or edge["properties"].get("note_id")
            document = note_ids.get(origin)
            prediction = document, source, normalize(edge["to_value"]), kind
            assertions.add(prediction)
            if edge["edge_type"] == "candidate":
                candidates.add(prediction)
                methods.setdefault(edge["properties"].get("method", "missing"), set()).add(
                    prediction
                )
                if document is None or not valid_evidence(
                    edge["properties"], rows[document]["paragraph"]
                ):
                    invalid.add(prediction)
    gold, positives, negatives, annotated = labels(rows, json.loads(inputs["pairs"]))
    metrics = score(gold, positives, negatives, assertions, mentions)
    subset = score(gold, positives, negatives, candidates, mentions)
    metrics["by_candidate_method"] = {
        method: {
            "total": len(items),
            "matched": len(items & gold),
            "judged": score(gold, positives, negatives, items, mentions)["mapped_directed_triples"][
                "judged_predictions"
            ],
        }
        for method, items in methods.items()
    }
    metrics["candidate_evidence"] = {
        "total": len(candidates),
        "invalid": len(invalid),
        "judged": subset["mapped_directed_triples"]["judged_predictions"],
        "matched": subset["mapped_directed_triples"]["matched"],
        "unjudged": subset["other_or_unjudged_assertions"],
    }
    entities = {
        (i, e["type"], normalize(e["name"])) for i, row in enumerate(rows) for e in row["entities"]
    }
    metrics["entity_names_by_gold_type"] = {
        t: {
            "gold": sum(kind == t for _, kind, _ in entities),
            "found": sum(kind == t and (i, name) in mentions for i, kind, name in entities),
        }
        for t in {kind for _, kind, _ in entities}
    }
    return {
        "ingestion": ingest,
        "graph_edge_counts": dict(edges),
        "assertions": len(assertions),
        "metrics": metrics,
        "entity_annotations": sum(len(row["entities"]) for row in rows),
        "relation_annotations": sum(annotated.values()),
        "mapped_annotations": sum(annotated[k] for k in RELATIONS),
        "unmapped_annotations": {k: v for k, v in annotated.items() if k not in RELATIONS},
        "positive_directed_pairs": len(positives),
        "relation_mapping": RELATIONS,
        "limitations": [
            "One remember call per test passage. The assertions field counts all directed predictions, including unreviewed candidates. Co-mentions and note links are excluded. Optional LLM enrichment was disabled.",
            "Candidate evidence checks the source digest and nonempty character range. It cannot verify that the text entails the proposed relationship.",
            "Exact names after case folding and collapsing spaces and hyphens. Count each distinct directed typed triple once per passage. Entity-name coverage ignores predicted type and may miss canonicalized aliases.",
            "Precision uses only mapped predictions on T3-labeled ordered pairs. One explicitly negative pair is positive in reverse. Zero false assertions without positive predictions gives no evidence of useful precision.",
        ],
    }


if __name__ == "__main__":
    run("azerg", "Apache-2.0", FILES, evaluate)
