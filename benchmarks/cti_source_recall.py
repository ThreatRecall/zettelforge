"""Measure default source retrieval on the eight-report CTI fixture.

Run with python benchmarks/cti_source_recall.py from an installed checkout.
The expected report for each question is independent of keyword overlap.
"""

import json
import os
import statistics
import tempfile
import time
from pathlib import Path

import numpy as np

# One relevant source per question in CTI_QUERIES order. Bind to the question,
# so reordering or extending the fixture cannot silently change the labels.
SOURCES = {
    "What tools does APT28 use?": 1,
    "What malware does Lazarus Group deploy?": 2,
    "What tools does MuddyWater use?": 4,
    "What tools does Turla use?": 8,
    "What techniques does Volt Typhoon use?": 3,
    "What CVE did APT28 exploit?": 1,
    "What is CVE-2024-3094?": 6,
    "Link CVE-2026-3055 to a threat actor": 4,
    "What CVE did Lazarus exploit in 2024?": 2,
    "Who is attributed to MOIS?": 4,
    "Who targeted cryptocurrency exchanges?": 2,
    "Who compromised US critical infrastructure?": 3,
    "Who uses SIM swapping and MFA fatigue?": 5,
    "Who hijacked Pakistani APT infrastructure?": 8,
    "When was Server ALPHA compromised?": 7,
    "Is Server ALPHA currently secure?": 7,
    "When was the XZ Utils backdoor discovered?": 6,
    "What APT group uses DROPBEAR and targeted NATO?": 1,
    "Which Iranian group shares infrastructure with OilRig?": 4,
    "Who discovered the XZ Utils backdoor?": 6,
}


def run(root: Path) -> dict:
    os.environ.update(
        AMEM_DATA_DIR=str(root),
        ZETTELFORGE_BACKEND="sqlite",
        ZETTELFORGE_ENRICHMENT_ENABLED="false",
        ZETTELFORGE_EMBEDDING_PROVIDER="fastembed",
    )
    from cti_retrieval_benchmark import CTI_QUERIES, CTI_REPORTS

    from zettelforge import MemoryManager, __version__
    from zettelforge.config import get_config
    from zettelforge.vector_memory import get_embedding_model

    questions = [item["question"] for item in CTI_QUERIES]
    if SOURCES.keys() != set(questions):
        raise ValueError("Update report labels for the changed CTI fixture")
    get_config().retrieval.rerank_enabled = False
    mm = MemoryManager(jsonl_path=str(root / "notes.jsonl"), lance_path=str(root / "vectordb"))
    try:
        for report in CTI_REPORTS:
            note, _ = mm.remember(
                report["content"],
                source_type="threat_report",
                source_ref=report["id"],
                domain="cti",
            )
            if not note.embedding.vector:
                raise RuntimeError("The benchmark requires working local embeddings")

        timings = []
        ranks = []
        for repeat in range(4):
            for query in questions:
                start = time.perf_counter()
                hits = mm.recall(query, domain="cti", k=3)
                elapsed = (time.perf_counter() - start) * 1000
                if repeat == 0:
                    continue
                timings.append(elapsed)
                expected = f"report_{SOURCES[query]:03d}"
                refs = [n.content.source_ref for n in hits]
                ranks.append(refs.index(expected) + 1 if expected in refs else None)
        return {
            "version": __version__,
            "model": get_embedding_model(),
            "notes": mm.store.count_notes(),
            "queries": len(questions),
            "warm_calls": len(ranks),
            "hit_at_1": ranks.count(1) / len(ranks),
            "hit_at_3": 1 - ranks.count(None) / len(ranks),
            "p50_ms": statistics.median(timings),
            "p95_ms": float(np.percentile(timings, 95)),
        }
    finally:
        mm.flush()
        mm.store.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as data_dir:
        print(json.dumps(run(Path(data_dir)), indent=2))
