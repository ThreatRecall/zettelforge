"""GUIDE incident-grade proxy for Spec 004. Run as a module in a fresh process.

The original GUIDE labels come from customer analysts. This bounded projection
uses only aggregate alert metadata in an independently prepared public sample.
The labels never enter the notes or queries. Retrieval supplies neighbors to a
fixed classifier. Neither configuration uses a generative model.
"""

import argparse
import csv
import random
import re
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .common import fetch, runtime, timing, write_result

REVISION = "f7eb79f0543ab4a5de33aa3b9bee5573ee153b0b"
PROJECT = "salma-1212/poc-soc-triage"
FILENAME = "incidents_dataset.csv"
URL = f"https://raw.githubusercontent.com/{PROJECT}/{REVISION}/data/{FILENAME}"
DIGEST = "19b76c84ac663b98e6866c46cc4e22e92c81f0df7c09f6344427bd04e9cc184b"
GRADES = ("BenignPositive", "FalsePositive", "TruePositive")
HISTORY, HOLDOUT, K = 32, 15, 5


@dataclass(frozen=True)
class Case:
    org: str
    incident: str
    start: datetime
    end: datetime
    category: str
    text: str
    grade: str


def parse(row: dict[str, str]) -> Case:
    # Only these four pre-disposition fields may enter the index.
    category = row["top_category"]
    detector = row["top_detector"]
    title = row["top_alert_title"]
    techniques = sorted(set(re.findall(r"T\d{4}(?:\.\d{3})?", row["mitre_techniques"])))
    text = f"{category} detector{detector} title{title} {' '.join(techniques)}".strip()
    start = datetime.fromisoformat(row["first_seen"])
    end = datetime.fromisoformat(row["last_seen"])
    if not row["OrgId"] or not row["IncidentId"] or row["IncidentGrade"] not in GRADES:
        raise ValueError("Unusable group, incident or outcome")
    if start.tzinfo is None or end.tzinfo is None or start > end:
        raise ValueError("Invalid incident window")
    return Case(row["OrgId"], row["IncidentId"], start, end, category, text, row["IncidentGrade"])


def split(cases: list[Case], history: int = HISTORY, holdout: int = HOLDOUT):
    """Keep each organization isolated and every projected text unique within it."""
    grouped = defaultdict(list)
    ids = set()
    for case in cases:
        key = case.org, case.incident
        if key in ids:
            raise ValueError("Repeated incident in incident-level input")
        ids.add(key)
        grouped[case.org].append(case)
    for org in sorted(grouped):
        rows = grouped[org]
        if len(rows) < history + holdout:
            continue
        seen = set()
        train = []
        for row in sorted(rows, key=lambda item: (item.end, item.incident)):
            if row.text not in seen:
                seen.add(row.text)
                train.append(row)
                if len(train) == history:
                    break
        if len(train) != history:
            continue
        test = []
        for row in sorted(rows, key=lambda item: (item.start, item.incident)):
            if row.start > train[-1].end and row.text not in seen:
                seen.add(row.text)
                test.append(row)
                if len(test) == holdout:
                    yield train, test
                    break


def predict(train: list[Case], category: str, hits: list[Case]) -> str:
    """Category distribution with one organization-prior vote and optional neighbors."""
    prior = Counter(row.grade for row in train)
    category_votes = Counter(row.grade for row in train if row.category == category)
    neighbors = Counter(row.grade for row in hits)

    def score(grade: str) -> float:
        return category_votes[grade] + prior[grade] / len(train) + neighbors[grade]

    # Tie order is fixed by GRADES. No test outcomes or future data are used.
    return max(GRADES, key=score)


def metrics(pairs: list[tuple[str, str]]) -> dict:
    if not pairs:
        raise ValueError("No evaluation cases")
    support = Counter(x for x, _ in pairs)
    predicted = Counter(y for _, y in pairs)
    correct = Counter(x for x, y in pairs if x == y)
    f1 = {grade: 2 * correct[grade] / max(1, support[grade] + predicted[grade]) for grade in GRADES}
    return {
        "n": len(pairs),
        "support": dict(support),
        "f1": f1,
        "macro_f1": statistics.mean(f1.values()),
        "tp_recall": correct["TruePositive"] / support["TruePositive"]
        if support["TruePositive"]
        else None,
    }


def paired_summary(groups: list[list[tuple[str, str, str]]]) -> dict:
    """Resample organizations, preserving the same cases for both arms."""
    if not groups:
        raise ValueError("No eligible organizations")

    def score(sample, arm):
        return metrics([(row[0], row[arm]) for group in sample for row in group])

    a, b = score(groups, 1), score(groups, 2)
    rng = random.Random(42)  # noqa: S311 - reproducible cluster bootstrap
    diffs = []
    for _ in range(1000):
        sample = rng.choices(groups, k=len(groups))
        diffs.append(score(sample, 2)["macro_f1"] - score(sample, 1)["macro_f1"])
    diffs.sort()
    return {
        "no_memory": a,
        "with_memory": b,
        "delta_macro_f1": b["macro_f1"] - a["macro_f1"],
        "paired_organization_bootstrap_95pct_delta_macro_f1": [diffs[24], diffs[974]],
        "prediction_changes": sum(x != y for group in groups for _, x, y in group),
        "corrected": sum(x != z == y for group in groups for z, x, y in group),
        "new_errors": sum(x == z != y for group in groups for z, x, y in group),
    }


