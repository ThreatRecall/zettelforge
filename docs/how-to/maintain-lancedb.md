---
title: "Maintain LanceDB Indexes"
description: "Periodically compact LanceDB tables, clean up old version chains, and manage index health to prevent performance degradation on write-heavy workloads."
diataxis_type: "how-to"
audience: "Platform engineers maintaining ZettelForge deployments with high write volumes"
tags: [lancedb, maintenance, compaction, version-cleanup, performance]
last_updated: "2026-12-11"
version: "2.10.0"
---

# Maintain LanceDB Indexes

Use the local `vectordb/` directory for vector search. SQLite holds the
authoritative notes. Compact fragmented tables to improve write performance.
Rebuild from SQLite after an embedding model change or missed vector writes.

## Check table health

Run the maintenance CLI with the data directory that contains `vectordb/`.
The example uses the default location. Substitute your `AMEM_DATA_DIR`
if you have set one.

```bash
python -m zettelforge.scripts.compact_lance --data-dir ~/.amem --all --dry-run
```

The JSON report lists each table's row count, fragment count and disk use.
Compare these figures and write latency over time. To check version counts
and see which tables have vector indexes, run the following in the same
environment as ZettelForge.

```python
import lancedb
from zettelforge.memory_store import get_default_data_dir, lance_table_names

db = lancedb.connect(str(get_default_data_dir() / "vectordb"))
for name in lance_table_names(db):
    table = db.open_table(name)
    print(name, table.count_rows(), len(table.list_versions()), table.list_indices())
```

## Control version retention and compaction

`MemoryStore` starts background version cleanup lazily when indexing.
By default, each registered table is checked every 60 minutes for versions
older than 3,600 seconds. Set `lance.cleanup_interval_minutes` to `0` to
disable this cleanup. Set `lance.cleanup_older_than_seconds` to match the
history your deployment needs to retain.

If fragments accumulate and write latency rises, pause writers and
background maintenance. Select a table from the dry run and compact it.

```bash
python -m zettelforge.scripts.compact_lance --data-dir ~/.amem --table notes_cti --mode compact --force
```

The CLI requires `--force` for changes. Use `--mode optimize` when you
also want LanceDB to prune versions and maintain existing indexes. Review
`totals.errors` and compare before and after fragment counts. Repeat the
dry run to verify the row count before resuming writes.

## Rebuild offline and choose a search mode

Stop readers, writers and maintenance jobs. Back up SQLite, verify the
configured embedding provider is available and reserve disk space for a
second copy of the vector tables and the SQLite write transaction. Run
one of these commands from the repository checkout.

```bash
# Exact cosine search in every domain.
python scripts/rebuild_index.py

# Example policy for approximate search in larger domains.
python scripts/rebuild_index.py --ann-min-rows 50000
```

The threshold applies independently to each domain at rebuild time. The
second command creates a cosine IVF_FLAT index with `round(sqrt(rows))`
partitions for each table with at least 50,000 rows. Smaller tables use
exact search. Ingestion never enables IVF_FLAT automatically. Compare
recall@k and median and p95 latency against exact search on representative
queries before adopting a threshold. Omit `--ann-min-rows` on a subsequent
rebuild to restore exact search.

The script reads `zettelforge.db` in the data directory by default.
`--sqlite FILE` selects a different database. `--lance DIR` overrides the
default `vectordb/` beside the source. Use a separate output directory for
legacy `--jsonl FILE` imports. A rebuild replaces **all** `notes_*` tables
in the destination, including removal of domains absent from the input.

The SQLite rebuild holds a writer lock while re-embedding notes, validating
staged tables and updating saved vectors. Empty input or an invalid embedding
aborts publication. The script rolls back table renames on handled errors.
A process or machine failure can interrupt the sequence of renames.
Keep clients offline and rerun from SQLite after an interruption. Check
the reported per-domain counts and sample queries before restarting clients.

## Related

- [Configure LanceDB](configure-lancedb.md)
- [Configuration reference](../reference/configuration.md)
- [Retrieval policies](../reference/retrieval-policies.md)
