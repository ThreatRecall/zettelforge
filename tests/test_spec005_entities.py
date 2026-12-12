# ruff: noqa: S101
"""Spec 005 offline vocabulary and source-claim regression tests."""

import json

import pytest

from zettelforge.alias_resolver import AliasResolver
from zettelforge.cti_vocabulary import is_technique_name, technique_name
from zettelforge.entity_indexer import EntityExtractor, explicit_relations


def test_asserted_relation_retains_eligibility_and_source_offsets(tmp_path, monkeypatch):
    from zettelforge import MemoryManager
    from zettelforge.config import reload_config

    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
    monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
    reload_config()
    mm = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "vectors"))
    try:
        text = "Report. Fancy Bear used CS Beacon."
        note, _ = mm.remember(text, domain="cti", source_ref="source1", tlp="GREEN")
        mm.remember(text, domain="general", source_ref="unrelated", tlp="CLEAR")

        def claims(ceiling):
            return [
                edge
                for edge in mm.get_entity_relationships("actor", "APT28", max_tlp=ceiling)
                if edge["relationship"] == "USES"
            ]

        assert not claims("CLEAR")
        (claim,) = claims("GREEN")
        assert claim["edge_type"] == "asserted"
        assert claim["note_id"] == note.id
        props = claim["edge_properties"]
        assert props["method"] == "explicit_text"
        assert text[props["evidence_start"] : props["evidence_end"]] == "Fancy Bear used CS Beacon"
    finally:
        mm.flush()
        mm.store.close()
        reload_config()


@pytest.fixture
def resolver(tmp_path):
    instance = AliasResolver(tmp_path / "absent.json")
    instance._typedb_available = False
    return instance


def test_technique_dictionary_whole_term_only():
    title = technique_name(" t1059 ")
    assert title and is_technique_name(title.upper())
    assert is_technique_name("  " + title + "   ")
    assert not is_technique_name(title + " example")
    assert technique_name("prefix T1059") is None
    assert technique_name("T1059.00") is None
    assert EntityExtractor().extract_regex("t1059.001 T1059.0023 prefixT1059")[
        "attack_pattern"
    ] == ["t1059.001"]


def test_software_and_group_mentions_preserve_identity(resolver):
    text = "BRONZE PRESIDENT and CrashOverride. NotBronze President and CrashOverridden."
    found = EntityExtractor().extract_regex(text)
    assert found["actor"] == ["bronze-president"]
    assert found["tool"] == ["crashoverride"]
    assert resolver.resolve_for_index("actor", "BRONZE PRESIDENT") == "mustang-panda"
    assert resolver.resolve_for_index("tool", "CrashOverride") == "industroyer"
    assert resolver.resolve_for_index("actor", "Sandworm Team") == "sandworm"
    assert resolver.resolve_for_index("actor", "Lazarus Group") == "lazarus"
    assert resolver.resolve_for_index("actor", "APT-10") == "apt10"
    assert resolver.resolve_for_index("actor", "MenuPass") == "apt10"


def test_ambiguous_words_and_user_override(tmp_path):
    text = "Play a game. Turn the Page. Ping the net, then expand the route."
    found = EntityExtractor().extract_regex(text)
    assert not found["actor"] and not found["tool"]
    path = tmp_path / "entity_aliases.json"
    path.write_text(json.dumps({"actor": {"bronze president": "custom team"}}))
    instance = AliasResolver(path)
    instance._typedb_available = False
    assert instance.resolve_for_index("actor", "bronze-president") == "custom-team"


def test_calendar_mentions_validate_dates_without_guessing():
    text = "In 2019, then 2024-02-29, March 4, 2024, 5 Apr 2024 and September 2024."
    assert EntityExtractor().extract_all(text)["temporal"] == [
        "2019",
        "2024-02-29",
        "march 4, 2024",
        "5 apr 2024",
        "september 2024",
    ]
    text = "Version 2024.3, CVE-2024-12345, 2023-02-29, April 31, 2024, in 2021-14-31."
    assert not EntityExtractor().extract_all(text)["temporal"]


@pytest.mark.parametrize(
    "line",
    [
        "APT28 and APT29 used Cobalt Strike.",
        "APT28 did not use Cobalt Strike.",
        "APT28 might have used Cobalt Strike.",
        "Possibly APT28 used Cobalt Strike.",
        "Unconfirmed examples, e.g. APT28 used Cobalt Strike.",
        "A disputed claim, i.e. APT28 targeted Paris.",
        "Hypothetical example, E. G. APT28 used Cobalt Strike.",
        "Unverified examples, e.g.\n\nAPT28 used Cobalt Strike.",
        "Examples only, cf. APT28 targeted Paris.",
        "APT28 uses Cobalt Strike?",
        "The claim that APT28 uses Cobalt Strike was disputed.",
        "Cobalt Strike uses APT28.",
        "APT28 mentions Cobalt Strike.",
        "APT28 uses the net.",
        "APT28 targeted a city.",
        "APT28 uses Cobalt Strike or another tool.",
        "APT28 and Cobalt Strike were mentioned together.",
    ],
)
def test_unasserted_or_ambiguous_statement(resolver, line):
    assert not list(explicit_relations(line, resolver))


def test_abbreviation_preserves_qualifier_and_next_claim_offsets(resolver):
    text = "Possibly, e.g. APT28 used Cobalt Strike.  Fancy Bear targeted Paris."
    (claim,) = explicit_relations(text, resolver)
    assert claim[4] == "TARGETS"
    assert text[claim[5] : claim[6]] == "Fancy Bear targeted Paris"


def test_direction_and_offset_reference_the_source(resolver):
    text = "Bulletin.  Fancy Bear used CS Beacon. Operation Spring was attributed to APT28."
    first, second = explicit_relations(text, resolver)
    assert first[:5] == ("intrusion_set", "apt28", "tool", "cobalt-strike", "USES")
    assert second[:5] == ("campaign", "operation-spring", "intrusion_set", "apt28", "ATTRIBUTED_TO")
    assert text[first[5] : first[6]] == "Fancy Bear used CS Beacon"
    assert text[second[5] : second[6]] == "Operation Spring was attributed to APT28"
    assert next(explicit_relations("APT28 targeted Paris", resolver))[:5] == (
        "intrusion_set",
        "apt28",
        "location",
        "paris",
        "TARGETS",
    )
