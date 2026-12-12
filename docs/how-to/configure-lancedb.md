---
title: "Tune LanceDB Vector Search"
description: "Configure embedding models, recover the local vector index and evaluate optional IVF_FLAT search."
diataxis_type: "how-to"
audience: "Platform engineers optimizing retrieval performance, CTI analysts tuning search quality"
tags: [lancedb, vector-search, embeddings, configuration, tuning, retrieval]
last_updated: "2026-12-11"
version: "2.10.0"
---

# Tune LanceDB Vector Search

Configure LanceDB vector search for optimal retrieval quality. Adjust embedding model, index parameters, similarity threshold, and entity boost to balance precision and recall for your CTI workload.

## Windows storage

Use a local NTFS directory for the store and check vector readback after the first write.
During qualification on Windows, LanceDB 0.42.1 failed to create its manifest on an exFAT
volume. The same smoke test succeeded on NTFS. A successful text search alone can come
from the SQLite fallback. See [vector checks and recovery](maintain-lancedb.md).

## Prerequisites

- ZettelForge installed (`pip install zettelforge`)
- Stored notes to test against (see [Store Threat Actor](store-threat-actor.md))

## Steps

### 1. Configure the embedding model

Edit `config.yaml`:

```yaml
embedding:
  provider: fastembed
  model: nomic-ai/nomic-embed-text-v1.5-Q
  dimensions: 768
```

Or set via environment variables:

```bash
export ZETTELFORGE_EMBEDDING_PROVIDER=fastembed
export AMEM_EMBEDDING_MODEL=nomic-ai/nomic-embed-text-v1.5-Q
```

Supported configurations:

| Provider | Config value | Model | Dimensions | Notes |
|----------|-------------|-------|------------|-------|
| fastembed (default) | `fastembed` | `nomic-ai/nomic-embed-text-v1.5-Q` | 768 | In-process ONNX, cache the model before offline use |
| Ollama (optional) | `ollama` | `nomic-embed-text-v2-moe:latest` | 768 | Requires Ollama running on `embedding.url` |
| llama.cpp server | `ollama` | `nomic-embed-text-v2-moe.gguf` | 768 | Any Ollama-compatible API endpoint |

> [!WARNING]
> Changing the embedding model after data has been indexed requires a full re-index. Existing vectors become incompatible with new model embeddings. Run `python scripts/rebuild_index.py` after changing models.

### 2. Verify embedding connectivity

```python
from zettelforge.vector_memory import get_embedding

vector = get_embedding("APT28 uses Cobalt Strike for command and control")
print(f"Embedding dimensions: {len(vector)}")
print(f"First 5 values: {vector[:5]}")
```

Expected: `Embedding dimensions: 768`

If the selected provider fails or returns invalid vectors, the client logs
`embedding_unavailable` and returns an empty list. SQLite retains the note
and graph and lexical retrieval stay available. A subsequent call retries
the provider. Rebuild the index after recovery to include missed notes.
Use `ZETTELFORGE_EMBEDDING_PROVIDER=mock` only with disposable test data.
The mock produces deterministic vectors without contacting an HTTP service.
An explicit `ollama` configuration enables HTTP embeddings.

### 3. Compare retrieval settings

Use `mm.recall(query, domain="cti", k=5)` and repeat with a larger `k`.
Compare source IDs with a labeled set and measure latency after model warmup.
The [retrieval reference](../reference/retrieval-policies.md) explains
the in-memory fallback threshold and entity boost. These are constructor
options on `VectorRetriever`. Setting them in YAML alone does not change
the manager's vector search.

### 4. Choose exact or approximate search

Exact cosine search is the default. For larger domains, an offline rebuild
can create a cosine IVF_FLAT index on tables meeting a caller-selected row
threshold. It partitions vectors into roughly the square root of the row
count and keeps full precision within each partition. With approximate
search, relevant neighbors can fall outside the probed partitions.
Compare recall at your chosen result count and median and p95 latency on
the same labeled queries before choosing a threshold. A table crossing
the threshold during ingestion needs a new rebuild to opt in.

### 5. Configure the data directory

```bash
export AMEM_DATA_DIR=/data/zettelforge
```

With no environment override, the default directory contains these files.

```
~/.amem/
  zettelforge.db       # Canonical notes, markings, graph and FTS5
  vectordb/            # Derived LanceDB vector tables
  entity_aliases.json  # Local alias mappings
```

### 6. Rebuild the index after configuration changes

Stop active readers, writes and maintenance jobs. Use the repository
checkout with a working embedding provider. Reserve space for a second
copy of the vector tables and the SQLite write transaction.

```bash
python scripts/rebuild_index.py
# Example threshold, chosen by the operator. Requires LanceDB's IvfFlat API.
python scripts/rebuild_index.py --ann-min-rows 50000
# Explicit legacy input in a separate output directory.
python scripts/rebuild_index.py --jsonl archive/notes.jsonl --lance archive/vectors
```

The default input is `zettelforge.db`. Use `--sqlite FILE` for another
SQLite store. The default output is `vectordb` beside the source. The
rebuild re-embeds notes in batches, validates each domain, and replaces
the `notes_*` tables. SQLite updates its saved vectors in the same run.
Publication errors roll back table renames and the SQLite transaction.
After an abrupt process or machine stop, keep clients offline and rerun
the rebuild from SQLite. Rebuild without `--ann-min-rows` to return to
exact search. Recheck recall periodically as the data distribution changes.
