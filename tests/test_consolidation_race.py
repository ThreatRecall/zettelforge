# ruff: noqa: S101
"""Consolidation must not restore an earlier snapshot over a concurrent edit."""

from types import SimpleNamespace
from unittest.mock import Mock

from zettelforge.consolidation import ConsolidationEngine
from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic
from zettelforge.sqlite_backend import SQLiteBackend


def test_consolidation_promotes_only_unchanged_candidates(tmp_path, monkeypatch):
    store = SQLiteBackend(data_dir=tmp_path)
    store.initialize()
    try:
        for name in ("expired", "restricted", "superseded", "edited", "deleted", "stable"):
            store.write_note(
                MemoryNote(
                    id=name,
                    created_at="",
                    updated_at="",
                    content=Content(
                        raw=f"APT28 bulletin {name}", source_type="report", source_ref=name
                    ),
                    semantic=Semantic(context=""),
                    embedding=Embedding(),
                    metadata=Metadata(domain="cti", tier="B", tlp="TLP:GREEN"),
                )
            )

        enumerate_notes = store.iterate_notes
        expected = {}

        def interleaved_notes():
            # Finish the scan, then commit edits before the engine can promote any row.
            yield from enumerate_notes()
            expired = store.get_note_by_id("expired")
            expired.metadata.persistence_semantics = "intelligence"
            expired.metadata.ttl_anchor = expired.created_at = expired.updated_at = "2020-01-01"
            restricted = store.get_note_by_id("restricted")
            restricted.metadata.tlp = "TLP:RED"
            superseded = store.get_note_by_id("superseded")
            superseded.links.superseded_by = "stable"
            corrected = store.get_note_by_id("edited")
            corrected.content.raw = "Unrelated correction"
            # Explicit-ID writes can retain updated_at. A timestamp alone is insufficient.
            for edited in (expired, restricted, superseded, corrected):
                store.write_note(edited)
            store.delete_note("deleted")
            expected.update((note.id, note) for note in enumerate_notes())
            expected["stable"].metadata.tier = "A"

        monkeypatch.setattr(store, "iterate_notes", interleaved_notes)
        # The manager supplies this compatibility alias for legacy consolidation.
        monkeypatch.setattr(store, "_rewrite_note", store.rewrite_note, raising=False)
        indexer = Mock()
        indexer.extractor.extract_all.return_value = {"actor": ["APT28"]}
        report = ConsolidationEngine(SimpleNamespace(store=store, indexer=indexer)).consolidate()

        assert not report["errors"]
        assert report["notes_examined"] == 6
        assert report["notes_consolidated"] == 1
        assert store.get_note_by_id("deleted") is None
        assert store.get_note_by_id("expired").is_expired()
        assert {note.id: note for note in enumerate_notes()} == expected
    finally:
        store.close()
