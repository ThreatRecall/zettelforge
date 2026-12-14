"""Controlled Spec 006 replay. Run each source tree in a fresh Python process."""

import argparse
import hashlib
import logging
import os
import platform
import sqlite3
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from .common import (
    COMMITS,
    PREVIOUS,
    SPEC007_CANDIDATES,
    product_digest,
    timing,
    verify_digest,
    write_result,
)

MON = datetime(2026, 12, 7, 9, tzinfo=UTC)
TUE, WED, THU, FRI, SAT, SUN = (MON + timedelta(days=n) for n in range(1, 7))
HOUR = timedelta(hours=1)
EXPIRY = MON + timedelta(days=24)


def legacy(root):
    """Repeat the same valid-time query on the two pre-existing graph paths."""
    from zettelforge.knowledge_graph import KnowledgeGraph
    from zettelforge.sqlite_backend import SQLiteBackend

    sql = SQLiteBackend(data_dir=root)
    graph = KnowledgeGraph(str(root))
    edge = ("asset", "mail", "exception", "review", "COVERED_BY")
    counts = {"sqlite": [], "jsonl": []}
    sql.initialize()
    try:
        for end in (EXPIRY, TUE):
            props = {
                "note_id": "policy",
                "valid_from": MON.isoformat(),
                "valid_until": end.isoformat(),
            }
            sql.add_kg_edge(*edge, properties=props)
            graph.add_edge(*edge, properties=props)
            counts["sqlite"].append(len(sql.get_kg_neighbors(*edge[:2], at_time=WED)))
            counts["jsonl"].append(len(graph.get_neighbors(*edge[:2], at_time=WED)))
    finally:
        sql.close()
    return counts


def grid(memory, scope):
    """Independent truth table. Each row fixes the receipt cutoff, each column the valid time."""
    # Latest revision first, then its half-open validity window. The correction
    # closes the exception on Tuesday. Saturday retracts even Monday's coverage.
    before = timedelta(microseconds=1)
    times = (MON - before, MON, TUE - before, TUE, WED, EXPIRY - before, EXPIRY)
    empty = [None] * len(times)
    original = [None, "v1", "v1", "v1", "v1", "v1", None]
    corrected = [None, "v2", "v2", None, None, None, None]
    rows = (
        (MON + HOUR - before, empty),
        (MON + HOUR, original),
        (WED, original),
        (FRI - before, original),
        (FRI, corrected),
        (SAT - before, corrected),
        (SAT, empty),
    )
    exact = future = 0
    received = {"v1": MON + HOUR, "v2": FRI, "v3": SAT}
    for known_at, row in rows:
        for valid_at, expected in zip(times, row, strict=True):
            actual = [
                f["revision_id"] for f in memory.facts(scope, valid_at=valid_at, known_at=known_at)
            ]
            exact += actual == ([] if expected is None else [expected])
            future += sum(received[rev] > known_at for rev in actual)
    return {"cutoffs": len(times) * len(rows), "exact": exact, "future_revisions": future}


def tied_updates(open_store, scope, original, source):
    """Two independent writers attempt to replace the same parent at the same instant."""
    first = open_store("writers")
    second = open_store("writers")
    first.record_fact(original, source_text=source)
    ready = Barrier(2, timeout=10)

    def attempt(store, key):
        child = original.model_copy(update={"revision_id": key, "prior_revision_id": "v1"})
        ready.wait()
        try:
            store.record_fact(child, source_text=source)
        except ValueError:
            return None
        return key

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = list(filter(None, pool.map(attempt, (first, second), ("a", "b"))))
    at_tie = open_store("writers").facts(scope, valid_at=MON, known_at=MON + HOUR)
    return len(winners) == 1 and [f["revision_id"] for f in at_tie] == winners


