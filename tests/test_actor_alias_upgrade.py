"""SQLite actor aliases must preserve note recall and graph paths across upgrades."""

# ruff: noqa: S101

from contextlib import closing
from pathlib import Path

import pytest

from zettelforge import MemoryManager
from zettelforge.note_constructor import NoteConstructor
from zettelforge.sqlite_backend import SQLiteBackend


@pytest.mark.parametrize(
    ("bucket", "legacy_key", "alias", "number"),
    [
        ("actor", "threat-group-3390", "Emissary Panda", "APT27"),
        ("actor", "zirconium", "Violet Typhoon", "APT31"),
        ("actor", "leviathan", "Gingham Typhoon", "APT40"),
        ("intrusion_set", "zirconium", "APT-31", "APT31"),
        ("actor", "apt3", "Gothic Panda", "APT3"),
        ("actor", "apt10", "Red Apollo", "APT10"),
        ("actor", "apt17", "Deputy Dog", "APT17"),
    ],
)
def test_actor_upgrade_preserves_recall_and_two_hop_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    bucket: str,
    legacy_key: str,
    alias: str,
    number: str,
) -> None:
    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
    monkeypatch.setattr("zettelforge.config._config", None)
    monkeypatch.setattr("zettelforge.knowledge_graph._kg_instance", None)

    # Seed only the old key. Indexing this note with today's resolver could mask a split.
    with closing(SQLiteBackend(data_dir=tmp_path)) as store:
        store.initialize()
        old = NoteConstructor().construct(f"Historical {alias} activity.", domain="cti")
        store.write_note(old)
        store.add_entity_mapping(bucket, legacy_key, old.id)
        store.add_kg_edge("campaign", "case1", bucket, legacy_key, "ATTRIBUTED_TO", note_id=old.id)

    mm = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "vectors"))
    with closing(mm.store):
        new, _ = mm.remember(f"{alias} used Cobalt Strike.", domain="cti", evolve=False)
        for query in (alias, number):
            assert {n.id for n in mm.recall_actor(query)} == {old.id, new.id}

        mm.ingest_relationship(bucket, number, "tool", "sample", "USES_TOOL")
        paths = mm.traverse_graph("campaign", "case1", max_depth=2)
        uses = [path for path in paths if len(path) == 2 and path[1]["relationship"] == "USES"]
        assert len(uses) == 1
        first, second = uses[0]
        assert first["note_id"] == old.id
        assert first["to_value"] == second["from_value"] == legacy_key
        assert second["to_value"] == "cobalt-strike"
        assert second["note_id"] == new.id
        assert any(len(path) == 2 and path[1]["to_value"] == "sample" for path in paths)
