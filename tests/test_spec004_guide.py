"""Offline contract tests for the GUIDE incident outcome experiment."""
# ruff: noqa: S101

from dataclasses import replace
from datetime import timedelta

import pytest

from benchmarks.qualification import guide


def example(**fields):
    row = {
        "OrgId": "tenant",
        "IncidentId": "case",
        "IncidentGrade": "TruePositive",
        "first_seen": "2024-01-01 00:00:00+00:00",
        "last_seen": "2024-01-01 01:00:00+00:00",
        "top_category": "Discovery",
        "top_detector": "4",
        "top_alert_title": "8",
        "mitre_techniques": "T1087.001,T1087.001,T1018",
    }
    return guide.parse({**row, **fields})


def test_projection_drops_outcome_identifiers_and_downstream_signals():
    original = example()
    assert original.text == "Discovery detector4 title8 T1018 T1087.001"
    assert (
        example(
            OrgId="other",
            IncidentId="unrelated",
            IncidentGrade="FalsePositive",
            ActionGrouped="downstream action",
            SuspicionLevel="high",
        ).text
        == original.text
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"IncidentGrade": "unrecognized"},
        {"IncidentId": ""},
        {"OrgId": ""},
        {"last_seen": "2023-12-31 00:00:00+00:00"},
        {"first_seen": "2024-01-01 00:00:00"},
    ],
)
def test_invalid_incident_fails_closed(fields):
    with pytest.raises(ValueError):
        example(**fields)


def test_split_excludes_repeated_text_and_overlapping_times_within_each_org():
    first = example()
    second = replace(first, text="second", incident="2", end=first.end + timedelta(hours=1))
    simultaneous = replace(
        first, text="simultaneous", incident="3", start=second.end, end=second.end
    )
    later = replace(
        first,
        text="later",
        incident="4",
        start=second.end + timedelta(hours=1),
        end=second.end + timedelta(hours=2),
    )
    repeated = replace(later, text=first.text, incident="0")
    cases = [later, simultaneous, second, repeated, first]
    cases += [replace(c, org="alternate") for c in cases]
    cases.append(replace(first, org="insufficient"))
    groups = list(guide.split(cases, history=2, holdout=1))
    assert len(groups) == 2
    for train, test in groups:
        assert len({case.org for case in train + test}) == 1
        assert [case.text for case in train] == [
            "Discovery detector4 title8 T1018 T1087.001",
            "second",
        ]
        assert [case.text for case in test] == ["later"]


def test_duplicate_incident_is_rejected():
    with pytest.raises(ValueError, match="Repeated incident"):
        list(guide.split([example(), example()]))


def test_classifier_adds_neighbor_votes_to_category_counts_and_history_prior():
    alert = example()
    benign = replace(alert, grade="BenignPositive")
    train = [benign, replace(benign, category="other"), alert]
    assert guide.predict(train, alert.category, []) == benign.grade
    assert guide.predict(train, alert.category, [alert]) == alert.grade


def test_macro_f1_and_true_positive_recall_include_all_three_grades():
    b, f, t = guide.GRADES
    result = guide.metrics([(b, b), (f, f), (t, t), (t, b)])
    assert result["macro_f1"] == pytest.approx((2 / 3 + 1 + 2 / 3) / 3)
    assert result["tp_recall"] == 0.5
    assert guide.metrics([(b, b)])["tp_recall"] is None


def test_paired_deltas_use_same_org_and_case_for_both_arms():
    b, f, t = guide.GRADES
    result = guide.paired_summary([[(b, b, b), (f, f, f), (t, b, t)]])
    assert result["prediction_changes"] == result["corrected"] == 1
    assert result["new_errors"] == 0
    assert result["delta_macro_f1"] == pytest.approx(4 / 9)
    assert result["paired_organization_bootstrap_95pct_delta_macro_f1"] == pytest.approx(
        [4 / 9] * 2
    )


def test_frozen_csv_mismatch_stops_before_product_initialization(tmp_path):
    (tmp_path / guide.FILENAME).write_text("corrupted", encoding="utf-8")
    with pytest.raises(ValueError):
        guide.fetch(tmp_path, guide.FILENAME, guide.URL, guide.DIGEST)
