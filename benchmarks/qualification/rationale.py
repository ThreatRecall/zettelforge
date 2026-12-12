"""CTI-Rationale v2 evidence-span retrieval on an authorized local export."""

import csv
import hashlib
import json
from collections import Counter, defaultdict

from .cticonnect import arguments, isolated, manager, save

REVISION = "1fdb3cb68e4dc5189522ef206afdf859fefce852"
DATASET = f"https://huggingface.co/datasets/EbruResul/CTI-Rationale/tree/{REVISION}"
# Public repository metadata exposes Git object IDs but access to content is gated.
CHUNKS = "cti_rationale_chunks_v2.jsonl"
GOLD = "cti_rationale_gold_v2.jsonl"
SPLIT = "report_split.csv"
OBJECTS = {
    CHUNKS: "219f083404a0ba0ddd64fe34341ddc60f0f6de09",
    GOLD: "d411dced5ae77a8a4a677f061247c01cb226dee0",
    SPLIT: "4da2d573738db5d974ac3743d594d98b8781b2e1",
}


def verify(data):
    checked = {}
    for filename, oid in OBJECTS.items():
        path = data / filename
        if path.is_file():
            raw = path.read_bytes()
            blob = f"blob {len(raw)}\x00".encode() + raw
            if hashlib.sha1(blob, usedforsecurity=False).hexdigest() != oid:
                raise ValueError(f"Unexpected CTI-Rationale revision: {filename}")
            checked[filename] = hashlib.sha256(raw).hexdigest()
    return checked


def prepare(splits, chunks, annotations):
    """Make raw test candidates and separate queries and labels for scoring."""
    partitions = {}
    for row in splits:
        rid = row["report_id"]
        if not rid or rid in partitions:
            raise ValueError("Invalid report partition")
        partitions[rid] = row["split"].strip().lower()
    texts = {rid: {} for rid, fold in partitions.items() if fold == "test"}
    for row in chunks:
        rid, cid = row["report_id"], row["chunk_id"]
        if partitions[rid] != "test":
            continue
        text = row.get("chunk_text") or row.get("text")
        if not text or cid in texts[rid]:
            raise ValueError("Duplicate or empty chunk")
        texts[rid][cid] = text
    queries = defaultdict(dict)
    judgments = defaultdict(dict)
    for row in annotations:
        rid, cid = row["report_id"], row["chunk_id"]
        if partitions[rid] != "test":
            continue
        tid = row["technique_id"]
        phrase = row["evidence_span"]
        query = " ".join(filter(None, (row["technique_name"], row.get("sub_technique_name"))))
        if cid not in texts[rid] or cid in judgments[rid, tid] or not query.strip() or not phrase:
            raise ValueError("Missing candidate, duplicate mapping or empty judgment")
        if queries[rid].setdefault(tid, query) != query:
            raise ValueError("Inconsistent technique name")
        judgments[rid, tid][cid] = phrase
    if not texts or any(not texts[rid] or not queries[rid] for rid in texts):
        raise ValueError("Expected candidate chunks and annotations for every test report")
    return texts, queries, judgments


def score(sources, positives, texts):
    """Require the correct chunk and verbatim evidence in the returned quote."""
    counts = Counter(mappings=len(positives))
    for cid, span in positives.items():
        counts["span_present_in_original"] += int(span in texts[cid])
        for k in (5, 10):
            quotes = [s["quote"] for s in sources[:k] if s["source_ref"] == cid]
            counts[f"chunk_hits_{k}"] += int(bool(quotes))
            counts[f"quote_hits_{k}"] += int(any(span in q for q in quotes))
    return counts


def evaluate(texts, queries, judgments):
    counts = Counter(reports=len(texts))
    with isolated() as (root, config):
        from zettelforge.governance_validator import GovernanceViolationError
        from zettelforge.prompt_injection_guard import PromptInjectionError

        for index, (rid, candidates) in enumerate(texts.items()):
            counts["test_chunks"] += len(candidates)
            with manager(root / str(index)) as mm:
                for cid, text in candidates.items():
                    try:
                        note, _ = mm.remember(
                            text, domain="cti", source_type="report", source_ref=cid
                        )
                    except (GovernanceViolationError, PromptInjectionError):
                        counts["guarded_chunks"] += 1
                        continue
                    if not note.embedding.vector:
                        raise RuntimeError("Fastembed unavailable")
                for tid, query in queries[rid].items():
                    counts["technique_queries"] += 1
                    try:
                        sources = mm.synthesize(query, k=10)["sources"]
                    except (GovernanceViolationError, PromptInjectionError):
                        counts["guarded_queries"] += 1
                        sources = []
                    counts.update(score(sources, judgments[rid, tid], candidates))
    return {
        "config": config,
        "counts": dict(counts),
        "known_positive_recall": {
            f"{kind}_{k}": counts[f"{kind}_hits_{k}"] / counts["mappings"]
            for kind in ("chunk", "quote")
            for k in (5, 10)
        },
    }


def run(data):
    checked = verify(data)
    result = {
        "dataset": "CTI-Rationale v2",
        "source": DATASET,
        "supplement": "https://www.mdpi.com/article/10.3390/jcp6060190/s1",
        "git_blob_ids": OBJECTS,
        "sha256": checked,
        "scope": "Conditional retrieval within each frozen test report. Technique names are queries. No label or rationale fields are indexed.",
        "limitations": [
            "Unlabeled chunks are unjudged and remain in the candidate set.",
            "Quote recall requires the verbatim evidence span from the annotated chunk. Independent citation support review remains necessary.",
        ],
    }
    missing = sorted(OBJECTS.keys() - checked.keys())
    if missing:
        return {
            **result,
            "status": "unverified",
            "missing": missing,
            "counts": {"verified_files": len(checked), "reports_evaluated": 0},
            "reason": "Authorized v2 input files unavailable locally. The upstream repository is gated. This adapter never accepts terms or downloads restricted content.",
        }
    with (data / SPLIT).open(encoding="utf-8-sig", newline="") as src:
        partitions = list(csv.DictReader(src))
    chunks, gold = (
        [json.loads(line) for line in (data / path).read_bytes().splitlines() if line]
        for path in (CHUNKS, GOLD)
    )
    prepared = prepare(partitions, chunks, gold)
    if (len(partitions), len(prepared[0]), len(chunks), len(gold)) != (100, 15, 4494, 1740):
        raise ValueError("Unexpected CTI-Rationale v2 corpus size")
    return {**result, "status": "measured", **evaluate(*prepared)}


def main():
    args = arguments(__doc__)
    save(args.output, "rationale", run(args.data))


if __name__ == "__main__":
    main()