def benchmark(cases: list[Case], root: Path, meta: dict) -> dict:
    from zettelforge import MemoryManager
    from zettelforge.config import get_config
    from zettelforge.vector_memory import get_embedding, reset_embedding_cache_for_tests

    get_config().retrieval.rerank_enabled = False
    if not get_embedding("warm up"):
        raise RuntimeError("FastEmbed unavailable for GUIDE")
    groups = []
    latencies = []
    ingested = 0
    ingest_seconds = 0.0
    returned = 0
    for i, (train, test) in enumerate(split(cases)):
        reset_embedding_cache_for_tests()
        folder = root / str(i)
        folder.mkdir()
        manager = MemoryManager(str(folder / "notes.jsonl"), str(folder / "vectors"))
        try:
            by_note = {}
            begin = time.perf_counter()
            for j, row in enumerate(train):
                note, _ = manager.remember(row.text, source_ref=f"history-{j}", domain="incident")
                if not note or not note.embedding.vector:
                    raise RuntimeError(f"Missing embedded history at position {ingested + j}")
                if note.id in by_note:
                    raise RuntimeError(f"Repeated note ID at position {ingested + j}")
                by_note[note.id] = row
            manager.flush()
            ingest_seconds += time.perf_counter() - begin
            if manager.store.count_notes() != len(train):
                raise RuntimeError("History count mismatch")
            table = manager._lance_store.lancedb.open_table("notes_incident")
            if table.count_rows() != len(train) or not manager.store._fts_available:
                raise RuntimeError("Incomplete index coverage")
            ingested += len(by_note)
            scores = []
            for row in test:
                begin = time.perf_counter()
                notes = manager.recall(row.text, k=K, domain="incident")
                latencies.append((time.perf_counter() - begin) * 1000)
                hits = [by_note[n.id] for n in notes]
                if any(
                    h.org != row.org or h.incident == row.incident or h.end >= row.start
                    for h in hits
                ):
                    raise RuntimeError("Ineligible history returned")
                returned += len(hits)
                scores.append(
                    (
                        row.grade,
                        predict(train, row.category, []),
                        predict(train, row.category, hits),
                    )
                )
            groups.append(scores)
        finally:
            manager.flush()
            manager.indexer._flush_sync()
            manager.store.close()

    return {
        "track": "Microsoft GUIDE incident outcome proxy",
        "status": "measured",
        "runtime": {**meta, "reranker": None, "rerank_threads": None},
        "command": "python -m benchmarks.qualification.guide --data ../spec004-data/guide --output benchmarks/qualification/results/guide.json",
        "source": {
            "original": "https://www.kaggle.com/datasets/Microsoft/microsoft-security-incident-prediction",
            "license": "CDLA-Permissive-2.0 (GUIDE)",
            "subset": URL,
            "sha256": DIGEST,
            "projection": f"https://github.com/{PROJECT}/blob/{REVISION}/01_extract_and_simulate.py",
            "incident_count": len(cases),
            "organization_count": len({row.org for row in cases}),
        },
        "scope": {
            "included_organizations": len(groups),
            "excluded_organizations": len({row.org for row in cases}) - len(groups),
            "excluded_incidents": len(cases) - ingested - len(latencies),
            "history_per_organization": HISTORY,
            "test_per_organization": HOLDOUT,
            "split": "Earliest distinct histories by last_seen, then first distinct queries by first_seen strictly after all history. No repeated projected texts within an organization.",
            "features": ["top_category", "top_detector", "top_alert_title", "mitre_techniques"],
            "classifier": "Category grade counts plus one vote distributed by organization history. The retrieval arm adds one grade vote per returned neighbor. Ties follow listed class order.",
            "tie_order": GRADES,
            "bootstrap": "1000 paired organization resamples, seed 42. Zero F1 for absent classes.",
        },
        "run": {
            "backend": "SQLite and LanceDB",
            "rerank": False,
            "enrichment": False,
            "ingested": ingested,
            "rejections": 0,
            "ingest_seconds": ingest_seconds,
            "queries": len(latencies),
            "k": K,
            "neighbors": returned,
            "timing_scope": "One manager recall per query including access tracking, after ingestion. Excludes model initialization, voting and bootstrap.",
            **timing(latencies),
        },
        "metrics": paired_summary(groups),
        "limitations": [
            "Third-party grade/organization-stratified GUIDE_Train aggregation, not the official test partition. Upstream grouping used IncidentId alone. Raw evidence parity not verified.",
            "Anonymized timestamps are perturbed. Aggregate alert features span each incident. This is an offline proxy, not live triage or a reconstruction of decisions at alert time.",
            "Eligibility favors organizations with diverse history. Incident outcomes are not relevance judgments. The small cohort and single host do not establish production performance.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    path = fetch(args.data, FILENAME, URL, DIGEST)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        cases = [parse(row) for row in csv.DictReader(stream)]
    with runtime() as (root, meta):
        report = benchmark(cases, root, meta)
    write_result(args.output, report)


if __name__ == "__main__":
    main()
