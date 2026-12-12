"""CCRB generated-query scale test of the released SQLite FTS5 backend."""

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

from .common import avg, fetch, ndcg10, ranking, runtime, timing, write_result

BASE = "https://huggingface.co/datasets/continuum-oss/ccrb/resolve/43e2585f9afaf41844eb120fad25de9c9569fa56/data/"
HASHES = {
    "attack": {
        "corpus.jsonl": "3895f58737eb468bafb701d76db3002d3987c802daa59aedae297a2a75ca1f57",
        "queries_test.jsonl": "15865d7929e89770588b90dc1402b01793d03e4f726e0c948cbe9e9f04f6cf67",
        "qrels_test.jsonl": "d1660473fc4459cb41645dbea95d1795dc1590df7095220a9e2ae2bddfc4621d",
    },
    "cve": {
        "queries_test.jsonl": "36045927df52dce06cbb109b85bc097204e1aabdda45520dfc86298a6cd809da",
        "qrels_test.jsonl": "c1d8cce30497456b68bd383c7abde12071e9671b2c9ce4ade1402219421b7c5a",
        "corpus.jsonl": "435755069c7f8e23d54c41c1c94b017b5d0c1e1a3a921186d5b1bc4e8494356e",
    },
    "advisories": {
        "queries_test.jsonl": "feea0ae5a6d30dcee57ba91b25655a705d4c5c2c5f0aa458698004e1e1e8c8cd",
        "qrels_test.jsonl": "f73a6a012d5fb48297282710723aa1772ba615836fe3b3595447988031d594d0",
        "corpus.jsonl": "9e4403ac5acd93767f4e7557959118bab53615a769fe0bc20ee1e5ed8c336fc8",
    },
}


def index_passage(store, doc, text):
    from zettelforge.note_schema import Content, Embedding, MemoryNote, Semantic

    note = MemoryNote(
        id=doc,
        created_at="",
        updated_at="",
        content=Content(raw=text, source_type="ingestion", source_ref=doc),
        semantic=Semantic(context=""),
        embedding=Embedding(),
    )
    store.write_note(note)


def evaluate(root, files):
    from zettelforge.sqlite_backend import SQLiteBackend

    def rows(name):
        with files[name + ".jsonl"].open(encoding="utf-8") as handle:
            for line in handle:
                yield json.loads(line)

    grades = defaultdict(dict)
    for r in rows("qrels_test"):
        q, doc, g = r["query-id"], r["corpus-id"], r["score"]
        if g not in (0, 1, 2, 3) or grades[q].setdefault(doc, g) != g:
            raise ValueError("Invalid relevance grades")
    store = SQLiteBackend(data_dir=root)
    store.initialize()
    try:
        if not store._fts_available:
            raise RuntimeError("FTS5 required")
        seen = set()
        start = time.perf_counter()
        with store.write_transaction():
            for row in rows("corpus"):
                doc = row["_id"]
                if not doc or doc in seen:
                    raise ValueError("Invalid document identity")
                seen.add(doc)
                index_passage(store, doc, row["title"] + "\n" + row["text"])
        build = time.perf_counter() - start
        if store._conn.execute("SELECT COUNT(*) FROM notes_fts").fetchone()[0] != len(seen):
            raise RuntimeError("Index coverage incomplete")
        if any(not seen.issuperset(group) for group in grades.values()):
            raise ValueError("Orphan grade")
        store.search_lexical("benchmark warmup")
        results = {}
        ms = []
        for row in rows("queries_test"):
            q = row["_id"]
            if q not in grades or q in results:
                raise ValueError("Invalid query identity")
            start = time.perf_counter()
            notes = store.search_lexical(row["text"], k=10)
            ms.append(1000 * (time.perf_counter() - start))
            ids = [n.id for n, _ in notes]
            g = grades[q]
            results[q] = {
                **ranking(ids, {i for i, v in g.items() if v >= 2}),
                "ndcg10": ndcg10(ids, g, exponential=True),
                "judged_slots10": sum(i in g for i in ids) / 10,
            }
        if results.keys() != grades.keys():
            raise ValueError("Missing queries")
        return {
            "documents": len(seen),
            "judgments": sum(map(len, grades.values())),
            "write_seconds": round(build, 3),
            **timing(ms),
            **avg(list(results.values())),
        }
    finally:
        store.close()


def run(data):
    tracks = {}
    with runtime() as (root, meta):
        for track, digests in HASHES.items():
            files = {
                k: fetch(Path(data) / track, k, BASE + track + "/" + k, v)
                for k, v in digests.items()
            }
            (root / track).mkdir()
            tracks[track] = evaluate(root / track, files)
    return {
        "track": "ccrb",
        "source": BASE,
        "sha256": HASHES,
        "runtime": meta,
        "tracks": tracks,
        "scope": "Generated test labels, separate full indexes, title and text, SQLite write_note and search_lexical only. Exponential gain, binary cutoff >=2. Single warm pass. Source-specific rights.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    write_result(args.output, run(args.data))
