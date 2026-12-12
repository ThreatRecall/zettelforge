"""Compare recent-note SQL and optional IVF_FLAT against exact search on synthetic data."""

import math
import sqlite3
import statistics
import tempfile
import time

import lancedb
import numpy as np
import pyarrow as pa
from lancedb.index import IvfFlat

from zettelforge.sqlite_backend import _SCHEMA_DDL


def measure(label, search, queries):
    elapsed = []
    for query in queries[:5]:
        search(query)
    results = []
    for query in queries:
        start = time.perf_counter()
        results.append(search(query))
        elapsed.append((time.perf_counter() - start) * 1000)
    print(
        f"{label}: {len(elapsed)} calls, p50 {statistics.median(elapsed):.3f} ms, "
        f"p95 {np.percentile(elapsed, 95):.3f} ms"
    )
    return results


def recent_notes():
    db = sqlite3.connect(":memory:")
    db.executescript(_SCHEMA_DDL)
    db.execute("DROP INDEX idx_notes_domain_recent")
    db.execute("CREATE INDEX idx_notes_domain ON notes(domain)")
    db.executemany(
        "INSERT INTO notes(id, created_at, content_raw, domain) VALUES (?, ?, ?, ?)",
        ((str(i), f"{i:08d}", "sample", "cti" if i % 4 else "other") for i in range(100_000)),
    )
    sql = "SELECT * FROM notes WHERE domain = ? ORDER BY created_at DESC LIMIT 200"

    def recent(domain):
        return [row[0] for row in db.execute(sql, (domain,))]

    queries = ["cti"] * 50
    before = measure("domain", recent, queries)
    db.execute("CREATE INDEX idx_notes_domain_recent ON notes(domain, created_at DESC)")
    after = measure("domain + time", recent, queries)
    assert before == after
    db.close()


def vector_index():
    rng = np.random.default_rng(42)
    vectors = rng.standard_normal((10_000, 768), dtype=np.float32)
    queries = rng.standard_normal((100, 768), dtype=np.float32)
    with tempfile.TemporaryDirectory() as root:
        table = lancedb.connect(root).create_table(
            "synthetic",
            pa.table(
                {
                    "id": np.arange(len(vectors)),
                    "vector": pa.FixedSizeListArray.from_arrays(vectors.ravel(), 768),
                }
            ),
        )

        def search(query):
            hits = table.search(query).distance_type("cosine").select(["id"]).limit(10).to_list()
            return {hit["id"] for hit in hits}

        exact = measure("exact", search, queries)
        table.create_index(
            "vector",
            config=IvfFlat(distance_type="cosine", num_partitions=round(math.sqrt(len(vectors)))),
        )
        indexed = measure("IVF_FLAT", search, queries)
        matches = sum(len(a & b) for a, b in zip(exact, indexed, strict=True))
        print(f"recall@10 vs exact: {matches / (10 * len(queries)):.3f}")


if __name__ == "__main__":
    recent_notes()
    vector_index()