def replay_probe(root):
    from zettelforge.decision_memory import Decision, DecisionMemory, Fact, Scope, SourceStatus

    now = MON
    scope = Scope(domain="cti", max_tlp="CLEAR")
    case = "case"
    policy = "policy-r1"
    checks = {}
    source = "Memo: Approved through December."
    corrected = "Memo: Approval ended Tuesday."
    original = Fact(
        fact_id="coverage",
        revision_id="v1",
        domain="cti",
        source_id="policy",
        subject_type="asset",
        subject="mail",
        predicate="COVERED_BY",
        object_type="exception",
        object_value="review",
        valid_from=MON,
        valid_until=EXPIRY,
        reviewer="reviewer",
        tlp="CLEAR",
        quote_start=6,
        quote_end=len(source),
    )
    revision = original.model_copy(
        update={
            "revision_id": "v2",
            "prior_revision_id": "v1",
            "valid_until": TUE,
            "quote_end": len(corrected),
        }
    )
    decision = Decision(
        case_id=case,
        revision_id="d1",
        domain="cti",
        disposition="closed",
        rationale="Reviewed active exception.",
        analyst="reviewer",
        policy_revision=policy,
        decided_at=WED,
        evidence=("v1",),
        exception_revision_id="v1",
        tlp="CLEAR",
    )

    def open_store(tenant):
        return DecisionMemory(root / tenant, tenant_id=tenant, clock=lambda: now)

    def refresh(store, *, tlp="CLEAR", conflicting=False):
        store.reconcile(
            SourceStatus(
                source_id="policy",
                domain="cti",
                owner="owner",
                reconciled_at=now,
                refresh_seconds=3 * 86400,
                tlp=tlp,
                conflicting=conflicting,
            )
        )

    def precedents(store):
        return store.precedents(scope, policy_revision=policy)

    def trace(store, reader, known):
        edges = store.traverse(
            reader, subject_type="asset", subject="mail", valid_at=WED, known_at=known
        )
        return [(f["revision_id"], f["depth"]) for f in edges]

    primary = open_store("one")
    other = open_store("two")
    try:
        primary.record_fact(revision, source_text=corrected)
    except ValueError:
        checks["unknown_parent_rejected"] = True
    else:
        checks["unknown_parent_rejected"] = False

    now = MON + HOUR
    checks["concurrent_clock_tie"] = tied_updates(open_store, scope, original, source)
    primary.record_fact(original, source_text=source)
    other_text = "Memo: Other store only."
    other.record_fact(
        original.model_copy(update={"quote_end": len(other_text)}), source_text=other_text
    )
    clause = original.model_copy(
        update={
            "fact_id": "clause",
            "revision_id": "c1",
            "source_id": "rule",
            "subject_type": "exception",
            "subject": "review",
            "predicate": "DEFINED_IN",
            "object_type": "policy",
            "object_value": policy,
            "quote_end": len(other_text),
        }
    )
    other.record_fact(clause, source_text=other_text)
    (missing,) = primary.facts(scope, valid_at=MON, known_at=now)
    checks["missing_feed"] = missing["freshness"] == "missing" and missing["lag_seconds"] is None
    now = MON + 2 * HOUR
    refresh(primary)
    refresh(other)
    now = WED
    primary.record_decision(decision)
    other.record_decision(decision.model_copy(update={"rationale": "Distinct rationale."}))
    before_duplicate = primary.replay(case, scope, known_at=WED)
    foreign = other.replay(case, scope, known_at=WED)
    now = WED + HOUR
    primary.record_fact(original, source_text=source)
    primary.record_decision(decision)
    primary = open_store("one")
    prior = primary.replay(case, scope, known_at=WED)
    (pinned,) = prior["evidence"]
    checks["pinned_evidence"] = (
        pinned["revision_id"] == "v1"
        and pinned["quote"] == source[6:]
        and pinned["source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
        and prior["decision"]["rationale"] == decision.rationale
        and prior["decision"]["policy_revision"] == policy
        and not prior["needs_review"]
    )
    checks["duplicate_and_reopen"] = (
        datetime.fromisoformat(pinned["recorded_at"]) == MON + HOUR
        and prior == before_duplicate
        and len(precedents(primary)) == 1
    )
    checks["no_early_verdict"] = primary.replay(case, scope, known_at=WED - HOUR) is None
    checks["policy_scoped"] = primary.precedents(scope, policy_revision="other") == []
    excluded = Scope(domain="cti", max_tlp="RED", source_ids=frozenset({"rule"}))
    checks["source_allowlist"] = (
        primary.replay(case, excluded, known_at=WED) is None
        and primary.history(case, excluded, known_at=WED) == []
        and primary.precedents(excluded, policy_revision=policy) == []
        and primary.facts(excluded, valid_at=WED, known_at=WED) == []
    )
    checks["filtered_traversal"] = (
        trace(other, scope, WED) == [("v1", 1), ("c1", 2)]
        and trace(other, excluded, WED) == []
        and trace(primary, scope, WED) == [("v1", 1)]
    )
    checks["same_ids_isolated"] = (
        foreign["decision"]["rationale"] == "Distinct rationale."
        and [f["quote"] for f in foreign["evidence"]] == [other_text[6:]]
        and len(precedents(other)) == 1
        and "Distinct rationale." not in str(precedents(primary))
        and source[6:] not in str(precedents(other))
        and other_text[6:] not in str(prior)
    )
    now += HOUR
    review = decision.model_copy(
        update={"case_id": "review", "revision_id": "d2", "decided_at": now}
    )
    other.record_decision(review)
    now += HOUR
    other.record_decision(
        review.model_copy(
            update={
                "revision_id": "d3",
                "prior_revision_id": "d2",
                "decided_at": now,
                "disposition": "reopened",
                "reversed": True,
                "outcome": "Escalated.",
            }
        )
    )
    checks["reversal_preserves_history"] = (
        other.replay("review", scope, known_at=now - HOUR)["decision"]["revision_id"] == "d2"
        and other.replay("review", scope, known_at=now)["decision"]["outcome"] == "Escalated."
        and [d["revision_id"] for d in other.history("review", scope)] == ["d2", "d3"]
        and [r["decision"]["case_id"] for r in precedents(other)] == [case]
    )

    now = THU + 3 * HOUR
    stale = primary.replay(case, scope, known_at=now)
    (expired_feed,) = stale["evidence"]
    lag = {"fresh": pinned["lag_seconds"], "stale": expired_feed["lag_seconds"]}
    checks["stale_feed"] = (
        lag == {"fresh": 46 * 3600, "stale": 73 * 3600}
        and expired_feed["freshness"] == "stale"
        and stale["needs_review"]
        and not precedents(primary)
    )
    refresh(primary, conflicting=True)
    now += HOUR
    conflict = primary.replay(case, scope, known_at=now)
    checks["conflicting_feed"] = (
        conflict["needs_review"]
        and conflict["evidence"][0]["freshness"] == "conflicting"
        and not precedents(primary)
    )
    refresh(primary)
    now += HOUR
    checks["refresh_recovers"] = len(precedents(primary)) == 1
    now = FRI
    primary.record_fact(revision, source_text=corrected)
    now += HOUR
    after = primary.replay(case, scope, known_at=now)
    checks["corrected_history"] = (
        [f["revision_id"] for f in after["evidence"]] == ["v1"]
        and after["current_evidence"] == []
        and after["needs_review"]
        and "corrected" in after["reasons"]
        and trace(primary, scope, WED) == [("v1", 1)]
        and trace(primary, scope, FRI) == []
        and not precedents(primary)
    )
    now = SAT
    primary.record_fact(
        revision.model_copy(
            update={
                "revision_id": "v3",
                "prior_revision_id": "v2",
                "retracted": True,
            }
        ),
        source_text=corrected,
    )
    now += HOUR
    primary = open_store("one")
    matrix = grid(primary, scope)
    checks["exact_revision_grid"] = (
        matrix["exact"] == matrix["cutoffs"] and not matrix["future_revisions"]
    )
    unavailable = "zettelforge.vector_memory._compute_embedding"
    with patch(unavailable, side_effect=ConnectionError("offline")) as encoder:
        checks["offline_historical_replay"] = (
            primary.replay(case, scope, known_at=WED) == prior and not encoder.called
        )
    samples = []
    for _ in range(100):
        start = time.perf_counter()
        replayed = primary.replay(case, scope, known_at=WED)
        samples.append((time.perf_counter() - start) * 1000)
        if replayed != prior:
            raise RuntimeError("Historical replay changed during measurement")

    now = SUN
    refresh(primary, tlp="RED")
    now += HOUR
    checks["current_access_applies_to_history"] = (
        primary.replay(case, scope, known_at=WED) is None
        and primary.history(case, scope, known_at=WED) == []
        and primary.facts(scope, valid_at=WED, known_at=WED) == []
        and trace(primary, scope, WED) == []
        and primary.replay(case, Scope(domain="cti", max_tlp="RED"), known_at=WED) is not None
    )
    checks["tenant_independent_access"] = other.replay(case, scope, known_at=WED) == foreign
    now = EXPIRY
    refresh(other)
    now += HOUR
    checks["expired_exception"] = other.facts(
        scope, valid_at=now, known_at=now
    ) == [] and not precedents(other)
    return {
        "status": "measured",
        "checks": checks,
        "revision_grid": matrix,
        "simulated_lag_seconds": lag,
        "historical_replay": timing(samples),
    }


def identity(expected):
    import zettelforge

    root = Path(zettelforge.__file__).resolve().parents[2]
    if expected and zettelforge.__version__ != expected:
        raise ValueError("Unexpected imported product version")
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf8"))["project"][
        "version"
    ]
    if (
        version not in ("2.11.0", PREVIOUS, *SPEC007_CANDIDATES)
        or version != zettelforge.__version__
    ):
        raise ValueError("Expected a matching source checkout")
    digest = product_digest(root)
    verify_digest(version, digest)
    return {
        "product": version,
        "source_sha256": digest,
        "baseline": COMMITS["2.11.0" if version == "2.11.0" else PREVIOUS],
        "platform": platform.system(),
        "sqlite": sqlite3.sqlite_version,
        "python": platform.python_version(),
    }


