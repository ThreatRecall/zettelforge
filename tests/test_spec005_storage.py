"""Spec 005 storage invariants across collisions, history and graph replay."""

# ruff: noqa: S101

import json
import math
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import UUID

import pytest

from zettelforge.knowledge_graph import KnowledgeGraph, _sqlite_shortest_path
from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic
from zettelforge.sqlite_backend import SQLiteBackend


@pytest.fixture
def store(tmp_path):
    with closing(SQLiteBackend(data_dir=tmp_path)) as db:
        db.initialize()
        yield db


def observation(text, note_id=""):
    return MemoryNote(
        id=note_id,
        created_at="",
        updated_at="",
        content=Content(raw=text, source_type="observation", source_ref=f"ref:{text}"),
        semantic=Semantic(context=""),
        embedding=Embedding(),
        metadata=Metadata(domain="cti", tlp="TLP:CLEAR"),
    )


def test_equal_prefix_true_collision_and_exhaustion(store):
    first, second, third, blocked = map(observation, ("pear", "peach", "plum", "apple"))
    ids = [UUID("cafe" + f"{i:028x}") for i in range(3)]
    with (
        patch("zettelforge.sqlite_backend.datetime", wraps=datetime) as clock,
        patch("zettelforge.sqlite_backend.uuid") as generator,
    ):
        clock.now.return_value = datetime(2026, 3, 1, tzinfo=UTC)
        generator.uuid4.side_effect = [ids[0], ids[1], ids[0], ids[2]]
        for note in (first, second, third):
            store.write_note(note)
        assert [n.id for n in (first, second, third)] == [
            f"note_20260301_000000_{uid.hex}" for uid in ids
        ]
        generator.uuid4.side_effect = None
        generator.uuid4.return_value = ids[0]
        with pytest.raises(sqlite3.IntegrityError, match="unique note ID"):
            store.write_note(blocked)
    assert not blocked.id
    assert store.count_notes() == 3
    for note in (first, second, third):
        assert store.get_note_by_id(note.id) == note
        if store._fts_available:
            hits = store.search_lexical(note.content.raw, include_expired=True)
            assert [n.id for n, _ in hits] == [note.id]


def test_concurrent_generated_writes_and_explicit_legacy_updates_survive_reopen(tmp_path):
    notes = [observation(f"orchard item {i}") for i in range(48)]
    old = observation("former", "note_20240301_112233_dead")
    with (
        closing(SQLiteBackend(data_dir=tmp_path)) as one,
        closing(SQLiteBackend(data_dir=tmp_path)) as two,
    ):
        one.initialize()
        two.initialize()
        one.write_note(old)
        with ThreadPoolExecutor(max_workers=6) as workers:
            tasks = [workers.submit((one, two)[i % 2].write_note, n) for i, n in enumerate(notes)]
            for task in tasks:
                task.result()
        old.content.raw = "intermediate"
        two.write_note(old)
        assert one.get_note_by_id(old.id) == old
        old.content.raw = "replacement"
        one.rewrite_note(old)
    with closing(SQLiteBackend(data_dir=tmp_path)) as reopened:
        reopened.initialize()
        assert reopened.count_notes() == len(notes) + 1
        assert reopened.get_note_by_id(old.id) == old
        for n in notes:
            assert reopened.get_note_by_source_ref(n.content.source_ref) == n
        if reopened._fts_available:
            assert not reopened.search_lexical("former intermediate")
            assert reopened.search_lexical("replacement")[0][0] == old
            hits = reopened.search_lexical("orchard", k=len(notes))
            assert {n.id for n, _ in hits} == {n.id for n in notes}


def test_recent_vector_precision_and_freshness(store):
    note = observation("orchard")
    values = [math.sin(i) for i in range(764)] + [
        sys.float_info.max,
        sys.float_info.min,
        1e-315,
        -0.0,
    ]
    note.embedding = Embedding(vector=values, input_hash="original")
    note.metadata.salience_breakdown = {"signal": 0.2}
    note.links.related = ["related"]
    store.write_note(note)
    read = store.get_recent_notes_by_domain("cti", 1)[0]
    assert read == note
    assert [f.hex() for f in read.embedding.vector] == [f.hex() for f in values]
    note.embedding.vector[0] = 0.25
    note.embedding.input_hash = "new"
    store.rewrite_note(note)
    assert store.get_recent_notes_by_domain("cti", 1) == [note]
    assert read.embedding.vector[0] == 0.0


