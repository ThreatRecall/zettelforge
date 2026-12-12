# ruff: noqa: S101
"""Verify how unreviewed candidates move through storage and public graph reads."""

from hashlib import sha256

import pytest

from benchmarks.qualification.azerg import valid_evidence
from zettelforge import MemoryManager, Scope
from zettelforge.config import reload_config
from zettelforge.graph_retriever import GraphRetriever, StoreGraphSource
from zettelforge.scripts.neo4j_sync import read_source_graph

CLAIM = "Cobalt Strike was used by Fancy Bear"
TEXT = f"Évidence.  {CLAIM}.  CS Beacon was used by APT28."
KEY = "intrusion_set", "apt28", "tool", "cobalt-strike", "USES"


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
    reload_config()
    mm = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "vectors"))
    try:
        yield mm
    finally:
        mm.flush()
        mm.store.close()
        reload_config()


def uses(mm, tlp="GREEN", **kwargs):
    return [
        e
        for e in mm.get_entity_relationships("actor", "APT28", max_tlp=tlp, **kwargs)
        if e["relationship"] == "USES"
    ]


def test_fenced_assertions_and_observation_frames_at_ingest(manager):
    manager.remember(
        "```text\nExamples.\nAPT28 used Cobalt Strike.\nAPT28 deployed Mimikatz.\n```\n"
        "The report ruled out that APT28 used Cobalt Strike.",
        domain="cti",
        tlp="GREEN",
        evolve=False,
    )
    assert not uses(manager)
    for frame in ("APT28 was observed to use", "Researchers observed APT28 use"):
        note, _ = manager.remember(
            f"{frame} Cobalt Strike.", domain="cti", tlp="GREEN", evolve=False
        )
        (relationship,) = [e for e in uses(manager) if e["note_id"] == note.id]
        assert relationship["edge_type"] == "candidate"
        assert valid_evidence(relationship["edge_properties"], note.content.raw)


def test_ordinary_ingest_is_bound_to_evidence_and_never_enters_journal(manager, tmp_path):
    note, _ = manager.remember(TEXT, domain="cti", source_ref="alpha", tlp="GREEN", evolve=False)
    manager.remember(TEXT, domain="general", source_ref="other", tlp="CLEAR", evolve=False)
    assert uses(manager, "CLEAR") == []
    (edge,) = uses(manager)
    assert edge["note_id"] == note.id
    assert edge["edge_type"] == "candidate"
    assert edge["node"]["entity_value"] == "cobalt-strike"
    props = edge["edge_properties"]
    assert props["source_sha256"] == sha256(TEXT.encode()).hexdigest()
    assert TEXT[props["evidence_start"] : props["evidence_end"]] == CLAIM
    assert valid_evidence(props, TEXT)
    for bad in ({"evidence_start": True}, {"evidence_end": 500}, {"source_sha256": "abc"}):
        assert not valid_evidence({**props, **bad}, TEXT)
    paths = manager.traverse_graph("actor", "Fancy Bear", max_tlp="GREEN")
    (step,) = [p[0] for p in paths if len(p) == 1 and p[0]["edge_type"] == "candidate"]
    assert step["note_id"] == note.id and valid_evidence(step["edge_properties"], TEXT)
    assert all(p[0]["edge_type"] != "candidate" for p in paths if len(p) > 1)
    assert not any(e["edge_type"] == "candidate" for e in read_source_graph(manager.store)["edges"])
    assert not (tmp_path / "decisions.sqlite3").exists()
    scope = Scope(domain="cti", max_tlp="RED")
    assert manager.decision_memory(tenant_id="lab").facts(scope) == []


def test_strict_statement_priority_and_separate_sources(manager):
    first, _ = manager.remember(
        TEXT + " APT28 used Cobalt Strike.", domain="cti", source_ref="a", tlp="GREEN", evolve=False
    )
    second, _ = manager.remember(
        TEXT, domain="threat_intel", source_ref="b", tlp="GREEN", evolve=False
    )
    assert {e["note_id"]: e["edge_type"] for e in uses(manager)} == {
        first.id: "asserted",
        second.id: "candidate",
    }
    (strict,) = [e for e in uses(manager) if e["note_id"] == first.id]
    assert strict["edge_properties"]["method"] == "explicit_text"
    with pytest.raises(ValueError, match="conflicting candidate"):
        manager.ingest_relationship(*KEY, properties={"edge_type": "causal", "note_id": second.id})
    (suggested,) = [e for e in uses(manager) if e["note_id"] == second.id]
    assert suggested["edge_type"] == "candidate"
    assert valid_evidence(suggested["edge_properties"], TEXT)
    manager.store.add_kg_edge(
        *KEY, note_id=second.id, properties={"edge_type": "asserted", "tlp": "RED"}
    )
    manager.store.add_kg_edge(
        *KEY, note_id=second.id, properties={"edge_type": "candidate", "tlp": "CLEAR"}
    )
    assert [e["note_id"] for e in uses(manager)] == [first.id]
    (imported,) = [e for e in uses(manager, "RED") if e["note_id"] == second.id]
    assert imported["edge_type"] == "asserted"
    assert imported["edge_properties"] == {"tlp": "RED"}


