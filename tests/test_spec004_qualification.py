# ruff: noqa: S101
"""Offline metric checks, synthetic pooled reviews and provenance guards."""

import json
import math
from types import SimpleNamespace

import pytest

from benchmarks.qualification import common, cyber, pilot, run, sql_probe, trec


def test_deduplicated_source_and_cutoffs():
    rows = [
        {"content": " source ", "ttps": ["T0001 - Name", "T0001 - Name"]},
        {"content": "source", "ttps": ["T0001 - Name"]},
    ]
    bodies, names, gold = cyber.prepare(rows)
    assert len(bodies) == 1 and names == {"T0001": "Name"} and set(bodies) == gold["T0001"]
    rows[-1]["ttps"] = []
    with pytest.raises(ValueError, match="Conflicting"):
        cyber.prepare(rows)
    ids = ["miss", "miss", "one", "a", "b", "c", "two", "d", "e", "f", "g", "three"]
    assert common.ranking(ids, {"one", "two", "three"}) == {
        "hit1": 0,
        "hit10": 1,
        "mrr10": 0.5,
        "recall5": 1 / 3,
        "recall10": 2 / 3,
    }
    with pytest.raises(ValueError):
        common.ranking(ids, set())


def test_gain_conventions_and_pairing():
    grades = {"a": 1, "b": 3}
    discount = 1 / math.log2(3)
    assert common.ndcg10(["a", "x"], grades) == pytest.approx(1 / (3 + discount))
    assert common.ndcg10(["a", "x"], grades, exponential=True) == pytest.approx(1 / (7 + discount))
    assert common.ndcg10(["b", "b", "a"], grades) == 1
    assert common.timing(list(range(1, 21))) == {"p50_ms": 10.5, "p95_ms": 19, "calls": 20}
    assert common.compare([{"x": 1}, {"x": 0}], [{"x": 0}, {"x": 2}], "x") == {
        "improved": 1,
        "worse": 1,
        "tied": 0,
        "delta": 0.5,
    }
    with pytest.raises(ValueError):
        common.compare([{"x": 1}], [], "x")


def test_rerank_only_changes_the_head():
    class Scorer:
        def rerank(self, query, docs):
            assert query == "q"
            assert docs == ["fi", "se"]
            return [0, 1]

    assert trec.rerank(Scorer(), "q", {"a": "first", "b": "second", "c": "third"}, 2, 2) == [
        "b",
        "a",
        "c",
    ]


def review():
    return {
        "phase": "pilot",
        "id": "q",
        "campaign": "c",
        "investigation": "i",
        "snapshot": "sealed",
        "authorized": True,
        "blinded": True,
        "as_of": "2025-01-02T00:00:00Z",
        "ceiling": "GREEN",
        "answerable": True,
        "analyst_sources": ["a"],
        "reviews": {
            "a": {
                "available_at": "2024-01-01T00:00:00Z",
                "tlp": "CLEAR",
                "eligible": True,
                "votes": {"r1": 2, "r2": 3},
                "resolved": 3,
                "adjudicator": "r3",
            }
        },
        "runs": {
            "baseline": {"top": [], "abstain": True, "claims": [], "ms": 20},
            "candidate": {
                "top": ["a"],
                "abstain": False,
                "ms": 25,
                "claims": [{"citations": ["a"], "supported": True}],
            },
        },
    }


def test_pilot_no_qualification_and_paired_bootstrap():
    assert pilot.evaluate([])["status"] == "unverified"
    second = dict(review(), id="q2", investigation="i2")
    result = pilot.evaluate([review(), second])
    assert not result["production_qualified"]
    row = result["phases"]["pilot"]
    assert row["review_agreement"] == 0
    assert row["candidate"]["supported_fraction"] == 1
    assert row["paired"]["known_recall10"] == {"delta": 1, "investigations": 2, "ci95": [1, 1]}
    assert row["baseline"]["ndcg10"] == 0
    assert row["candidate"]["ndcg10"] == 1
    assert row["candidate"]["correct_abstention"] is None


def test_empty_pool_is_an_abstention_case():
    row = review()
    row.update(answerable=False, analyst_sources=[], reviews={})
    row["runs"]["candidate"] = row["runs"]["baseline"]
    result = pilot.evaluate([row])["phases"]["pilot"]
    assert result["judged"] == 0 and result["review_agreement"] is None
    assert result["paired"]["ndcg10"] is None
    assert result["baseline"]["correct_abstention"] == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("tlp", "RED"),
        ("tlp", "unknown"),
        ("eligible", False),
        ("available_at", "2025-01-03T00:00:00Z"),
        ("available_at", "2025-01-01"),
        ("adjudicator", "r2"),
        ("votes", {"r1": 3}),
        ("votes", {"r1": 3, "r2": 4}),
    ],
)
def test_pilot_rejects_invalid_review(field, value):
    row = review()
    row["reviews"]["a"][field] = value
    with pytest.raises(ValueError):
        pilot.evaluate([row])