def test_existing_notes_across_index_batches(store):
    store.write_note(observation("pear", "local"))
    store.write_note(observation("plum", "imported'id"))
    assert store.existing_note_ids([]) == set()
    refs = ["local", *[f"external-{i}" for i in range(1200)], "imported'id", "local"]
    assert store.existing_note_ids(refs) == {"local", "imported'id"}
    store.delete_note("local")
    assert store.existing_note_ids(refs) == {"imported'id"}


def _mixed_sources(store):
    blocked = [
        observation("orchard orchard orchard", key)
        for key in ("expired", "old", "secret", "outside")
    ]
    blocked[0].metadata.persistence_semantics = "intelligence"
    blocked[0].created_at = blocked[0].updated_at = "2001-03-01T00:00:00+04:00"
    blocked[1].links.superseded_by = "current"
    blocked[2].metadata.tlp = "TLP:RED"
    blocked[3].metadata.domain = "elsewhere"
    for note in [*blocked, observation("a distant orchard", "current")]:
        store.write_note(note)


def test_fts_applies_scope_and_history_before_limit(store):
    if not store._fts_available:
        pytest.skip("FTS5 unavailable")
    _mixed_sources(store)
    scope = {"domain": "cti", "max_tlp": "CLEAR", "exclude_superseded": True}
    assert [n.id for n, _ in store.search_lexical("orchard", k=1, **scope)] == ["current"]
    history = store.search_lexical("orchard", include_expired=True, **scope)
    assert {n.id for n, _ in history} == {"expired", "current"}
    note = store.get_note_by_id("expired")
    note.updated_at = datetime.now(UTC).isoformat()
    store.write_note(note)
    assert store.search_lexical("orchard", k=1, **scope)[0][0].id == "expired"


def test_rank_matches_bm25_with_ties_at_cutoff(store):
    if not store._fts_available:
        pytest.skip("FTS5 unavailable")
    for i in range(30):
        text = "orchard orchard" if i == 0 else "orchard pear" if i < 10 else "pear"
        store.write_note(observation(text, str(i)))
    rows = store._conn.execute(
        "SELECT n.id, bm25(notes_fts) AS rank_score FROM notes_fts "
        "JOIN notes n ON n.id = notes_fts.note_id WHERE notes_fts MATCH ? "
        "ORDER BY rank_score ASC LIMIT ?",
        ('"orchard"', 5),
    ).fetchall()
    assert len(rows) == 5
    assert rows[0][1] < rows[1][1] == rows[-1][1]
    assert [(note.id, score) for note, score in store.search_lexical("orchard", k=5)] == [
        (row[0], -row[1]) for row in rows
    ]


CLAIM = ("incident", "case", "actor", "group", "ATTRIBUTED_TO")


def test_distinct_claims_corrections_and_unqualified_edges_survive_replay(store, tmp_path):
    graph = KnowledgeGraph(str(tmp_path))
    for write in (graph.add_edge, store.add_kg_edge):
        attrs = {"note_id": "one", "valid_from": "2023-03-04", "edge_type": "asserted"}
        first = write(*CLAIM, properties=attrs)
        assert attrs["edge_type"] == "asserted"
        replay = write(*CLAIM, properties=attrs)
        assert replay == first
        other = write(*CLAIM, properties={**attrs, "note_id": "two", "valid_from": "2024-03-04"})
        correction = write(*CLAIM, properties={"note_id": "one", "valid_until": "2024-03-03"})
        assert correction == first
        plain = write(*CLAIM)
        repeated = write(*CLAIM)
        assert repeated == plain
        assert len({plain, other, first}) == 3
    store.close()
    store.initialize()
    for read in (KnowledgeGraph(str(tmp_path)).get_neighbors, store.get_kg_neighbors):
        for day, source in (("2023-04-05", "one"), ("2024-04-05", "two")):
            rows = read("incident", "case", at_time=day)
            assert {r["note_id"] for r in rows} == {"", source}
        rows = read("incident", "case", include_expired=True)
        assert len(rows) == 3
        assert sum(r["edge_type"] == "asserted" for r in rows) == 2


