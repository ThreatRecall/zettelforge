"""Regular writes, alias lookup and evidence-preserving graph reads."""

import pytest

from zettelforge import MemoryManager
from zettelforge.alias_resolver import AliasResolver
from zettelforge.config import reload_config
from zettelforge.entity_indexer import EntityExtractor
from zettelforge.knowledge_graph import KnowledgeGraph


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
    monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
    monkeypatch.setattr("zettelforge.knowledge_graph._kg_instance", KnowledgeGraph(str(tmp_path)))
    reload_config()
    mm = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "vectors"))
    try:
        yield mm
    finally:
        mm.store.close()
        reload_config()


def test_bundled_names_are_recognized_as_complete_terms(tmp_path):
    resolver = AliasResolver(tmp_path / "no-override.json")
    resolver._typedb_available = False
    extractor = EntityExtractor()
    historical = {"apt27": "threat-group-3390", "apt31": "zirconium", "apt40": "leviathan"}
    for bucket, entries in resolver.aliases.items():
        types = ("actor", "intrusion_set") if bucket == "actor" else (bucket,)
        for alias, canonical in entries.items():
            for name in (alias, canonical):
                entities = extractor.extract_regex(f"Analyst reference ({name.upper()}).")
                matches = {
                    resolver.resolve_for_index(kind, term)
                    for kind in types
                    for term in entities[kind]
                }
                assert historical.get(canonical, canonical.replace(" ", "-")) in matches, name

    entities = extractor.extract_regex("nonsofacy and fancy bearers, psexecXpy")
    assert not entities["actor"] and not entities["intrusion_set"] and not entities["tool"]


@pytest.mark.parametrize(
    ("stored", "lookup"),
    [
        ("Fancy Bear", "APT28"),
        ("APT28", "Fancy Bear"),
        ("STRONTIUM", "Sofacy"),
        ("APT-28", "Fancy Bear"),
    ],
)
def test_actor_and_graph_recall_without_llm(manager, stored, lookup):
    note, _ = manager.remember(f"Source mentions {stored}.", domain="cti", evolve=False)
    assert [n.id for n in manager.recall_actor(lookup)] == [note.id]
    assert [n.id for n in manager.recall_entity("threat_actor", lookup)] == [note.id]
    paths = manager.traverse_graph("actor", lookup, max_depth=1)
    assert {p[0]["note_id"] for p in paths} == {note.id}
    assert paths[0][0]["to_value"] == note.id


@pytest.mark.parametrize(
    ("first", "first_query", "second", "second_query"),
    [
        ("HAFNIUM", "Silk Typhoon", "Gingham Typhoon", "APT40"),
        ("Naikon", "NAIKON", "APT30", "APT-30"),
        ("Winnti Group", "Winnti Group", "Wicked Panda", "APT41"),
    ],
)
def test_distinct_groups_do_not_share_notes_or_claims(
    manager: MemoryManager, first: str, first_query: str, second: str, second_query: str
) -> None:
    left, _ = manager.remember(f"{first} used Cobalt Strike.", domain="cti", evolve=False)
    right, _ = manager.remember(f"{second} used Mimikatz.", domain="cti", evolve=False)

    for query, note, tool in (
        (first_query, left, "cobalt-strike"),
        (second_query, right, "mimikatz"),
    ):
        assert [n.id for n in manager.recall_actor(query)] == [note.id]
        claims = manager.get_entity_relationships("actor", query)
        uses = [e for e in claims if e["relationship"] == "USES"]
        assert [(e["note_id"], e["node"]["entity_value"]) for e in uses] == [(note.id, tool)]


def test_co_mentions_are_distinct_from_assertions(manager):
    note, _ = manager.remember(
        "The report rules out CS Beacon for Fancy Bear.", domain="cti", evolve=False
    )
    links = manager.get_entity_relationships("intrusion_set", "APT28")
    assert {edge["relationship"] for edge in links} == {"MENTIONED_IN", "CO_MENTIONED_WITH"}
    assert all(edge["note_id"] == note.id for edge in links)
    assert [n.id for n in manager.recall_tool("Cobalt Strike")] == [note.id]
    manager.ingest_relationship(
        "actor", "Sofacy", "tool", "CS Beacon", "USES_TOOL", {"note_id": "verified"}
    )
    links = manager.get_entity_relationships("actor", "Fancy Bear")
    asserted = [edge for edge in links if edge["relationship"] == "USES_TOOL"]
    assert len(asserted) == 1 and asserted[0]["note_id"] == "verified"
    assert asserted[0]["edge_type"] == "asserted"


def test_ambiguous_subjects_only_link_to_the_source(manager):
    note, _ = manager.remember(
        "A comparison of APT28 and APT29 mentions Cobalt Strike and Mimikatz.", domain="cti"
    )
    for actor in ("APT28", "APT29"):
        steps = manager.get_entity_relationships("actor", actor)
        assert [(s["relationship"], s["note_id"]) for s in steps] == [("MENTIONED_IN", note.id)]


def test_causal_evidence_preserves_source_ids_and_time_window(manager):
    observed = "2025-04-01T00:00:00Z"
    end = "2025-05-01T00:00:00Z"
    for source in ("source-a", "source-b"):
        manager.ingest_relationship(
            "intrusion_set",
            "apt28",
            "campaign",
            "case-1",
            "enabled",
            {"edge_type": "causal", "note_id": source, "valid_from": observed, "valid_until": end},
        )
    assert manager.provenance_chain("actor", "Sofacy", at_time="2025-03-01T00:00:00Z") == []
    assert manager.traverse_graph("actor", "Sofacy", at_time="2025-06-01T00:00:00Z") == []
    for steps in (
        manager.provenance_chain("actor", "Sofacy", at_time=observed),
        manager.provenance_chain("campaign", "case-1", direction="backward", at_time=observed),
        [path[0] for path in manager.traverse_graph("actor", "Sofacy", at_time=observed)],
    ):
        assert {step["note_id"] for step in steps} == {"source-a", "source-b"}
        assert all(step["edge_properties"]["valid_until"] == end for step in steps)
