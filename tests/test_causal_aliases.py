"""Causal triples and ordinary graph lookups must use the same actor keys."""

# ruff: noqa: S101

from contextlib import closing
from pathlib import Path

import pytest

from zettelforge import MemoryManager


def test_causal_edges_resolve_both_actor_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
    monkeypatch.setattr("zettelforge.config._config", None)
    monkeypatch.setattr("zettelforge.knowledge_graph._kg_instance", None)
    mm = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "vectors"))
    with closing(mm.store):
        triples = [
            {"subject": "APT31", "relation": "uses", "object": "Cobalt Strike"},
            {"subject": "Violet Typhoon", "relation": "related_to", "object": "Emissary Panda"},
            {"subject": "Operation Example", "relation": "attributed_to", "object": "APT-31"},
        ]
        assert mm.constructor.store_causal_edges(triples, "source", backend=mm.store) == 3
        forward = mm.provenance_chain("actor", "Violet Typhoon")
        assert {(edge["from_entity"], edge["to_entity"]) for edge in forward} == {
            ("intrusion_set:zirconium", "tool:cobalt-strike"),
            ("actor:zirconium", "actor:threat-group-3390"),
        }
        backward = mm.provenance_chain("actor", "Violet Typhoon", direction="backward")
        assert [edge["to_entity"] for edge in backward] == ["intrusion_set:zirconium"]
        assert all(edge["note_id"] == "source" for edge in forward + backward)
