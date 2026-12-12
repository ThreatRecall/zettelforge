# ruff: noqa: S101
"""Tests use only aggregate receipts and synthetic cases."""

import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from benchmarks.qualification import common, compare, rationale, run

BASE = Path(__file__).resolve().parents[1] / "benchmarks" / "qualification" / "results"


def test_baseline_receipts_and_denominators():
    index, measured = compare.load(BASE, "2.10.0")
    assert len(index["failed_checks"]) == 3
    assert set(measured) == compare.SAMPLES.keys() - {"rationale"}
    for name, row in measured.items():
        compare.comparable(name, row, row)
        assert dict(compare.metrics(name, row))
    altered = copy.deepcopy(measured["cyber"])
    altered["known_pairs"] -= 1
    with pytest.raises(ValueError, match="sample"):
        compare.comparable("cyber", measured["cyber"], altered)


def test_tamper_detection(tmp_path):
    shutil.copytree(BASE, tmp_path, dirs_exist_ok=True)
    with (tmp_path / "ccrb.json").open("ab") as handle:
        handle.write(b" ")
    with pytest.raises(ValueError, match="Checksum"):
        compare.load(tmp_path, "2.10.0")


@pytest.fixture
def inventories(tmp_path):
    return tuple(
        shutil.copytree(path, tmp_path / path.name) for path in (BASE, BASE.parent / "results-2.11")
    )


def replace_receipt(directory, track, row):
    """Build a new test inventory after replacing a single aggregate result."""
    path = directory / f"{track}.json"
    common.write_result(path, row)
    inventory = directory / "inventory.json"
    index = json.loads(inventory.read_bytes())
    index["results"][track] = {
        "status": row["status"],
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    index["unverified"].remove(track)
    if row["status"] == "partial":
        index.setdefault("partial", []).append(track)
    common.write_result(inventory, index)


def measured_rationale(directory, hits=5):
    return {
        "status": "measured",
        "config": json.loads((directory / "cticonnect.json").read_bytes())["config"],
        "source": rationale.DATASET,
        "git_blob_ids": dict(rationale.OBJECTS),
        "sha256": {key: hashlib.sha256(key.encode()).hexdigest() for key in rationale.OBJECTS},
        "counts": {
            "reports": 15,
            "test_chunks": 100,
            "technique_queries": 20,
            "mappings": 20,
            "span_present_in_original": 20,
        },
        "known_positive_recall": {
            "chunk_5": hits / 20,
            "chunk_10": (hits + 2) / 20,
            "quote_5": (hits - 1) / 20,
            "quote_10": hits / 20,
        },
    }


def test_measured_rationale_and_partial_pilot(inventories):
    baseline, candidate = inventories
    replace_receipt(baseline, "rationale", measured_rationale(baseline))
    replace_receipt(candidate, "rationale", measured_rationale(candidate, hits=7))
    replace_receipt(
        candidate,
        "pilot",
        {"status": "partial", "phases": {"pilot": {"questions": 1}}, "production_qualified": False},
    )
    result = compare.compare(baseline, candidate)
    assert result["partial"] == ["pilot"]
    assert not result["production_qualified"]
    assert result["unverified"] == []
    assert "unpaired" not in result
    assert result["candidate_minus_baseline"]["rationale"] == {
        f"known_positive_recall.{kind}_{k}": 0.1 for kind in ("chunk", "quote") for k in (5, 10)
    }


@pytest.mark.parametrize("side", [0, 1])
def test_one_sided_rationale_preserves_public_deltas(inventories, side):
    original = compare.compare(*inventories)
    directory = inventories[side]
    replace_receipt(directory, "rationale", measured_rationale(directory))
    result = compare.compare(*inventories)
    assert result["candidate_minus_baseline"] == original["candidate_minus_baseline"]
    assert result["unpaired"]["rationale"] == {
        "baseline": "measured" if side == 0 else "unverified",
        "candidate": "measured" if side == 1 else "unverified",
    }
    assert not result["production_qualified"]


@pytest.mark.parametrize(
    ("field", "key", "value"),
    [
        ("git_blob_ids", rationale.GOLD, "0" * 40),
        ("sha256", rationale.CHUNKS, "0" * 64),
        ("counts", "technique_queries", 19),
        ("counts", "mappings", 21),
    ],
)
def test_different_rationale_sample_is_rejected(inventories, field, key, value):
    baseline, candidate = inventories
    replace_receipt(baseline, "rationale", measured_rationale(baseline))
    row = measured_rationale(candidate)
    row[field][key] = value
    replace_receipt(candidate, "rationale", row)
    with pytest.raises(ValueError, match="sample"):
        compare.compare(*inventories)


def test_identity_and_missing_inputs(tmp_path):
    row = json.loads((BASE / "invariants.json").read_bytes())
    row["config"].update(
        product=common.CANDIDATE, baseline=common.PREVIOUS_COMMIT, source_sha256="wrong"
    )
    common.write_result(tmp_path / "invariants.json", row)
    with pytest.raises(ValueError, match="source"):
        run.inventory(tmp_path, ["invariants"])
    common.write_result(
        tmp_path / "pilot.json",
        {"status": "partial", "phases": {"pilot": {"questions": 1}}, "production_qualified": False},
    )
    index = run.inventory(tmp_path, ["pilot"])
    assert index["partial"] == ["pilot"]
    assert not index["production_qualified"]
    common.write_result(tmp_path / "guide.json", {"status": "unverified"})
    with pytest.raises(ValueError, match="Unexpected"):
        run.inventory(tmp_path, ["guide"])


@pytest.mark.parametrize(
    ("track", "row", "failure"),
    [
        (
            "azerg",
            {"metrics": {"explicit_negative_pairs": {"asserted": 1}}},
            "asserted_negative_pair",
        ),
        (
            "sql_probe",
            {
                "metrics": {
                    "attack": {
                        "identical_order_and_scores": 0,
                        "rank": {"calls": 1},
                        "released": {"calls": 1},
                    }
                }
            },
            "attack_rank_equivalence",
        ),
        (
            "cticonnect",
            {"counts": {"outside_set_sources": 0, "source_quotes": 2, "exact_quote_offsets": 1}},
            "source_intervals",
        ),
    ],
)
def test_candidate_gates(track, row, failure):
    assert list(run.candidate_failures(track, row)) == [failure]


def test_checked_in_public_comparison():
    candidate = BASE.parent / "results-2.11"
    result = compare.compare(BASE, candidate)
    assert result == json.loads((candidate / "deltas.json").read_bytes())
    assert result["unverified"] == ["pilot", "rationale"]
    assert not result["production_qualified"]
    _, after = compare.load(candidate, "2.11.0")
    failures = {
        failure for name, row in after.items() for failure in run.candidate_failures(name, row)
    }
    assert not failures
    assert result["failed_checks"] == []
    before = json.loads((BASE / "invariants.json").read_bytes())
    replay = json.loads((candidate / "control-2.10.json").read_bytes())
    for key in ("checks", "matrix", "failed_checks", "forced_collision"):
        assert replay[key] == before[key]
    for label, version in (("2.10", "2.10.0"), ("2.11", "2.11.0")):
        probe = json.loads((candidate / f"writes-{label}.json").read_bytes())
        assert probe["runtime"]["product"] == version
        assert probe["runtime"]["source_sha256"] == (
            replay["config"]["source_sha256"] if label == "2.10" else result["source_sha256"]
        )