def test_candidate_only_endpoints_stay_out_of_sync_after_deletion(manager):
    note, _ = manager.remember("Local evidence for review.", domain="cti", tlp="RED", evolve=False)
    store = manager.store
    key = ("tool", "sampleone", "tool", "sampletwo", "USES")
    store.add_kg_edge(*key, note_id=note.id, properties={"edge_type": "candidate"})

    def exported():
        return {node["entity_value"] for node in read_source_graph(store)["nodes"]}

    assert not {"sampleone", "sampletwo"} & exported()
    store.delete_note(note.id)
    assert not {"sampleone", "sampletwo"} & exported()
    store.add_kg_edge(*key, properties={"edge_type": "asserted"})
    assert {"sampleone", "sampletwo"} <= exported()


@pytest.mark.parametrize("edit", ["text", "reference", "domain", "deletion"])
def test_mutations_cannot_leave_stale_candidate_spans(manager, edit):
    note, _ = manager.remember(TEXT, domain="cti", source_ref="alpha", tlp="GREEN", evolve=False)
    assert uses(manager)
    note.metadata.tlp = "RED"
    manager.store.rewrite_note(note)
    assert not uses(manager)
    assert uses(manager, "RED")[0]["edge_properties"]["tlp"] == "TLP:RED"
    paths = manager.traverse_graph("actor", "APT28", max_tlp="RED")
    (step,) = [p[0] for p in paths if p[0]["edge_type"] == "candidate"]
    assert step["edge_properties"]["tlp"] == "TLP:RED"
    note.links.superseded_by = "replacement"
    manager.store.rewrite_note(note)
    assert not uses(manager, "RED")
    assert uses(manager, "RED", include_expired=True)
    if edit == "deletion":
        manager.store.delete_note(note.id)
    else:
        if edit == "text":
            note.content.raw = "Correction. No such relationship."
        elif edit == "domain":
            note.metadata.domain = "general"
        else:
            note.content.source_ref = "other"
        manager.store.write_note(note)
    assert not uses(manager, "RED", include_expired=True)
    assert not any(e["edge_type"] == "candidate" for e in manager.store.get_all_kg_edges())


def test_graph_recall_cannot_cross_an_unreviewed_edge(manager):
    store = manager.store
    with pytest.raises(ValueError, match="reserved"):
        manager.ingest_relationship(*KEY, properties={"edge_type": "candidate"})
    # A genuine local edge, with no co-mention path between the endpoints.
    source, _ = manager.remember("Evidence record.", domain="cti", evolve=False)
    store.add_kg_edge(*KEY, note_id=source.id, properties={"edge_type": "candidate"})
    node = store.get_kg_node(*KEY[:2])
    (edge,) = store.get_kg_edges_from(node["node_id"])
    assert edge["edge_type"] == "candidate"
    store.add_kg_edge("tool", "cobalt-strike", "note", "result", "MENTIONED_IN")
    reader = GraphRetriever(StoreGraphSource(store))
    query = {"intrusion_set": ["apt28"]}
    assert not reader.retrieve_note_ids(query)
    store.add_kg_edge(*KEY, note_id=source.id, properties={"edge_type": "asserted"})
    assert [r.note_id for r in reader.retrieve_note_ids(query)] == ["result"]


@pytest.mark.parametrize("method", ["get_entity_relationships", "traverse_graph"])
@pytest.mark.parametrize("edit", ["delete", "replace"])
def test_invalidation_between_selection_and_access(manager, monkeypatch, method, edit):
    note, _ = manager.remember(TEXT, domain="cti", source_ref="alpha", tlp="GREEN", evolve=False)
    store = manager.store
    original = store._edge_source_allowed
    touched = []

    def interleave(*args, **kwargs):
        if kwargs.get("candidate_id") and not touched:
            touched.append(note.id)
            if edit == "delete":
                store.delete_note(note.id)
            else:
                note.content.raw = "Correction."
                store.rewrite_note(note)
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "_edge_source_allowed", interleave)
    result = getattr(manager, method)("actor", "APT28", max_tlp="GREEN")
    steps = [s for path in result for s in path] if method == "traverse_graph" else result
    assert touched == [note.id]
    assert not any(s["edge_type"] == "candidate" for s in steps)
