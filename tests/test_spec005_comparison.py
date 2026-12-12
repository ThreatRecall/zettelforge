# ruff: noqa: S101
"""Tests use only aggregate receipts and synthetic cases."""

import copy
import json
import shutil
from pathlib import Path

import pytest

from benchmarks.qualification import common, compare, run

BASE = Path(__file__).resolve().parents[1] / "benchmarks" / "qualification" / "results"


def test_baseline_receipts_and_denominators():
    index, measured = compare.load(BASE, "2.10.0")
    assert len(index["failed_checks"]) == 3
    assert set(measured) == set(compare.SAMPLES)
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


def test_identity_and_missing_inputs(tmp_path):
    row = json.loads((BASE / "invariants.json").read_bytes())
    row["config"].update(product=common.CANDIDATE, source_sha256="wrong")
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
    _, after = compare.load(candidate, common.CANDIDATE)
    failures = {
        failure for name, row in after.items() for failure in run.candidate_failures(name, row)
    }
    assert not failures
    assert result["failed_checks"] == []
    before = json.loads((BASE / "invariants.json").read_bytes())
    replay = json.loads((candidate / "control-2.10.json").read_bytes())
    for key in ("checks", "matrix", "failed_checks", "forced_collision"):
        assert replay[key] == before[key]
    for label, version in (("2.10", "2.10.0"), ("2.11", common.CANDIDATE)):
        probe = json.loads((candidate / f"writes-{label}.json").read_bytes())
        assert probe["runtime"]["product"] == version
        assert probe["runtime"]["source_sha256"] == (
            replay["config"]["source_sha256"] if label == "2.10" else result["source_sha256"]
        )
