#!/usr/bin/env python3
"""Offline vector rebuild from SQLite or an explicitly selected legacy JSONL file."""

import argparse
import json
import math
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Iterator
from contextlib import ExitStack, closing, nullcontext
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

import lancedb
from filelock import FileLock

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from zettelforge.config import get_config
from zettelforge.governance_validator import assert_embedding_egress_allowed, source_tlp
from zettelforge.memory_store import get_default_data_dir, lance_note_row, lance_note_schema
from zettelforge.note_schema import MemoryNote
from zettelforge.sqlite_backend import _row_to_note
from zettelforge.vector_memory import get_embedding_batch, get_embedding_model, is_valid_embedding


def _legacy_notes(path: Path) -> Iterator[MemoryNote]:
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield MemoryNote.model_validate_json(line)


def _stage_tables(
    notes: Iterator[MemoryNote],
    stage: Path,
    conn: sqlite3.Connection | None,
    ann_min_rows: int | None,
) -> dict[str, int]:
    db = lancedb.connect(str(stage))
    dimension = get_config().embedding.dimensions
    schema = lance_note_schema(dimension)
    model = get_embedding_model()
    tables = {}
    seen: set[str] = set()
    counts: dict[str, int] = defaultdict(int)
    while batch := list(islice(notes, 128)):
        for note in batch:
            if not note.id or note.id in seen:
                raise ValueError(f"Missing or duplicate note ID: {note.id!r}")
            seen.add(note.id)
            assert_embedding_egress_allowed(source_tlp(note.content.raw, note.metadata.tlp))
        vectors = get_embedding_batch([note.content.raw[:1000] for note in batch])
        rows = defaultdict(list)
        for note, vector in zip(batch, vectors, strict=True):
            if not is_valid_embedding(vector):
                raise ValueError(f"Embedding unavailable for {note.id}")
            note.embedding.vector = vector
            name = f"notes_{note.metadata.domain}"
            rows[name].append(lance_note_row(note))
            if conn is not None:
                conn.execute(
                    "UPDATE notes SET embedding_vector=?, embedding_model=?, "
                    "embedding_dimensions=? WHERE id=?",
                    (json.dumps(vector), model, dimension, note.id),
                )
        for name, group in rows.items():
            if name in tables:
                tables[name].add(group)
            else:
                tables[name] = db.create_table(name, data=group, schema=schema)
            counts[name] += len(group)

    if not counts:
        raise ValueError("No source notes. Refusing to replace the current index.")
    for name, table in tables.items():
        if table.count_rows() != counts[name]:
            raise RuntimeError(f"Incomplete staged table: {name}")
        if ann_min_rows is not None and counts[name] >= ann_min_rows:
            from lancedb.index import IvfFlat

            table.create_index(
                "vector",
                config=IvfFlat(
                    distance_type="cosine", num_partitions=round(math.sqrt(counts[name]))
                ),
            )
            if not table.list_indices():
                raise RuntimeError(f"Missing ANN index: {name}")
    return dict(counts)


def _publish(stage: Path, target: Path, counts: dict[str, int], rollback: ExitStack) -> None:
    """Switch only note tables, leaving other Lance datasets untouched."""
    incoming = sorted(stage.glob("notes_*.lance"))
    if {path.stem for path in incoming} != set(counts):
        raise RuntimeError("Unexpected staged LanceDB layout")
    backup = stage / "previous"
    backup.mkdir()
    for current in target.glob("notes_*.lance"):
        if current.is_symlink() or not (current / "_versions").is_dir():
            raise RuntimeError(f"Unrecognized dataset: {current}")
        old = current.rename(backup / current.name)
        rollback.callback(old.rename, current)
    for table in incoming:
        new = table.rename(target / table.name)
        rollback.callback(new.rename, table)


def rebuild_indexes(
    jsonl_path=None, lance_path=None, *, sqlite_path=None, ann_min_rows: int | None = None
) -> dict[str, int]:
    """Validate the full replacement before publishing it under a writer lock."""
    if sqlite_path and jsonl_path:
        raise ValueError("Choose one source")
    if ann_min_rows is not None and ann_min_rows < 1:
        raise ValueError("--ann-min-rows must be positive")
    source = Path(jsonl_path or sqlite_path or get_default_data_dir() / "zettelforge.db").resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    target = Path(lance_path or source.parent / "vectordb").resolve()
    if jsonl_path and (target.parent / "zettelforge.db").exists() and target.name == "vectordb":
        raise ValueError("Use a separate --lance directory for legacy JSONL alongside SQLite")
    target.mkdir(parents=True, exist_ok=True)
    with (
        FileLock(str(target / ".rebuild.lock"), timeout=0),
        TemporaryDirectory(prefix=".rebuild-", dir=target) as stage,
        ExitStack() as rollback,
        closing(sqlite3.connect(source.as_uri() + "?mode=rw", uri=True))
        if not jsonl_path
        else nullcontext(None) as conn,
    ):
        if conn is None:
            notes = _legacy_notes(source)
        else:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            notes = map(_row_to_note, conn.execute("SELECT * FROM notes"))
        counts = _stage_tables(notes, Path(stage), conn, ann_min_rows)
        _publish(Path(stage), target, counts, rollback)
        if conn is not None:
            conn.commit()
        rollback.pop_all()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--sqlite", help="SQLite file (default AMEM_DATA_DIR/zettelforge.db)")
    source.add_argument("--jsonl", help="Legacy JSONL source")
    parser.add_argument("--lance", help="LanceDB directory (default vectordb beside source)")
    parser.add_argument("--ann-min-rows", type=int, help="Opt into IVF_FLAT at this domain size")
    args = parser.parse_args()
    counts = rebuild_indexes(
        args.jsonl, args.lance, sqlite_path=args.sqlite, ann_min_rows=args.ann_min_rows
    )
    print(f"Rebuilt {sum(counts.values())} notes: {counts}")  # noqa: T201


if __name__ == "__main__":
    main()
