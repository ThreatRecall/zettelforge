# ruff: noqa: S101
"""Rebuild the Spec 007 comparison and check the linked supplemental measurements offline."""

import json
from pathlib import Path

from benchmarks.qualification import attack_relations, common, compare

ARCHIVE = Path(__file__).resolve().parents[1] / "benchmarks" / "qualification" / "results-2.13"
BASE = ARCHIVE / "baseline"


def read(path):
    return json.loads(path.read_bytes())


def pair(probe):
    rows = []
    for folder, version in ((BASE, "2.12"), (ARCHIVE, "2.13")):
        row = read(folder / f"{probe}-{version}.json")
        inventory = read(folder / "inventory.json")
        runtime = row["runtime"]
        assert runtime["product"] == inventory["release"] == version + ".0"
        assert runtime["source_sha256"] == inventory["source_sha256"]
        assert row["production_qualified"] is False
        assert runtime["baseline"] == common.COMMITS["2.12.0"]
        rows.append(row)
    return rows


def test_published_spec007_comparison():
    paired = compare.compare(BASE, ARCHIVE)
    assert paired == read(ARCHIVE / "deltas.json")
    assert paired["baseline"] == "2.12.0" and paired["candidate"] == "2.13.0"
    assert paired["production_qualified"] is False
    assert paired["unverified"] == ["pilot", "rationale"] and not paired["partial"]
    assert len(paired["candidate_minus_baseline"]) == 14
    metrics = read(ARCHIVE / "azerg.json")["metrics"]
    candidates = metrics["candidate_evidence"]
    assert candidates["invalid"] == metrics["explicit_negative_pairs"]["asserted"] == 0
    # Auxiliary transfer measurements must never erase a failed AZERG gate.
    expected = [] if candidates["matched"] else ["no_directed_candidate_matches"]
    assert paired["failed_checks"] == expected
    assert paired["azerg_judged_precision"]["baseline"] is None
    assert paired["candidate_minus_baseline"]["azerg"]["precision"] is None
    for folder, version in ((BASE, "2.12"), (ARCHIVE, "2.13")):
        writes = read(folder / f"writes-{version}.json")
        assert (
            writes["runtime"]["source_sha256"] == read(folder / "inventory.json")["source_sha256"]
        )
        assert writes["runtime"]["product"] == version + ".0"
        assert writes["verified_rows_per_trial"] == 64
    for report in pair("decisions"):
        assert not report["failed_checks"]
        replay = report["decision_replay"]
        assert len(replay["checks"]) == 20 and all(replay["checks"].values())
        assert replay["revision_grid"] == {"cutoffs": 49, "exact": 49, "future_revisions": 0}


def test_published_mcp_distinguishes_unsupported_from_measured():
    before, after = pair("decision-mcp")
    assert before["failed_checks"] == after["failed_checks"] == []
    assert before["decision_mcp"] == {
        "status": "unsupported",
        "checks": {"default_inventory": True, "no_decision_tools_when_configured": True},
    }
    measured = after["decision_mcp"]
    assert measured["status"] == "measured"
    assert len(measured["checks"]) == 19 and all(measured["checks"].values())
    assert (
        measured["checks"]["source_denied"] and measured["checks"]["revocation_applies_in_session"]
    )
    assert measured["checks"]["stable_historical_replay"]
    timing = measured["historical_replay"]
    assert timing["calls"] == 100 and 0 <= timing["p50_ms"] <= timing["p95_ms"]


def test_published_attack_transfer_recall_and_coverage():
    before, after = pair("attack-relations")
    assert (
        before["counts"]
        == after["counts"]
        == {
            "active_uses": 1166,
            "citation_only": 1003,
            "missing": 5,
            "non_english": 0,
            "descriptions": 158,
            "gold": 158,
        }
    )
    assert before["scoring"] == after["scoring"]
    for report, matches in ((before, 2), (after, 84)):
        assert report["sha256"] == attack_relations.SHA256
        assert report["source"] == attack_relations.SOURCE
        assert report["dataset_version"] == "20.1"
        scores = report["metrics"]
        assert scores["matched"] == sum(scores["matched_by_origin"].values()) == matches
        assert scores["recall"] == round(matches / report["counts"]["gold"], 6)
        assert scores["uses_predictions"] == matches + scores["other_or_unjudged_uses"]
        assert "precision" not in scores
    assert after["metrics"]["matched_by_origin"] == {"asserted": 2, "candidate": 82}
    assert after["metrics"]["matched_without_alias_expansion"] == 83
    assert after["metrics"]["other_or_unjudged_uses"] == 2
