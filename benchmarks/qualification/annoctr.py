"""AnnoCTR test split. Query stored reports and probe isolated mention resolution."""

import json
from collections import Counter, defaultdict

from ._graph import normalize, ratio, run, store_reports

BASE = "https://raw.githubusercontent.com/boschresearch/anno-ctr-lrec-coling-2024/d510b6949e1938d47c93a43eedd562dc538439dc/AnnoCTR/"
FILES = {
    "links": (
        BASE + "linking_mitre_only/test.jsonl",
        "c49b93f49f87754e6470504fed32c76ff6c2d5a3cb11c6496fe93f13836b6b34",
    ),
    "ner": (
        BASE + "ner_json/test.json",
        "5d776f6cf7b9a3f59427cf9e0027372a52953477501423a67f090016ed04af68",
    ),
}
TYPES = {"GROUP": ("actor", "intrusion_set"), "TOOL": ("tool",)}


def documents(rows):
    docs = defaultdict(dict)
    for row in rows:
        doc, suffix = row["id"].rsplit("__s", 1)
        index = int(suffix)
        if index in docs[doc]:
            raise ValueError("Duplicate document sentence")
        docs[doc][index] = row["text"]
    return {k: "\n".join(v[i] for i in sorted(v)) for k, v in docs.items()}


def dates(rows, extract):
    spans = predicted = matched = orphans = 0
    for row in rows:
        mentions = []
        active = False
        for token, tag in zip(row["tokens"], row["te_tags"], strict=True):
            if tag == "B-DATE" or (tag == "I-DATE" and not active):
                orphans += tag == "I-DATE"
                mentions.append(token)
            elif tag == "I-DATE":
                mentions[-1] += " " + token
            active = tag in ("B-DATE", "I-DATE")
        values = extract(row["text"], use_llm=False).get("temporal", [])
        spans += len(mentions)
        predicted += len(values)
        matched += sum(
            (Counter(map(normalize, mentions)) & Counter(map(normalize, values))).values()
        )
    return {
        "gold_date_spans": spans,
        "orphan_inside_tags_as_starts": orphans,
        "temporal_outputs": predicted,
        "matched": matched,
        "recall": ratio(matched, spans),
    }


def aliases(rows, manager, docs, k):
    metrics = {}
    for label, kinds in TYPES.items():
        lookup = manager.recall_actor if label == "GROUP" else manager.recall_tool
        groups = {"all": Counter(), "different_surface": Counter()}
        relevant = defaultdict(set)
        for row in rows:
            if row["entity_type"] != label:
                continue
            mention, title = row["mention"], row["label_title"]
            relevant[title].add(row["document"])
            values = manager.indexer.extractor.extract_all(mention, use_llm=False)
            resolve = manager.resolver.resolve_for_index
            found = {normalize(resolve(kind, v)) for kind in kinds for v in values.get(kind, [])}
            canonical = normalize(resolve(kinds[0], title))
            for group, counts in groups.items():
                if group == "different_surface" and normalize(mention) == normalize(title):
                    continue
                counts.update(
                    gold=1,
                    detected=bool(found),
                    exact_title=normalize(title) in found,
                    resolver_equivalent=canonical in found,
                )
        correct = total = 0
        refs = {f"report_{i}": doc for i, doc in enumerate(docs)}
        for title, expected in relevant.items():
            documents_found = {
                refs[note.content.source_ref.partition("#c")[0]] for note in lookup(title, k=k)
            }
            correct += len(expected & documents_found)
            total += len(expected)
        metrics[label] = {
            "isolated_mentions": {
                key: {
                    **value,
                    "exact_title_recall": ratio(value["exact_title"], value["gold"]),
                    "equivalent_recall": ratio(value["resolver_equivalent"], value["gold"]),
                }
                for key, value in groups.items()
            },
            "report_lookup": {
                "distinct_queries": len(relevant),
                "gold_title_document_pairs": total,
                "found": correct,
                "recall": ratio(correct, total),
                "k_notes": k,
            },
        }
    return metrics


def evaluate(inputs, manager):
    links = [json.loads(line) for line in inputs["links"].splitlines() if line]
    rows = [json.loads(line) for line in inputs["ner"].splitlines() if line]
    docs = documents(rows)
    if set(docs) != {item["document"] for item in links}:
        raise ValueError("Linking and NER reports differ")
    _, ingest = store_reports(manager, docs)
    return {
        "ingestion": ingest,
        "sentences": len(rows),
        "excluded_links": dict(
            Counter(row["entity_type"] for row in links if row["entity_type"] not in TYPES)
        ),
        "metrics": {
            "entity_links": aliases(links, manager, docs, ingest["stored_notes"] + 1),
            "date_surfaces": dates(rows, manager.indexer.extractor.extract_all),
        },
        "limitations": [
            "Test reports reconstructed from tokenized sentences. Canonical titles query the stored actor and tool index only after ingestion. Exhaustive source recall can benefit from other mentions in the same report.",
            "Isolated probes supply the human mention boundary. Score the resolved output against the independent title and separately against both names resolved with the shipped aliases. No external ID is predicted.",
            "Different surface means unequal after case folding and collapsing spaces and hyphens. Includes spelling variants. Other entity classes are excluded from alias scores.",
            "Standalone date spans score exact normalized text per sentence in the deterministic temporal field. No inference about normalized time or relationship validity.",
        ],
    }


if __name__ == "__main__":
    run("annoctr", "CC BY-SA 4.0", FILES, evaluate)