def test_recover_old_jsonl_shared_id_and_later_correction(tmp_path):
    graph = KnowledgeGraph(str(tmp_path))
    graph.add_edge(*CLAIM, properties={"note_id": "one", "valid_from": "2021-01-01"})
    original = json.loads(graph.edges_file.read_text())
    with graph.edges_file.open("a") as out:
        for day in ("2022-01-01", "2023-01-01"):
            original["properties"].update(note_id="two", valid_from=day)
            out.write(json.dumps(original) + "\n")
    recovered = KnowledgeGraph(str(tmp_path))
    assert len(recovered.get_neighbors("incident", "case", at_time="2022-05-01")) == 1
    restored_id = recovered.add_edge(
        *CLAIM, properties={"note_id": "two", "attributed_by": "analyst"}
    )
    assert restored_id != original["edge_id"]
    replayed = KnowledgeGraph(str(tmp_path))
    rows = replayed.get_neighbors("incident", "case", at_time="2024-05-01")
    assert {r["note_id"]: r["edge_properties"]["valid_from"] for r in rows} == {
        "one": "2021-01-01",
        "two": "2023-01-01",
    }
    restored = replayed.add_edge(*CLAIM, properties={"note_id": "two"})
    assert restored == restored_id


def test_graph_filters_sources_and_still_checks_markings_for_history(store, tmp_path):
    _mixed_sources(store)
    for key in ("expired", "old", "secret", "outside", "current"):
        store.add_kg_edge(*CLAIM, note_id=key, properties={"edge_type": "causal"})
    node = store.get_kg_node("incident", "case")["node_id"]
    edges = store.get_kg_edges_from(node, domain="cti", max_tlp="CLEAR")
    assert [e["note_id"] for e in edges] == ["current"]
    history = store.get_kg_edges_from(
        node, domain="cti", max_tlp="CLEAR", include_expired=True, exclude_superseded=False
    )
    assert {e["note_id"] for e in history} == {"expired", "old", "current"}
    for getter, start in (
        (store.get_causal_edges, ("incident", "case")),
        (store.get_incoming_causal, ("actor", "group")),
        (store.get_kg_neighbors, ("incident", "case")),
    ):
        assert {e["note_id"] for e in getter(*start, max_tlp="CLEAR")} == {"outside", "current"}
        history = getter(*start, max_tlp="CLEAR", include_expired=True)
        assert {e["note_id"] for e in history} == {"outside", "expired", "old", "current"}
    paths = store.traverse_kg("incident", "case", max_tlp="CLEAR")
    assert {steps[-1]["note_id"] for steps in paths} == {"outside", "current"}
    store.add_kg_edge("actor", "group", "asset", "a", "LINK", note_id="expired")
    store.add_kg_edge(
        "actor", "group", "asset", "a", "LINK", note_id="current", properties={"revoked": True}
    )
    assert _sqlite_shortest_path(str(tmp_path), "incident", "case", "asset", "a") is None


