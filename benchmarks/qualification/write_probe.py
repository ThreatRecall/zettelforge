"""Supplemental controlled LanceDB write cost, independent of text processing."""

import argparse
import statistics
import time
from pathlib import Path

from .common import BASELINES, runtime, write_result


def trial(directory, batch):
    from zettelforge.memory_store import MemoryStore, lance_note_row
    from zettelforge.note_schema import Content, Embedding, MemoryNote, Semantic

    store = MemoryStore(
        str(directory / "notes.jsonl"), str(directory / "vectors"), embedding_dim=768
    )
    if store.lancedb is None:
        raise RuntimeError("LanceDB required")
    rows = []
    for i in range(64):
        vector = [0.0] * 768
        vector[i] = 1.0
        note = MemoryNote(
            id=f"synthetic-{i}",
            created_at="2026-01-01",
            updated_at="2026-01-01",
            content=Content(
                raw=f"synthetic passage {i}", source_type="report", source_ref=f"report#c{i}"
            ),
            semantic=Semantic(context=""),
            embedding=Embedding(vector=vector),
        )
        note.metadata.domain = "cti"
        rows.append(note)
    try:
        start = time.perf_counter()
        if batch == 1:
            for note in rows:
                store._index_in_lance(note)
        else:
            for i in range(0, len(rows), batch):
                store.index_chunks(rows[i : i + batch])
        elapsed = time.perf_counter() - start
        table = store.lancedb.open_table("notes_cti")
        table.checkout_latest()
        contents = table.to_arrow().to_pylist()
        if len(contents) != len(rows) or {v["id"]: v for v in contents} != {
            n.id: lance_note_row(n) for n in rows
        }:
            raise RuntimeError("Incorrect vector projection")
        return round(elapsed * 1000, 3)
    finally:
        store._lance_maintenance.stop()


def measure(expected=None):
    with runtime() as (root, meta):
        if expected and meta["product"] != expected:
            raise ValueError("Unexpected imported product version")
        sizes = [1] if meta["product"] == "2.10.0" else [1, 32]
        samples = {str(size): [] for size in sizes}
        for run in range(4):
            for size in sizes if run % 2 == 0 else reversed(sizes):
                elapsed = trial(root / f"trial-{run}-{size}", size)
                if run:
                    samples[str(size)].append(elapsed)
    return {
        "runtime": meta,
        "scope": "64 synthetic 768-dimensional vectors. Fresh table per trial. One warm-up then three trials per batch size. Time includes all writes and excludes data preparation, embedding, readback and cleanup.",
        "verified_rows_per_trial": 64,
        "milliseconds_by_batch_size": samples,
        "median_ms": {key: statistics.median(values) for key, values in samples.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expect-version", choices=tuple(BASELINES))
    args = parser.parse_args()
    write_result(args.output, measure(args.expect_version))
