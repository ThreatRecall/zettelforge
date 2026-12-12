# ruff: noqa: S101
"""Regression tests for the synthetic two-clock probe and its compatibility comparison."""

import json

import pytest

from benchmarks.qualification import common, decisions


def test_legacy_comparison_keeps_unsupported_metrics_separate(tmp_path, monkeypatch):
    monkeypatch.setattr(decisions, "identity", lambda _: {"product": "2.11.0"})
    report = decisions.measure(tmp_path)
    assert report["legacy_wednesday_counts_before_after_correction"] == {
        "sqlite": [1, 0],
        "jsonl": [1, 0],
    }
    assert not report["failed_checks"]
    assert report["decision_replay"]["status"] == "unsupported"
    assert "historical_replay" not in report["decision_replay"]


def test_expected_version_rejects_wrong_import():
    with pytest.raises(ValueError, match="Unexpected imported product version"):
        decisions.identity("2.11.0")


def test_baseline_digest_verified_from_imported_tree(tmp_path, monkeypatch):
    import zettelforge

    init = tmp_path / "src" / "zettelforge" / "__init__.py"
    init.parent.mkdir(parents=True)
    init.write_text("", encoding="utf8")
    (tmp_path / "config.default.yaml").write_text("", encoding="utf8")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "2.11.0"', encoding="utf8")
    monkeypatch.setattr(zettelforge, "__file__", str(init))
    monkeypatch.setattr(zettelforge, "__version__", "2.11.0")
    with pytest.raises(ValueError, match="Unpinned"):
        decisions.identity("2.11.0")


def test_grid_detects_duplicate_and_future_revisions():
    class Broken:
        def facts(self, scope, *, valid_at, known_at):
            return [{"revision_id": "v2"}] * 2

    result = decisions.grid(Broken(), None)
    assert result == {"cutoffs": 49, "exact": 0, "future_revisions": 56}


def test_candidate_replay_probe_is_aggregate_only(tmp_path):
    report = decisions.measure(tmp_path, common.CANDIDATE)
    assert report["failed_checks"] == []
    assert report["production_qualified"] is False
    replay = report["decision_replay"]
    assert replay["status"] == "measured"
    assert replay["revision_grid"] == {"cutoffs": 49, "exact": 49, "future_revisions": 0}
    assert replay["historical_replay"]["calls"] == 100
    assert replay["historical_replay"]["p95_ms"] >= 0
    assert replay["simulated_lag_seconds"] == {"fresh": 165600, "stale": 262800}
    assert replay["checks"]["corrected_history"]
    assert replay["checks"]["current_access_applies_to_history"]
    assert replay["checks"]["same_ids_isolated"]
    serialized = json.dumps(report)
    assert "Reviewed active exception." not in serialized
    assert "Approved through December." not in serialized
    assert "Distinct rationale." not in serialized
    assert str(tmp_path) not in serialized
