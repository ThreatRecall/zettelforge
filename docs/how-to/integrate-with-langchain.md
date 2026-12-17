---
title: "Retrieve source-linked threat intelligence with LangChain"
description: "Use ZettelForgeRetriever to find a synthetic CVE report and inspect its source, note ID and handling label in a LangChain Document."
diataxis_type: "how-to"
audience: "Python developers building LangChain applications over cyber threat intelligence"
tags: [langchain, retriever, cti, provenance]
last_updated: "2026-12-16"
version: "2.13.1"
---

# Retrieve source-linked threat intelligence with LangChain

Which report mentioned a CVE, and can a reviewer cleared for public information
see it? This example writes two **fictional** reports in a temporary store and
checks that the retriever returns only the TLP:CLEAR report.

## Install the retriever

Use a clean Python 3.11+ virtual environment. The published
[ZettelForge package](https://pypi.org/project/zettelforge/2.13.1/) includes
the retriever. Its `langchain` extra installs `langchain-core`.

```bash
python -m pip install "zettelforge[langchain]==2.13.1"
```

## Run the example

Save this as `retrieve_report.py` and run `python retrieve_report.py` in a
fresh process. Set the storage and model options before importing ZettelForge.
The example uses deterministic mock embeddings so it needs no model download,
LLM service or API key after installation. It checks the LangChain interface,
source references and marking filter. It does not measure semantic ranking.

```python
import logging
import os
from tempfile import TemporaryDirectory

with TemporaryDirectory() as root:
    os.environ.update(
        AMEM_DATA_DIR=root,
        ZETTELFORGE_TELEMETRY_DIR=root,
        ZETTELFORGE_LOG_LEVEL="ERROR",
        ZETTELFORGE_EMBEDDING_PROVIDER="mock",
        ZETTELFORGE_RERANK_ENABLED="false",
        ZETTELFORGE_LLM_NER_ENABLED="false",
        ZETTELFORGE_ENRICHMENT_ENABLED="false",
        LANGSMITH_TRACING="false",
        LANGCHAIN_TRACING_V2="false",
    )
    from zettelforge import MemoryManager
    from zettelforge.integrations.langchain_retriever import ZettelForgeRetriever

    memory = MemoryManager()
    try:
        for label in ("CLEAR", "RED"):
            memory.remember(
                f"Exercise {label} mentions CVE-2024-3094.",
                source_type="report",
                source_ref=f"exercise-{label.lower()}",
                domain="cti",
                tlp=label,
            )

        retriever = ZettelForgeRetriever(
            memory_manager=memory, domain="cti", max_tlp="CLEAR", k=5
        )
        docs = retriever.invoke("CVE-2024-3094")
        assert [d.metadata["source_ref"] for d in docs] == ["exercise-clear"]
        print(docs[0].metadata["source_ref"], docs[0].page_content)
    finally:
        memory.store.close()
        logging.shutdown()
```

Expected output

```text
exercise-clear Exercise CLEAR mentions CVE-2024-3094.
```

The example uses `exercise-clear` as an identifier for its synthetic report.
For real notes, supply a stable reference that an authorized analyst can
resolve to the original report. Check the passage before quoting it. A source
reference alone cannot establish that a claim is true.

## Use an existing store

Pass your application's `MemoryManager` to
[ZettelForgeRetriever](https://github.com/ThreatRecall/zettelforge/blob/v2.13.1/src/zettelforge/integrations/langchain_retriever.py).
Use the embedding provider and dimensions that built the index. Keep the
example's mock settings out of your real store.

- `invoke(query)` calls [MemoryManager.recall](../reference/memory-manager-api.md)
  and returns a list of LangChain `Document` objects. Handle an empty list
  without inventing a source or raising the TLP ceiling.
- Each document's `page_content` contains the stored text. Its `metadata`
  includes `note_id`, `source_type`, `source_ref`, `created_at`, `domain`
  and `tlp`. Retain the note ID alongside the source for later review.
- Set `k` for the result limit and `domain` for the intended collection.
  `include_links` and `exclude_superseded` both default to `True`.
  Set `max_tlp` from the user's approved handling scope.
- Enforce permissions in the host application. A caller who can change filters
  can change the query scope. Review [provider settings](../reference/configuration.md),
  traces and downstream prompts before passing any document to another system.

Ordinary recall can update access records. If the task requires read-only
review of a previously recorded decision, use the
[dedicated MCP decision reader](review-decisions-over-mcp.md). It can replay
reviewed evidence but cannot search arbitrary notes.
