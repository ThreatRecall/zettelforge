# ruff: noqa: S101
"""Independent evidence checks against archived public aggregates and a synthetic journal."""

import json
from contextlib import nullcontext
from pathlib import Path

import pytest

from benchmarks.qualification import common, compare, decision_mcp, run, write_probe

BASE = Path(__file__).resolve().parents[1] / "benchmarks" / "qualification" / "results-2.12"


@pytest.fixture
def candidate(tmp_path):
    # Synthetic outcomes exercise comparison logic without rerunning the public workloads.
    digest = common.product_digest()
    for track in run.TRACKS:
        file = track + ".json"
        row = json.loads((BASE / file).read_bytes())
        if row.get("status", "measured") == "measured":
            meta = row.get("runtime", row.get("config"))
            meta.update(
                baseline=common.PREVIOUS_COMMIT, product=common.CANDIDATE, source_sha256=digest
            )
            if "version" in row:
                row["version"] = common.CANDIDATE
        if track == "azerg":
            row["assertions"] = 5
            metrics = row["metrics"]
            metrics["other_or_unjudged_assertions"] = 2
            metrics["candidate_evidence"] = {
                "total": 5,
                "invalid": 0,
                "judged": 3,
                "matched": 2,
                "unjudged": 2,
            }
            triples = metrics["mapped_directed_triples"]
            triples.update(
                matched=2,
                judged_predictions=3,
                precision=round(2 / 3, 6),
                recall=round(2 / 243, 6),
                f1=round(4 / 246, 6),
            )
            triples["by_relation"]["uses"]["matched"] = 2
        common.write_result(tmp_path / file, row)
    common.write_result(tmp_path / "inventory.json", run.inventory(tmp_path, run.TRACKS))
    return tmp_path


def test_judged_precision_excludes_unjudged_predictions_and_preserves_null(candidate):
    result = compare.compare(BASE, candidate)
    assert result["baseline"] == "2.12.0" and result["candidate"] == "2.13.1"
    assert result["baseline_commit"] == common.PREVIOUS_COMMIT
    assert result["baseline_source_sha256"] == common.PREVIOUS_SHA256
    assert result["unverified"] == ["pilot", "rationale"] and not result["failed_checks"]
    assert not result["production_qualified"]
    assert result["azerg_judged_precision"] == {"baseline": None, "candidate": 0.666667}
    azerg = result["candidate_minus_baseline"]["azerg"]
    assert azerg["precision"] is None
    assert azerg["recall"] == round(2 / 243, 6)
    assert azerg["uses.matched"] == azerg["directed_matches"] == 2
    assert azerg["assertions"] == 5 and azerg["judged_predictions"] == 3
    assert azerg["other_or_unjudged_assertions"] == 2


@pytest.mark.parametrize(
    ("key", "value", "failure"),
    [
        ("matched", 0, "no_directed_candidate_matches"),
        ("matched", 3, "inconsistent_candidate_counts"),
        ("judged", -1, "missing_candidate_evidence"),
        ("total", 4, "inconsistent_candidate_counts"),
        ("invalid", 1, "invalid_candidate_evidence"),
    ],
)
def test_evidence_gates_only_apply_to_candidate(candidate, key, value, failure):
    receipt = json.loads((candidate / "azerg.json").read_bytes())
    receipt["metrics"]["candidate_evidence"][key] = value
    for version in common.SPEC007_CANDIDATES:
        assert list(run.failures(version, "azerg", receipt)) == [failure]
    assert list(run.failures("2.12.0", "azerg", receipt)) == []


def test_relation_receipts_reject_false_precision_and_missing_provenance(candidate):
    receipt = json.loads((candidate / "azerg.json").read_bytes())
    del receipt["metrics"]["candidate_evidence"]
    assert list(run.failures(common.CANDIDATE, "azerg", receipt)) == ["missing_candidate_evidence"]
    receipt["metrics"]["mapped_directed_triples"]["precision"] = 1.0
    common.write_result(candidate / "azerg.json", receipt)
    common.write_result(candidate / "inventory.json", run.inventory(candidate, run.TRACKS))
    with pytest.raises(ValueError, match="AZERG"):
        compare.compare(BASE, candidate)


def test_ingestion_and_negative_controls(candidate):
    receipt = json.loads((candidate / "azerg.json").read_bytes())
    receipt["ingestion"]["stored_notes"] -= 1
    receipt["metrics"]["explicit_negative_pairs"]["asserted"] = 1
    assert set(run.failures(common.CANDIDATE, "azerg", receipt)) == {
        "asserted_negative_pair",
        "azerg_readback",
    }


def test_probe_refuses_wrong_source_before_writing(monkeypatch):
    monkeypatch.setattr(
        write_probe, "runtime", lambda: nullcontext((None, {"product": common.PREVIOUS}))
    )
    with pytest.raises(ValueError, match="Unexpected imported product"):
        write_probe.measure(common.CANDIDATE)


def test_baseline_pinned_and_all_outputs_protected():
    with pytest.raises(ValueError, match="Unpinned"):
        common.verify_digest("2.12.0", "a" * 64)
    for name in ("results", "results-2.11", "results-2.12", "results-2.13/baseline"):
        with pytest.raises(ValueError, match="archived"):
            common.write_result(BASE.parent / name / "blocked-probe.json", {})


def test_live_stdio_replay_is_aggregate_only(tmp_path, monkeypatch):
    # An operator's existing environment must never select the benchmark's journal.
    monkeypatch.setenv("ZETTELFORGE_MCP_DECISION_UNKNOWN", "invalid")
    report = decision_mcp.measure(tmp_path, common.CANDIDATE)
    assert not report["failed_checks"] and not report["production_qualified"]
    result = report["decision_mcp"]
    assert result["status"] == "measured" and result["historical_replay"]["calls"] == 100
    assert result["historical_replay"]["p95_ms"] >= 0
    for name in (
        "tenant_mismatch",
        "source_denied",
        "tlp_denied",
        "domain_denied",
        "stable_historical_replay",
        "correction",
        "revocation_applies_in_session",
    ):
        assert result["checks"][name]
    serialized = json.dumps(report)
    assert "hidden-canary" not in serialized and "Approval for open" not in serialized
    assert str(tmp_path) not in serialized
