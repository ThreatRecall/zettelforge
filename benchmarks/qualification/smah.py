"""SMAH-CTI sentence retention and standalone deterministic entity extraction."""

import json
from collections import Counter, defaultdict

from ._graph import normalize, ratio, run, store_reports

BASE = "https://raw.githubusercontent.com/davidmohaisen/SMAH-CTI/25b9e6e0946b2b47b4a4a43d05de1f2b0960b157/"
FILES = {
    "data": (
        BASE + "data/SMAH-CTI.json",
        "c32bd166e893683800121ae9e13197770a345987912dc9dc31f0be19d9693b5a",
    ),
    "split": (
        BASE + "splits/test_report_ids.json",
        "1283015bcc2d3b446c052494677780c9e2e5bb567a1e990d033493803e8526fc",
    ),
}
TYPES = {
    "ThreatActor": ("actor", "intrusion_set"),
    "MalwareTool": ("tool",),
    "Infrastructure_Indicator": (
        "ipv4",
        "ipv6",
        "asn",
        "cidr",
        "domain",
        "url",
        "email",
        "md5",
        "sha1",
        "sha256",
        "cve",
    ),
}


def test_reports(rows, split):
    by_doc = defaultdict(dict)
    for row in rows:
        doc = row["doc_id"]
        if doc not in split:
            continue
        sid = row["sentence_id"]
        if (
            sid in by_doc[doc]
            or not row["sentence_text"].strip()
            or row["relevant"] not in ("yes", "no")
        ):
            raise ValueError("Invalid or duplicate sentence")
        by_doc[doc][sid] = row
    if set(by_doc) != set(split) or len(by_doc) != len(split):
        raise ValueError("Incomplete or duplicate test report IDs")
    return {doc: [sentences[i] for i in sorted(sentences)] for doc, sentences in by_doc.items()}


def retention(rows, chunks):
    """Find each occurrence in source order, without reusing a duplicate."""
    parts = [" ".join(chunk.split()) for chunk in chunks]
    joined = " ".join(parts)
    cursor = 0
    ends = []
    for part in parts:
        cursor += len(part)
        ends.append(cursor)
        cursor += 1
    cursor = 0
    for row in rows:
        sentence = " ".join(row["sentence_text"].split())
        start = joined.find(sentence, cursor)
        if start < 0:
            yield False, False
            continue
        cursor = start + len(sentence)
        yield True, not any(start < edge < cursor for edge in ends)


def evaluate(inputs, manager):
    docs = test_reports(json.loads(inputs["data"]), json.loads(inputs["split"]))
    reports = {doc: "\n".join(row["sentence_text"] for row in rows) for doc, rows in docs.items()}
    saved, ingest = store_reports(manager, reports)
    counts = defaultdict(Counter)
    spans, gold, hits = Counter(), Counter(), Counter()
    for doc, rows in docs.items():
        for row, (stored, intact) in zip(rows, retention(rows, saved.get(doc, [])), strict=True):
            count = counts[row["relevant"]]
            count.update(sentences=1, stored=stored, intact=intact)
            text = row["sentence_text"]
            predictions = manager.indexer.extractor.extract_all(text, use_llm=False)
            labels = defaultdict(set)
            for item in row["entities"] or []:
                if item["text"] != text[item["start"] : item["end"]]:
                    raise ValueError("Span offset mismatch")
                label = item["label"]
                spans[label] += 1
                labels[label].add(normalize(item["text"]))
            labels["technique_id"] = {normalize(t["id"]) for t in row["techniques"] or []}
            for label, kinds in {**TYPES, "technique_id": ("attack_pattern",)}.items():
                predicted = {
                    normalize(value) for kind in kinds for value in predictions.get(kind, [])
                }
                gold[label] += len(labels[label])
                hits[label] += len(labels[label] & predicted)
    return {
        "ingestion": ingest,
        "annotated_spans": dict(spans),
        "unmapped_spans": {k: v for k, v in spans.items() if k not in TYPES},
        "entity_mapping": TYPES,
        "metrics": {
            "retention_by_relevance": {
                k: {
                    **v,
                    "retention": ratio(v["stored"], v["sentences"]),
                    "single_chunk_retention": ratio(v["intact"], v["sentences"]),
                }
                for k, v in counts.items()
            },
            "standalone_sentence_extraction": {
                k: {"gold": v, "matched": hits[k], "recall": ratio(hits[k], v)}
                for k, v in gold.items()
            },
        },
        "limitations": [
            "Ordered, whitespace-normalized text in committed notes for the same source. All test sentences count, including blocked reports. Relevance is an evaluation stratum, not a search judgment.",
            "Standalone deterministic extraction uses all sentences independently, including those absent from storage. Exact case-folded text with spaces and hyphens unified, unique per sentence and label. No span offsets are predicted.",
            "MalwareTool and Infrastructure_Indicator are broader than the mapped product types. Action has no matching output. Technique IDs test literal detection only, without inference.",
        ],
    }


if __name__ == "__main__":
    run("smah", "CC BY-NC 4.0", FILES, evaluate)
