"""Supersession requires an explicit, transactional replacement decision."""

import pytest

from zettelforge import MemoryManager
from zettelforge.config import get_config


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(get_config().retrieval, "rerank_enabled", False)
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    monkeypatch.setattr(get_config().enrichment, "enabled", False)
    mm = MemoryManager(jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance"))
    yield mm
    mm.flush()
    mm.store.close()


def test_shared_campaign_does_not_supersede(manager):
    first, _ = manager.remember("Operation Shore quarterly evidence review", domain="cti")
    second, _ = manager.remember("Operation Shore meeting minutes", domain="incident")
    assert not manager.mark_note_superseded(first.id, second.id)
    assert not manager.mark_note_superseded(first.id, first.id)
    assert manager.store.get_note_by_id(first.id).links.superseded_by is None
    assert first.id in {n.id for n in manager.recall("Operation Shore quarterly", domain="cti")}
    assert all(n.metadata.domain == "cti" for n in manager.recall("Operation Shore", domain="cti"))


def test_temporal_graph(manager):
    old, _ = manager.remember("Server ALPHA maintenance is scheduled", domain="incident")
    new, _ = manager.remember("Server ALPHA maintenance completed", domain="incident")
    assert manager.mark_note_superseded(old.id, new.id)
    assert manager.mark_note_superseded(old.id, new.id)
    assert not manager.mark_note_superseded(new.id, old.id)
    assert manager.store.get_note_by_id(new.id).links.supersedes == [old.id]
    assert manager.store.get_note_by_id(old.id).links.superseded_by == new.id
    edges = manager.store.get_kg_neighbors("note", new.id, relationship="SUPERSEDES")
    assert len(edges) == 1 and edges[0]["node"]["entity_value"] == old.id
    assert edges[0]["edge_properties"]["timestamp"]
    assert old.id not in {n.id for n in manager.recall("ALPHA maintenance")}
    assert old.id in {n.id for n in manager.recall("ALPHA maintenance", exclude_superseded=False)}


def test_failed_correction_rolls_back(manager, monkeypatch):
    old, _ = manager.remember("CVE-2024-3094 assessment pending")
    new, _ = manager.remember("CVE-2024-3094 assessment complete")

    def unavailable(**kwargs):
        raise RuntimeError("graph unavailable")

    monkeypatch.setattr(manager.store, "add_temporal_edge", unavailable)
    with pytest.raises(RuntimeError, match="graph unavailable"):
        manager.mark_note_superseded(old.id, new.id)
    assert manager.store.get_note_by_id(old.id).links.superseded_by is None
    assert manager.store.get_note_by_id(new.id).links.supersedes == []
    assert {n.id for n in manager.recall_cve("CVE-2024-3094")} == {old.id, new.id}


def test_recent_by_domain_uses_ordered_index(manager):
    plan = manager.store._conn.execute(
        "EXPLAIN QUERY PLAN SELECT * FROM notes WHERE domain=? ORDER BY created_at DESC LIMIT ?",
        ("cti", 200),
    ).fetchall()
    assert any("idx_notes_domain_recent" in row[3] for row in plan)
    assert all("TEMP B-TREE" not in row[3] for row in plan)


def test_lexical_policy_filters_before_limit(manager):
    visible, _ = manager.remember(
        "housekeeping zebra minutes for the full quarter", tlp="TLP:CLEAR"
    )
    manager.remember("zebra zebra zebra", tlp="TLP:GREEN")
    rows = manager.store.search_lexical("zebra", k=1, max_tlp="TLP:CLEAR")
    assert [note.id for note, _ in rows] == [visible.id]


def test_reinforcement_preserves_concurrent_restriction(manager, monkeypatch):
    from zettelforge import memory_spacing

    note, _ = manager.remember("Quarterly APT28 review", domain="cti", tlp="CLEAR")
    monkeypatch.setattr(get_config().spacing, "enabled", True)
    calls = []

    def due(candidate, config):
        if not calls:
            updated = manager.store.get_note_by_id(candidate.id)
            updated.metadata.tlp = "TLP:RED"
            manager.store.rewrite_note(updated)
        calls.append(candidate.id)
        return True

    monkeypatch.setattr(memory_spacing, "should_reinforce", due)
    manager.recall("APT28 review", domain="cti")
    stored = manager.store.get_note_by_id(note.id)
    assert stored.metadata.tlp == "TLP:RED"
    assert stored.metadata.reinforcement_counter == 1
    assert stored.metadata.access_count == 1
    assert manager.traverse_graph("actor", "APT28", max_tlp="CLEAR") == []