@pytest.mark.parametrize(
    "method", ["get_kg_neighbors", "traverse_kg", "get_causal_edges", "get_incoming_causal"]
)
def test_graph_cutoff_applies_to_both_claim_and_source(store, method):
    # UTC creation at May 5 midnight. Intelligence expires after seven full days.
    for key, created in (
        ("original", "2020-05-04T23:00:00-01:00"),
        ("renewed", "2020-05-05"),
        ("restricted", "2020-05-05"),
        ("future-note", "2020-05-13T00:00:01Z"),
        ("undated", "invalid"),
    ):
        note = observation(key, key)
        note.created_at = note.updated_at = created
        note.metadata.persistence_semantics = "intelligence"
        if key == "original":
            # Backfill and access after the historical cutoff must not renew the TTL.
            note.metadata.ttl_anchor = note.updated_at = "2021-05-05"
        elif key == "renewed":
            note.updated_at = "2020-05-11"
        elif key == "future-note":
            note.metadata.persistence_semantics = "knowledge"
        store.write_note(note)
        store.add_kg_edge(*CLAIM, note_id=key, properties={"edge_type": "causal"})
        if key == "restricted":
            note.metadata.tlp = "TLP:RED"
            store.rewrite_note(note)

    for key, validity in (
        ("external", {"valid_from": "2020-05-12", "valid_until": "2020-05-13"}),
        ("future-claim", {"valid_from": "2020-05-14"}),
        ("past-claim", {"valid_until": "2020-05-10"}),
        ("revoked", {"revoked": True}),
    ):
        store.add_kg_edge(*CLAIM, note_id=key, properties={"edge_type": "causal", **validity})

    def sources(cutoff, **filters):
        start = CLAIM[2:4] if method == "get_incoming_causal" else CLAIM[:2]
        rows = getattr(store, method)(*start, at_time=cutoff, max_tlp="CLEAR", **filters)
        if method == "traverse_kg":
            rows = [path[-1] for path in rows]
        return {edge["note_id"] for edge in rows}

    assert sources("2020-05-12T23:59:59Z") == {"original", "renewed", "external"}
    expiry = datetime(2020, 5, 13, tzinfo=UTC)
    assert sources(expiry) == {"renewed", "external"}
    assert sources(expiry, include_expired=True) == {"original", "renewed", "external"}
    assert sources("2020-05-12T19:00:01-05:00") == {"renewed", "future-note"}


def test_delete_rolls_back_projections_together_and_preserves_external_claims(store):
    store.write_note(observation("orchard", "local"))
    store.add_entity_mapping("actor", "group", "local")
    store.add_kg_node("note", "local", {"content": "orchard"})
    store.add_kg_node("actor", "local")
    store.add_kg_edge(*CLAIM, note_id="local")
    store.add_kg_edge(*CLAIM, note_id="external")
    store.add_kg_edge("actor", "group", "note", "local", "MENTIONED_IN")
    store.add_kg_edge("note", "local", "note", "previous", "SUPERSEDES")

    def abort_delete():
        with store.write_transaction():
            store.delete_note("local")
            assert store.get_note_by_id("local") is None
            raise RuntimeError("abort")

    with pytest.raises(RuntimeError, match="abort"):
        abort_delete()
    assert store.get_note_by_id("local")
    assert store.get_kg_node("note", "local")
    assert store.get_note_ids_for_entity("actor", "group") == ["local"]
    assert len(store.get_all_kg_edges()) == 4
    if store._fts_available:
        assert store.search_lexical("orchard")
    deleted = store.delete_note("external")
    assert not deleted
    deleted = store.delete_note("local")
    assert deleted
    store.close()
    store.initialize()
    assert store.get_note_by_id("local") is None
    assert store.get_kg_node("note", "local") is None
    assert store.get_kg_node("actor", "local")
    assert not store.get_note_ids_for_entity("actor", "group")
    assert [e["note_id"] for e in store.get_all_kg_edges()] == ["external"]
    assert not store.search_lexical("orchard", include_expired=True)


def test_supersedes_keeps_link_without_exposing_cached_predecessor(store):
    old = observation("superseded content", "old")
    old.links.superseded_by = "current"
    store.write_note(old)
    store.write_note(observation("revision", "current"))
    store.add_kg_node("note", "old", {"content": old.content.raw})
    store.add_kg_edge("note", "current", "note", "old", "SUPERSEDES", note_id="current")
    target = store.get_kg_neighbors("note", "current")[0]["node"]
    assert target["entity_value"] == "old"
    assert target["properties"] == {}
    history = store.get_kg_neighbors("note", "current", include_expired=True)
    assert history[0]["node"]["properties"]["content"] == old.content.raw
    old.metadata.tlp = "TLP:RED"
    store.rewrite_note(old)
    assert not store.get_kg_neighbors("note", "current", max_tlp="CLEAR")
    assert not store.get_kg_neighbors("note", "current", max_tlp="CLEAR", include_expired=True)
