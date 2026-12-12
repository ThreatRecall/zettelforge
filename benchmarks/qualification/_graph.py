"""Shared runner for the three external, label-blind graph evaluations."""

import argparse
import re
from collections import Counter, defaultdict
from pathlib import Path

from .common import fetch, runtime, write_result


def ratio(a, b):
    return round(a / b, 6) if b else None


def normalize(text):
    return re.sub(r"[\s-]+", "-", text.strip().casefold())


def get_data(data, url, digest):
    """Fetch only fixed HTTPS artifacts. Check cached inputs on every run."""
    return fetch(data, url.rsplit("/", 1)[-1], url, digest).read_bytes()


def configuration(meta, embedded):
    # No reranking or generative inference on these ingestion and direct lookup routes.
    return {
        **meta,
        "backend": "sqlite",
        "llm": "mock",
        "embedding_provider": "fastembed",
        "embedded_notes": embedded,
        "reranker": None,
        "rerank_threads": None,
    }


def store_reports(manager, reports, *, chunked=True):
    """Ingest raw report text only, then read back committed notes by opaque ref.

    Chunking may stop mid-report on a policy rejection. Count retained chunks
    even in that case and propagate all unexpected errors.
    """
    from zettelforge.governance_validator import GovernanceViolationError
    from zettelforge.memory_defense import MemoryAnomalyError
    from zettelforge.prompt_injection_guard import PromptInjectionError

    refs = {}
    blocked = Counter()
    for i, (key, body) in enumerate(reports.items()):
        ref = f"report_{i}"
        refs[ref] = key
        try:
            write = manager.remember_chunked if chunked else manager.remember
            write(body, source_type="threat_report", source_ref=ref, domain="cti")
        except (GovernanceViolationError, MemoryAnomalyError, PromptInjectionError) as error:
            blocked[type(error).__name__] += 1
    saved = defaultdict(list)
    for note in manager.store.iterate_notes():
        ref, _, suffix = note.content.source_ref.partition("#c")
        saved[refs[ref]].append((int(suffix or 0), note.content.raw))
    return {k: [s for _, s in sorted(v)] for k, v in saved.items()}, {
        "reports": len(reports),
        "reports_with_any_notes": len(saved),
        "stored_notes": sum(map(len, saved.values())),
        "blocked_report_writes": dict(blocked),
    }


def run(name, license_name, files, evaluate):
    parser = argparse.ArgumentParser(description=f"Run the {name} test split on v2.10.0.")
    parser.add_argument("--data", type=Path, required=True, help="Cache for pinned upstream files")
    parser.add_argument("--output", type=Path, required=True, help="Aggregate JSON output")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    inputs = {key: get_data(args.data, *item) for key, item in files.items()}

    with runtime() as (tmp, meta):
        from zettelforge import MemoryManager

        manager = MemoryManager(str(tmp / "notes.jsonl"), str(tmp / "vectordb"))
        try:
            results = evaluate(inputs, manager)
            stored = manager.store.count_notes()
            embedded = sum(bool(n.embedding.vector) for n in manager.store.iterate_notes())
            if not stored or embedded != stored:
                raise RuntimeError(f"Only {embedded} of {stored} notes have embeddings")
        finally:
            manager.flush()
            # Flush before temporary cleanup, or the atexit hook recreates the index.
            manager.indexer._flush_sync()
            manager.store.close()
    record = {
        "benchmark": name,
        "version": meta["product"],
        "split": "test",
        "license": license_name,
        "inputs": {k: {"url": url, "sha256": digest} for k, (url, digest) in files.items()},
        "config": configuration(meta, embedded),
        "command": f"python -m benchmarks.qualification.{name} --data ../spec004-data/{name} --output benchmarks/qualification/results/{name}.json",
        **results,
    }
    write_result(args.output, record)