def test_missing_adjudication_incomplete_pool_and_invalid_citations():
    row = review()
    del row["reviews"]["a"]["resolved"]
    with pytest.raises(ValueError, match="disagreement"):
        pilot.evaluate([row])
    row = review()
    row["analyst_sources"].append("other")
    with pytest.raises(ValueError, match="pool"):
        pilot.evaluate([row])
    row = review()
    row["runs"]["candidate"]["claims"][0]["citations"] = ["other"]
    with pytest.raises(ValueError, match="citation"):
        pilot.evaluate([row])


def test_confirmation_requires_later_independent_data():
    other = dict(review(), phase="confirmation", id="q2", as_of="2025-02-02T00:00:00Z")
    with pytest.raises(ValueError, match="Overlapping"):
        pilot.evaluate([review(), other])
    other.update(campaign="new", investigation="j")
    with pytest.raises(ValueError, match="Shared evidence"):
        pilot.evaluate([review(), other])
    other.update(answerable=False, analyst_sources=[], reviews={}, as_of="2024-02-02T00:00:00Z")
    other["runs"]["candidate"] = other["runs"]["baseline"]
    with pytest.raises(ValueError, match="later"):
        pilot.evaluate([review(), other])


def test_inventory_fails_closed(tmp_path):
    common.write_result(tmp_path / "pilot.json", pilot.evaluate([]))
    inv = run.inventory(tmp_path, ["pilot"])
    assert inv["unverified"] == ["pilot"] and not inv["production_qualified"]
    assert "invariants" in inv["omitted"]
    common.write_result(tmp_path / "cyber.json", {})
    with pytest.raises(ValueError, match="release identity"):
        run.inventory(tmp_path, ["cyber"])


def test_runtime_audit_rejects_silent_fallback(tmp_path):
    log = tmp_path / "log"
    log.write_bytes(b"normal run\nreranking_failed_using_original_order\n")
    with pytest.raises(RuntimeError, match="fallback"):
        run.check_log(log)


def test_reopened_passages_keep_original_text_in_order():
    def note(i, text):
        return SimpleNamespace(content=SimpleNamespace(source_ref=f"doc#c{i}", raw=text))

    first = note(0, "One.")
    last = note(1, "Two.")
    bodies = {"doc": "One.\n\nTwo."}
    cyber.verify_text([last, first], bodies)
    with pytest.raises(ValueError, match="Duplicate"):
        cyber.verify_text([first, first], bodies)
    with pytest.raises(ValueError, match="mismatch"):
        cyber.verify_text([first, note(2, "Two.")], bodies)
    with pytest.raises(ValueError, match="mismatch"):
        cyber.verify_text([first, note(1, "Altered.")], bodies)
    with pytest.raises(ValueError, match="Incomplete"):
        cyber.verify_text([], bodies)


def test_phase_aggregation_includes_rotated_logs(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    for suffix, duration in [("", 2), (".1", 4)]:
        (logs / ("zettelforge.log" + suffix)).write_text(
            json.dumps(
                {
                    "phase_timings_ms": {"construct": duration},
                    "duration_ms": duration + 2,
                    "extra": "private",
                }
            ),
            encoding="utf-8",
        )
    result = cyber.phase_profile(tmp_path)
    assert result["events"] == 2 and result["times"]["construct"]["mean_ms"] == 3
    assert "private" not in json.dumps(result)


def test_sql_probe_keeps_filters_and_returns_the_same_eligible_notes(tmp_path):
    from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic
    from zettelforge.sqlite_backend import SQLiteBackend

    store = SQLiteBackend(data_dir=tmp_path)
    store.initialize()
    original = store._conn
    try:
        if not store._fts_available:
            pytest.skip("FTS5 unavailable")
        for key, label, domain in [
            ("yes", "GREEN", "cti"),
            ("secret", "RED", "cti"),
            ("other", "CLEAR", "general"),
            ("old", "CLEAR", "cti"),
        ]:
            note = MemoryNote(
                id=key,
                created_at="",
                updated_at="",
                content=Content(raw="orchard", source_type="observation", source_ref=key),
                semantic=Semantic(context=""),
                embedding=Embedding(),
                metadata=Metadata(domain=domain, tlp=label),
            )
            if key == "old":
                note.links.superseded_by = "yes"
            store.write_note(note)
        for conn in (original, sql_probe.RankConnection(original)):
            store._conn = conn
            hits = store.search_lexical(
                "orchard", k=1, domain="cti", max_tlp="GREEN", exclude_superseded=True
            )
            assert [n.id for n, _ in hits] == ["yes"]
    finally:
        store._conn = original
        store.close()
