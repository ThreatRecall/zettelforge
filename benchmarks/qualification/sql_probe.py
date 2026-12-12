"""Paired exploratory FTS ordering experiment using selected CCRB test queries."""

import argparse
import json
import time
from pathlib import Path

from .ccrb import BASE, HASHES, index_passage
from .common import fetch, runtime, timing, write_result


class RankConnection:
    """Benchmark-only proxy. Preserve the query, policy predicates and hydration."""

    def __init__(self, conn, *, use_rank=True):
        self.use_rank = use_rank
        self.conn = conn
        self.calls = 0

    def execute(self, sql, params):
        legacy = "ORDER BY rank_score ASC"
        rank = "ORDER BY notes_fts.rank ASC"
        if sql.count(legacy) + sql.count(rank) != 1 or "bm25(notes_fts)" not in sql:
            raise RuntimeError("Unexpected lexical SQL")
        self.calls += 1
        return self.conn.execute(
            sql.replace(legacy, rank) if self.use_rank else sql.replace(rank, legacy), params
        )


def trial(store, queries):
    original = store._conn
    probe = RankConnection(original)
    legacy = RankConnection(original, use_rank=False)
    samples = {"released": [], "rank": []}
    same_order = same_set = 0
    try:
        for i, query in enumerate(["benchmark warmup", *queries]):
            results = {}
            for mode in ("released", "rank") if i % 2 else ("rank", "released"):
                store._conn = legacy if mode == "released" else probe
                start = time.perf_counter()
                hits = store.search_lexical(query, k=10)
                elapsed = 1000 * (time.perf_counter() - start)
                if i:
                    samples[mode].append(elapsed)
                results[mode] = [(note.id, score) for note, score in hits]
            if i:
                same_order += int(results["released"] == results["rank"])
                same_set += int(set(results["released"]) == set(results["rank"]))
    finally:
        store._conn = original
    if legacy.calls != probe.calls or probe.calls != len(queries) + 1:
        raise RuntimeError("Probe was not exercised")
    return {
        "identical_order_and_scores": same_order,
        "identical_sets_and_scores": same_set,
        **{k: timing(v) for k, v in samples.items()},
    }


def run(data):
    from contextlib import closing

    with runtime() as (root, meta):
        from zettelforge.sqlite_backend import SQLiteBackend

        metrics = {}
        inputs = {}
        for track in ("attack", "cve", "advisories"):
            files = {}
            for filename in ("corpus.jsonl", "queries_test.jsonl"):
                rel = track + "/" + filename
                inputs[rel] = HASHES[track][filename]
                files[filename] = fetch(Path(data) / track, filename, BASE + rel, inputs[rel])
            (root / track).mkdir()
            with closing(SQLiteBackend(data_dir=root / track)) as store:
                store.initialize()
                if not store._fts_available:
                    raise RuntimeError("FTS5 required")
                with (
                    files["corpus.jsonl"].open(encoding="utf8") as handle,
                    store.write_transaction(),
                ):
                    for line in handle:
                        row = json.loads(line)
                        index_passage(store, row["_id"], row["title"] + "\n" + row["text"])
                with files["queries_test.jsonl"].open(encoding="utf8") as handle:
                    queries = [
                        json.loads(line)["text"] for i, line in enumerate(handle) if i % 6 == 0
                    ]
                metrics[track] = {"documents": store.count_notes(), **trial(store, queries)}
    return {
        "track": "sql_probe",
        "source": BASE,
        "sha256": inputs,
        "runtime": meta,
        "metrics": metrics,
        "scope": "Every sixth CCRB test query starting at zero. Alternate execution order after warm-up. Top 10 IDs and scores using ORDER BY rank_score (released ordering) vs ORDER BY notes_fts.rank on this build. One domain, no exclusions or explicit ceiling. Test mixed permissions before deployment.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    write_result(args.output, run(args.data))
