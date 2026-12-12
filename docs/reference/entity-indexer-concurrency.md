---
title: "Entity Indexer Concurrency Reference"
description: "How EntityIndexer coordinates updates and JSON snapshots, retries file replacement and handles concurrent readers and writers."
diataxis_type: "reference"
audience: "Senior CTI Practitioner, Python developers integrating with ZettelForge"
tags:
  - entity-indexer
  - concurrency
  - thread-safety
  - atomicity
  - locking
last_updated: "2026-12-11"
version: "2.11.0"
---

# Entity Indexer Concurrency Reference

`zettelforge.entity_indexer.EntityIndexer` maps each entity type and lowercased value to a set of note IDs. It saves this in-memory index to `entity_index.json` in the data directory by default. For normal lookups, [MemoryManager.recall_entity()](memory-manager-api.md#recall_entity) checks the store's entity mappings first and can fall back to this index.

## Concurrency Guarantees

**Use one writer per index file.** Each instance has its own `threading.RLock`. Separate instances and processes can overwrite each other's snapshots. There is no file lock or merge between snapshots.

| Operation | Coordination within one instance |
|---|---|
| `add_note()`, `remove_note()` | Hold the lock while updating mappings and marking the index dirty. Removal prunes empty value sets and keeps the parent type. |
| `load()` | Holds the lock while reading JSON and restoring known buckets. Reloading can replace pending changes. |
| `save()` | Holds the lock from snapshot creation through file replacement, including retries. |
| `get_note_ids()`, `search_entities()`, `stats()` | Read mutable structures without the lock. Coordinate these calls with writers if you need consistent results. Iteration can fail during mutation. |
| `build()` | Resets and repopulates the index in multiple steps. Run it in isolation. It cancels the pending timer and saves before returning. |

## Background Flush Timer

The first mutation starts a five-second daemon timer. Further changes share the pending timer without restarting it. The timer and a clean interpreter exit both call `_flush_sync()`, which holds the lock while checking the dirty flag, saving and clearing the flag after success. Calling `save()` directly writes immediately and leaves the dirty flag unchanged. Abrupt termination can lose pending changes.

## Atomicity Model

`save()` writes a temporary file in the destination directory, flushes it, calls `os.fsync()`, closes it and publishes it with `os.replace()`. On filesystems supporting atomic replacement, readers see the previous or new complete file.

**v2.11.0 source** adds a retry for `PermissionError` during replacement, which can occur on Windows when a reader holds the destination open. The published **v2.10.0** release lacks this retry. The indexer reuses the same temporary file and waits 10, 20, 40 and 80 milliseconds between attempts. After five failed attempts, or on a different error, it tries to remove the temporary file and propagates the error. A failed replacement leaves the previous file in place.

## Testing Concurrency

Run the snapshot, cleanup, concurrent mutation and retry regressions from the repository root.

```shell
python -m pytest -q tests/test_entity_indexer_races.py
```