def measure(root, expected=None):
    meta = identity(expected)
    counts = legacy(root / "legacy")
    replay = (
        replay_probe(root)
        if meta["product"] != "2.11.0"
        else {
            "status": "unsupported",
            "reason": "No independent knowledge-time or decision replay API.",
        }
    )
    failed = [name for name, passed in replay.get("checks", {}).items() if not passed]
    failed.extend(f"legacy_{k}" for k, values in counts.items() if values != [1, 0])
    return {
        "runtime": meta,
        "scope": "Synthetic Monday exception, Wednesday decision and Friday correction effective Tuesday. No analyst judgments. Timing covers warmed historical replay of one case. Source age uses a simulated clock.",
        "legacy_wednesday_counts_before_after_correction": counts,
        "decision_replay": replay,
        "failed_checks": failed,
        "production_qualified": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expect-version", choices=("2.11.0", PREVIOUS, *SPEC007_CANDIDATES))
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory(prefix="zf006-") as tmp,
        patch.dict(
            os.environ,
            AMEM_DATA_DIR=tmp,
            ZETTELFORGE_TELEMETRY_DIR=str(Path(tmp) / "telemetry"),
            ZETTELFORGE_EMBEDDING_PROVIDER="mock",
            ZETTELFORGE_LLM_PROVIDER="mock",
            ZETTELFORGE_ENRICHMENT_ENABLED="false",
        ),
    ):
        try:
            report = measure(Path(tmp), args.expect_version)
        finally:
            logging.shutdown()
    write_result(args.output, report)
    if report["failed_checks"]:
        raise SystemExit("Decision benchmark checks failed")


if __name__ == "__main__":
    main()
