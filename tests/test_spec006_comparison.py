# ruff: noqa: S101
"""Exercise the 2.11 to 2.12 compare path offline, including rehashed bad inputs."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

from benchmarks.qualification import common, compare, run

BASE = Path(__file__).resolve().parents[1] / "benchmarks" / "qualification" / "results-2.11"


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    # Model an unchanged workload using temporary synthetic receipts.
    monkeypatch.setattr(run, "product_version", lambda: "2.12.0")
    monkeypatch.setattr(run, "product_digest", lambda: common.SOURCE_DIGESTS["2.12.0"])
    for track in run.TRACKS:
        file = track + ".json"
        row = json.loads((BASE / file).read_bytes())
        if row.get("status", "measured") == "measured":
            meta = row.get("runtime", row.get("config"))
            meta.update(
                baseline=common.COMMITS["2.11.0"],
                product="2.12.0",
                source_sha256=common.SOURCE_DIGESTS["2.12.0"],
            )
            if "version" in row:
                row["version"] = "2.12.0"
        common.write_result(tmp_path / file, row)
    common.write_result(tmp_path / "inventory.json", run.inventory(tmp_path, run.TRACKS))
    return tmp_path


def test_adjacent_inventory_comparison(candidate):
    result = compare.compare(BASE, candidate)
    assert result["baseline"] == "2.11.0" and result["candidate"] == "2.12.0"
    assert result["baseline_commit"] == common.COMMITS["2.11.0"]
    assert result["baseline_source_sha256"] == common.SOURCE_DIGESTS["2.11.0"]
    assert result["unverified"] == ["pilot", "rationale"]
    assert not result["production_qualified"]
    deltas = result["candidate_minus_baseline"]
    assert set(deltas) == set(run.TRACKS) - {"pilot", "rationale"}
    assert deltas["trec"]["excerpt_experiment.metrics.ndcg10"] == 0
    assert deltas["eurepoc"]["counts.legacy_reopened_exact_cutoffs"] == 0
    assert deltas["cticonnect"]["counts.exact_quote_offsets"] == 0
    with pytest.raises(ValueError, match=r"2\.11\.0"):
        compare.compare(BASE.parent / "results", candidate)


@pytest.mark.parametrize(
    ("track", "path", "value", "message"),
    [
        ("guide", "runtime.source_sha256", "f" * 64, "source"),
        ("azerg", "version", "2.11.0", "release identity"),
        ("ccrb", "runtime.baseline", common.BASELINE, "release identity"),
        ("cyber", "runtime.rerank_threads", -1, "configuration"),
        ("cyber_repeat", "metrics.name.reranked.one.calls", 1, "sample"),
        ("trec", "excerpt_experiment.metrics.head", 3, "sample"),
        ("invariants", "matrix.recall.denied", 0, "sample"),
        ("invariants", "checks.history_includes_expired", False, "failed checks"),
    ],
)
def test_reject_mismatched_receipts(candidate, track, path, value, message):
    file = candidate / (track + ".json")
    row = json.loads(file.read_bytes())
    left, key = path.rsplit(".", 1) if "." in path else ("", path)
    (compare.field(row, left) if left else row)[key] = value
    common.write_result(file, row)
    index = candidate / "inventory.json"
    manifest = json.loads(index.read_bytes())
    manifest["results"][track]["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
    common.write_result(index, manifest)
    with pytest.raises(ValueError, match=message):
        compare.compare(BASE, candidate)


@pytest.mark.parametrize("archive", ["results", "results-2.11", "results-2.12/baseline"])
def test_runner_preserves_archives(monkeypatch, tmp_path, archive):
    output = BASE.parent / archive / "nested"
    monkeypatch.setattr(sys, "argv", ["run", "--data", str(tmp_path), "--output", str(output)])
    monkeypatch.setattr(run, "verify_checkout", lambda: pytest.fail("Archive guard bypassed"))
    with pytest.raises(SystemExit, match="2"):
        run.main()


def test_published_comparison_and_supplemental_probes():
    """Recompute the released comparison from aggregate files without network access."""
    published = BASE.parent / "results-2.12"
    paired = compare.compare(published / "baseline", published)
    assert paired == json.loads((published / "deltas.json").read_bytes())
    assert not paired["failed_checks"] and not paired["partial"]
    assert paired["unverified"] == ["pilot", "rationale"]
    assert paired["production_qualified"] is False
    for directory, version, digest in (
        (published / "baseline", "2.11", paired["baseline_source_sha256"]),
        (published, "2.12", paired["source_sha256"]),
    ):
        for probe in ("writes", "decisions"):
            result = json.loads((directory / f"{probe}-{version}.json").read_bytes())
            assert result["runtime"]["source_sha256"] == digest
            assert result["runtime"]["product"] == version + ".0"
            if probe == "decisions":
                assert result["failed_checks"] == []
                assert result["production_qualified"] is False
    replay = json.loads((published / "decisions-2.12.json").read_bytes())["decision_replay"]
    assert len(replay["checks"]) == 20 and all(replay["checks"].values())
    assert replay["revision_grid"] == {"cutoffs": 49, "exact": 49, "future_revisions": 0}
