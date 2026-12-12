"""Oracle tests for controlled Spec 004 cases."""
# ruff: noqa: S101

import pytest

from benchmarks.qualification.invariants import MARKINGS, failures, matrix


def test_access_oracle_requires_positive_controls_and_counts_denials():
    ids = list("abcde")
    readings = {level: ids[: i + 1] for i, level in enumerate(MARKINGS)}
    correct = matrix(ids, readings)
    assert correct == {"allowed": 15, "denied": 10, "misses": 0, "disclosures": 0, "unexpected": 0}
    assert failures({"recall": correct}, {"other": True}) == []
    readings["CLEAR"] = ["e", "unknown"]
    failed = matrix(ids, readings)
    assert failed["disclosures"] == failed["misses"] == failed["unexpected"] == 1
    assert failures({"recall": failed}, {"other": False}) == ["other", "recall"]
    empty = matrix(ids, dict.fromkeys(MARKINGS, ()))
    assert empty["misses"] == 15
    assert empty["disclosures"] == 0


def test_incomplete_grid_rejected():
    with pytest.raises(ValueError, match="Incomplete"):
        matrix(list("abcde"), {})
    with pytest.raises(ValueError, match="Incomplete"):
        matrix(list("abccd"), dict.fromkeys(MARKINGS, ()))
