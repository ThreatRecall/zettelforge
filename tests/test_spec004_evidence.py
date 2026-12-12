"""Offline contract tests. Synthetic fixtures never contribute benchmark scores."""
# ruff: noqa: S101

import pytest

from benchmarks.qualification import cticonnect, eurepoc, rationale


def test_questions_are_scoped_to_supplied_sources():
    reports = [{"id": i, "preprocessed": str(i)} for i in (1, 2, 3)]
    questions = [
        {"question": "same", "answer": "hidden", "source": {"blog_ids": ["BLOG-1", key]}}
        for key in ("BLOG-2", "BLOG-3")
    ]
    corpus, groups = cticonnect.collect(reports, {"csc": questions})
    assert corpus == {"1": "1", "2": "2", "3": "3"}
    assert groups == {("1", "2"): [("csc", "same")], ("1", "3"): [("csc", "same")]}
    assert cticonnect.retention(("1", "2"), [{"source_ref": i} for i in "113"]) == (0.5, 1)
    with pytest.raises(ValueError, match="Missing CTIConnect report"):
        cticonnect.collect(reports[:2], {"csc": questions})


def test_day_only_claims_and_competing_sources():
    row = {
        "incident_id": "1",
        "attribution_id": "2",
        "attribution_day": "1",
        "attribution_month": "3",
        "attribution_year": "2024",
        "initiator_name": "A",
        "attributing_actor": "B",
        "attributing_company": "",
        "attributing_country": "C",
    }
    groups, counts = eurepoc.claims(
        [
            row,
            row,
            {**row, "attributing_actor": "D"},
            {**row, "attribution_day": "2", "initiator_name": "E"},
            {**row, "attribution_day": ""},
            {**row, "attributing_actor": "Not available"},
            {**row, "initiator_name": "Unknown"},
        ]
    )
    assert counts["unique_claims"] == 3
    assert counts["repeated_projections"] == 1
    assert counts["excluded_missing_or_invalid_day"] == 1
    assert counts["excluded_unnamed_claimant"] == 1
    assert counts["excluded_unnamed_initiator"] == 1
    daily = list(eurepoc.cutoffs(next(iter(groups.values()))))
    assert daily[0] == ("2024-02-29T00:00:00Z", set())
    assert [len(x) for _, x in daily] == [0, 2, 3]


def test_rationale_needs_verbatim_evidence_in_correct_quote():
    splits = [{"report_id": rid, "split": rid} for rid in ("train", "test")]
    chunks = [
        {"report_id": "test", "chunk_id": "a", "chunk_text": "body evidence"},
        {"report_id": "test", "chunk_id": "b", "chunk_text": "unjudged"},
        {"report_id": "train", "chunk_id": "a", "chunk_text": "unused"},
    ]
    gold = [
        {
            "report_id": "test",
            "chunk_id": "a",
            "technique_id": "t",
            "technique_name": "name",
            "rationale": "hidden",
            "evidence_span": "evidence",
        }
    ]
    inputs, queries, labels = rationale.prepare(splits, chunks, gold)
    assert inputs == {"test": {"a": "body evidence", "b": "unjudged"}}
    assert queries == {"test": {"t": "name"}}
    sources = [{"source_ref": "a", "quote": "body"}, {"source_ref": "b", "quote": "evidence"}]
    counts = rationale.score(sources, labels["test", "t"], inputs["test"])
    assert counts["chunk_hits_5"] == 1
    assert counts["quote_hits_10"] == 0
    sources[0]["quote"] = "body evidence"
    assert rationale.score(sources, labels["test", "t"], inputs["test"])["quote_hits_5"] == 1
    with pytest.raises(ValueError, match="Invalid report partition"):
        rationale.prepare([*splits, splits[0]], chunks, gold)


def test_absent_data_is_unverified_and_wrong_revision_fails(tmp_path):
    result = rationale.run(tmp_path)
    assert result["status"] == "unverified"
    assert "known_positive_recall" not in result
    (tmp_path / rationale.SPLIT).write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="Unexpected CTI-Rationale revision"):
        rationale.run(tmp_path)
