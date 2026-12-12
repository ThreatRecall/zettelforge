"""NIST TREC DL 2020 passage reranking, for noncommercial research."""

import argparse
import gzip
import time
from collections import defaultdict

from .ccrb import index_passage
from .common import avg, compare, fetch, ndcg10, ranking, runtime, timing, write_result

FILES = {
    "top.gz": (
        "https://msmarco-gkbqakfehxgtezgg.b01.azurefd.net/msmarcoranking/msmarco-passagetest2020-top1000.tsv.gz",
        "f9e426ec2a254fc3aa4b18724885b4fd0e2eb4871959bf5d711f194b31fdc867",
    ),
    "grades.parquet": (
        "https://huggingface.co/datasets/dmrau/trec_dl20-qrels/resolve/2e1a1ff81bed6a4bac2a243b836845ba230115d5/data/test-00000-of-00001-251954f1f758bd23.parquet",
        "5734e29d3d63ce14819a48d8da18ec0d03125dd1cfd465a7d1434a47a0a83986",
    ),
}


def load(data):
    from pyarrow.parquet import read_table

    files = {k: fetch(data, k, *v) for k, v in FILES.items()}
    grades = defaultdict(dict)
    for row in read_table(files["grades.parquet"]).to_pylist():
        q, doc, g = row["query-id"], row["corpus-id"], int(row["score"])
        if g not in range(4) or grades[q].setdefault(doc, g) != g:
            raise ValueError("Invalid passage grades")
    queries = {}
    pools = defaultdict(dict)
    total = 0
    with gzip.open(files["top.gz"], "rt", encoding="utf-8") as handle:
        for line in handle:
            q, doc, query, body = line.rstrip("\r\n").split("\t", 3)
            total += 1
            if q not in grades:
                continue
            if queries.setdefault(q, query) != query or doc in pools[q]:
                raise ValueError("Inconsistent topic or duplicate passage")
            pools[q][doc] = body
    if (
        len(grades) != 54
        or grades.keys() != queries.keys()
        or sum(map(len, grades.values())) != 11386
    ):
        raise ValueError("Incorrect topic coverage")
    return grades, queries, pools, total


def rerank(model, query, pool, k, chars, *, use_excerpt=False):
    ids = list(pool)[: max(k, 10)]
    if k:
        if use_excerpt:
            from zettelforge.passages import excerpt

            docs = [excerpt(pool[p], query, chars)[0] for p in ids[:k]]
        else:
            docs = [pool[p][:chars] for p in ids[:k]]
        scores = model.rerank(query, docs)
        order = sorted(zip(scores, ids[:k], strict=True), key=lambda item: item[0], reverse=True)
        ids = [i for _, i in order] + ids[k:]
    return ids[:10]


def lexical_pool(query, pool):
    from zettelforge.sqlite_backend import SQLiteBackend

    store = SQLiteBackend(db_path=":memory:")
    store.initialize()
    try:
        if not store._fts_available:
            raise RuntimeError("FTS5 required")
        with store.write_transaction():
            for doc, text in pool.items():
                index_passage(store, doc, text)
        results = store.search_lexical(query, k=32)
        return {n.id: pool[n.id] for n, _ in results}
    finally:
        store.close()


def run(data):
    grades, queries, pools, total = load(data)
    with runtime() as (_, meta):
        from zettelforge.config import get_config
        from zettelforge.memory_manager import _get_reranker

        cfg = get_config().retrieval
        k, chars = cfg.rerank_max_candidates, cfg.rerank_doc_chars
        lexical = {q: lexical_pool(queries[q], pools[q]) for q in queries}
        model = _get_reranker()
        list(model.rerank("benchmark warmup", ["first", "second"]))
        scores = {}
        metrics = {}
        arms = [
            ("supplied", 0, 0),
            ("lexical", 0, 0),
            ("default", k, chars),
            ("longer", k, 512),
            ("wider", 32, chars),
        ]
        if meta["product"] != "2.10.0":
            arms.append(("excerpt", k, chars))
        for mode, head, limit in arms:
            rows = []
            ms = []
            for q in sorted(queries):
                start = time.perf_counter()
                ids = rerank(
                    model,
                    queries[q],
                    pools[q] if mode == "supplied" else lexical[q],
                    head,
                    limit,
                    use_excerpt=mode == "excerpt",
                )
                ms.append(1000 * (time.perf_counter() - start))
                g = grades[q]
                positives = {i for i, v in g.items() if v >= 2}
                rows.append(
                    {
                        **ranking(ids, positives),
                        "ndcg10": ndcg10(ids, g),
                        "judged_slots10": sum(i in g for i in ids) / 10,
                    }
                )
            scores[mode] = rows
            metrics[mode] = {
                "head": head,
                "chars": limit,
                **avg(rows),
                **(timing(ms) if head else {}),
            }
        paired = {
            a + "_to_" + b: compare(scores[a], scores[b], "ndcg10")
            for a, b in [
                ("supplied", "lexical"),
                ("lexical", "default"),
                ("default", "longer"),
                ("default", "wider"),
            ]
        }
        extra = {}
        if "excerpt" in metrics:
            extra["excerpt_experiment"] = {
                "metrics": metrics.pop("excerpt"),
                "prefix_to_excerpt": compare(scores["default"], scores["excerpt"], "ndcg10"),
            }
    return {
        **extra,
        "track": "trec",
        "inputs": FILES,
        "runtime": meta,
        "scope": "MS MARCO noncommercial research. Supplied file order as reference only. Rerank SQLite FTS5 results within each topic's pool. Timed passage selection and cross-encoder only. Default uses the original prefix. The additional candidate experiment uses query-aware excerpts. NIST linear gain, binary grade >=2. Single warm pass. No CTI relevance claim.",
        "topics_with_full_32": sum(len(v) == 32 for v in lexical.values()),
        "candidate_rows": total,
        "selected_rows": sum(map(len, pools.values())),
        "topics": len(queries),
        "judgments": sum(map(len, grades.values())),
        "metrics": metrics,
        "paired_ndcg10": paired,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    write_result(args.output, run(args.data))
