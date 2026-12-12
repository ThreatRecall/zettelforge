"""Spec 003 — explicit failure, index recovery and ANN opt-in."""

import runpy
from pathlib import Path
from unittest.mock import Mock

import lancedb
import pytest
import requests

from zettelforge import vector_memory as vm
from zettelforge.config import get_config
from zettelforge.memory_manager import MemoryManager
from zettelforge.memory_store import MemoryStore
from zettelforge.note_constructor import NoteConstructor
from zettelforge.sqlite_backend import SQLiteBackend
from zettelforge.vector_retriever import VectorRetriever

rebuild = runpy.run_path(str(Path(__file__).parents[1] / "scripts/rebuild_index.py"))[
    "rebuild_indexes"
]


@pytest.fixture(autouse=True)
def local_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    vm.reset_embedding_cache_for_tests()
    yield
    vm.reset_embedding_cache_for_tests()


def test_embedding_outage_does_not_cache_or_index_fake_vectors(tmp_path, monkeypatch):
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    note = NoteConstructor().construct("Blue Heron transcript", domain="cti")
    assert note.embedding.vector
    store = MemoryStore()
    store.write_note(note)
    assert store.lancedb.open_table("notes_cti").count_rows() == 1
    note.content.raw = "Blue Heron meeting transcript"
    note.embedding.vector = vm.get_embedding(note.content.raw)
    store._index_in_lance(note)
    assert store.lancedb.open_table("notes_cti").count_rows() == 1
    retriever = VectorRetriever(memory_store=store, note_lookup=lambda _: note)
    monkeypatch.setattr(retriever, "_retrieve_via_memory", Mock(side_effect=AssertionError("unexpected fallback")))
    results = retriever.retrieve(note.content.raw, return_scores=True)
    assert results[0][0].id == note.id
    assert results[0][1] == pytest.approx(1.0, abs=1e-5)
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "fastembed")
    monkeypatch.setattr(vm, "_get_embed_model", Mock(side_effect=RuntimeError("offline")))
    note.embedding.vector = vm.get_embedding(note.content.raw)
    assert note.embedding.vector == []
    store._index_in_lance(note)
    assert store.lancedb.open_table("notes_cti").count_rows() == 0
    assert VectorRetriever(memory_store=store).retrieve(note.content.raw) == []
    post.assert_not_called()

    model = Mock()
    model.embed.return_value = [Mock(tolist=lambda: [0.01] * 768)]
    monkeypatch.setattr(vm, "_get_embed_model", lambda: model)
    assert vm.get_embedding(note.content.raw) == [0.01] * 768


def test_unavailable_provider_keeps_lexical_recall_and_aborts_rebuild(tmp_path, monkeypatch):
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setattr(requests, "post", Mock(side_effect=ConnectionError("offline")))
    monkeypatch.setattr(get_config().enrichment, "enabled", False)
    monkeypatch.setattr(get_config().retrieval, "rerank_enabled", False)
    mm = MemoryManager()
    try:
        note, _ = mm.remember("Meadowlark77 incident summary", domain="cti")
        assert mm.store.get_note_by_id(note.id).embedding.vector == []
        assert mm.recall("Meadowlark77")[0].id == note.id
        with pytest.raises(ValueError, match="Embedding unavailable"):
            rebuild()
        assert mm.recall("Meadowlark77")[0].id == note.id
    finally:
        mm.store.close()


def test_sqlite_rebuild_ignores_legacy_data_and_refreshes_both_indexes(tmp_path):
    db = SQLiteBackend()
    db.initialize()
    note = NoteConstructor().construct("Blue Heron transcript", domain="cti")
    expected = note.embedding.vector
    note.embedding.vector = []
    db.write_note(note)
    (tmp_path / "notes.jsonl").write_text("stale JSONL", encoding="utf-8")
    assert rebuild() == {"notes_cti": 1}
    assert db.get_note_by_id(note.id).embedding.vector == expected
    store = MemoryStore()
    table = store.lancedb.open_table("notes_cti")
    assert not table.list_indices()
    assert table.search(expected).limit(1).to_list()[0]["id"] == note.id
    retriever = VectorRetriever(
        memory_store=store, note_iterator=db.iterate_notes, note_lookup=db.get_note_by_id
    )
    assert retriever.retrieve(note.content.raw, use_lancedb=False)[0].id == note.id
    db.close()


def test_failure_after_staging_preserves_live_vectors(tmp_path, monkeypatch):
    db = SQLiteBackend()
    db.initialize()
    note = NoteConstructor().construct("Original note", domain="cti")
    db.write_note(note)
    rebuild()
    before = note.embedding.vector
    note.content.raw = "Edited note"
    note.embedding.vector = []
    db.rewrite_note(note)
    live = tmp_path / "vectordb"
    rename = Path.rename

    def fail_publish(path, target):
        if target.parent == live and path.parent.name.startswith(".rebuild-"):
            raise OSError("simulated publication failure")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_publish)
    with pytest.raises(OSError, match="publication failure"):
        rebuild()
    assert db.get_note_by_id(note.id).embedding.vector == []
    table = lancedb.connect(str(live)).open_table("notes_cti")
    assert table.search(before).limit(1).to_list()[0]["content"] == "Original note"
    db.close()


def test_legacy_source_is_explicit_and_ann_is_opt_in(tmp_path):
    source = tmp_path / "archive.jsonl"
    notes = []
    for i in range(32):
        note = NoteConstructor().construct(f"Record {i}", domain="cti")
        note.id = f"note_{i}"
        notes.append(note)
    source.write_text("".join(n.model_dump_json() + "\n" for n in notes), encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        rebuild()
    assert rebuild(jsonl_path=source, ann_min_rows=32) == {"notes_cti": 32}
    table = lancedb.connect(str(tmp_path / "vectordb")).open_table("notes_cti")
    assert table.list_indices()
    match = table.search(notes[5].embedding.vector).distance_type("cosine").limit(1).to_list()
    assert match[0]["id"] == notes[5].id
