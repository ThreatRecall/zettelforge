# ruff: noqa: S101
"""Offline checks for external graph benchmark scoring. No CTI text required."""

import json
from types import SimpleNamespace

import pytest

from benchmarks.qualification import _graph, annoctr, azerg, smah


def test_changed_input_is_rejected(tmp_path):
    (tmp_path / "test.json").write_bytes(b"wrong")
    with pytest.raises(ValueError, match="Hash mismatch"):
        _graph.get_data(tmp_path, "https://example.org/test.json", "0" * 64)


def test_azerg_direction_deduplication_and_abstentions():
    relation = {"source_ref": "A", "target_ref": "B", "relationship_type": "use"}
    rows = [
        {
            "paragraph": "Sample",
            "relations": [relation, relation, {**relation, "relationship_type": "other"}],
        }
    ]
    queries = [
        {
            "input": f"### Source Entity: {a} ### Target Entity: {b} ### Text Passage: Sample",
            "output": f"<related>{label}</related>",
        }
        for a, b, label in (("A", "B", "YES"), ("B", "A", "NO"))
    ]
    gold, positives, negatives, counts = azerg.labels(rows, queries)
    assert sum(counts.values()) == 3
    assert gold == {(0, "a", "b", "uses")}
    empty = azerg.score(gold, positives, negatives, set(), set())["mapped_directed_triples"]
    assert empty["precision"] is None and empty["recall"] == 0 and empty["f1"] == 0
    scored = azerg.score(
        gold,
        positives,
        negatives,
        gold | {(0, "b", "a", "uses"), (0, "b", "a", "targets"), (1, "a", "b", "uses")},
        {(0, "a"), (0, "b")},
    )
    assert scored["explicit_negative_pairs"]["asserted"] == 1
    assert scored["mapped_directed_triples"]["matched"] == 1
    assert scored["mapped_directed_triples"]["precision"] == 0.333333
    assert scored["other_or_unjudged_assertions"] == 1
    with pytest.raises(ValueError, match="disagree"):
        azerg.labels(rows, queries[1:])


def test_smah_ordered_occurrences_and_boundaries():
    rows = [{"sentence_text": s} for s in ["Example", "Example", "Two  chunks.", "Absent"]]
    assert list(smah.retention(rows, ["Example Two", "chunks."])) == [
        (True, True),
        (False, False),
        (True, False),
        (False, False),
    ]


def test_smah_retains_all_denominators_and_hides_annotations(monkeypatch):
    def save(manager, reports):
        assert reports == {"test": "A A\nB"}
        return {}, {}

    monkeypatch.setattr(smah, "store_reports", save)
    row = {
        "doc_id": "test",
        "sentence_text": "A A",
        "sentence_id": 1,
        "relevant": "yes",
        "entities": [
            {"text": "A", "label": "ThreatActor", "start": i, "end": i + 1} for i in (0, 2)
        ],
        "techniques": [],
    }
    data = [
        {**row, "doc_id": "train"},
        {**row, "sentence_text": "B", "sentence_id": 2, "entities": None, "relevant": "no"},
        row,
    ]
    extractor = SimpleNamespace(extract_all=lambda text, use_llm: {"actor": ["a"]})
    result = smah.evaluate(
        {"split": '["test"]', "data": json.dumps(data)},
        SimpleNamespace(indexer=SimpleNamespace(extractor=extractor)),
    )
    assert result["annotated_spans"]["ThreatActor"] == 2
    assert result["metrics"]["standalone_sentence_extraction"]["ThreatActor"] == {
        "gold": 1,
        "matched": 1,
        "recall": 1,
    }
    assert result["metrics"]["retention_by_relevance"]["yes"]["retention"] == 0
    with pytest.raises(ValueError, match="duplicate"):
        smah.test_reports([row, row], ["test"])


def test_annoctr_resolution_and_source_lookup_are_distinct():
    extractor = SimpleNamespace(extract_all=lambda text, use_llm: {"actor": [text]})
    manager = SimpleNamespace(
        indexer=SimpleNamespace(extractor=extractor),
        resolver=SimpleNamespace(resolve_for_index=lambda kind, text: "alternate"),
        recall_actor=lambda title, k: [
            SimpleNamespace(content=SimpleNamespace(source_ref="report_1#c1"))
        ],
        recall_tool=lambda title, k: [],
    )
    rows = [
        {"entity_type": "GROUP", "document": "first", "mention": "A", "label_title": "Alpha"}
    ] * 2
    metrics = annoctr.aliases(rows, manager, ["first", "second"], 10)["GROUP"]
    assert metrics["report_lookup"]["gold_title_document_pairs"] == 1
    assert metrics["report_lookup"]["recall"] == 0
    aliases = metrics["isolated_mentions"]["different_surface"]
    assert aliases["exact_title"] == 0 and aliases["resolver_equivalent"] == 2


def test_annoctr_counts_orphan_date_tag_explicitly():
    rows = [
        {"id": "doc__s0001", "tokens": ["in", "May"], "te_tags": ["O", "I-DATE"], "text": "in May"}
    ]
    result = annoctr.dates(rows, lambda text, use_llm: {"temporal": ["May"]})
    assert result["orphan_inside_tags_as_starts"] == 1
    assert result["gold_date_spans"] == 1 and result["matched"] == 1
    assert annoctr.documents(rows) == {"doc": "in May"}
