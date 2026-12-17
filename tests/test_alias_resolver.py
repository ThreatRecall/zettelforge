"""Unit tests for AliasResolver TypeQL escaping and local alias resolution (Spec 002 FR-011)."""

from __future__ import annotations

import json
import sys
import types
from collections.abc import Iterator
from pathlib import Path

import pytest

import zettelforge.alias_resolver as alias_mod
from zettelforge.alias_resolver import AliasResolver, _escape_typeql_string


def test_escape_typeql_string_escapes_quotes_backslashes_and_controls() -> None:
    assert _escape_typeql_string('apt28" ; delete $x; #') == 'apt28\\" ; delete $x; #'
    assert _escape_typeql_string(r'foo\bar"baz') == r"foo\\bar\"baz"
    assert _escape_typeql_string("line1\nline2\x00\r\t") == "line1line2"


def test_local_alias_resolution_and_custom_json(tmp_path: Path) -> None:
    alias_file = tmp_path / "entity_aliases.json"
    alias_file.write_text(
        json.dumps({"actor": {"midnight blizzard": "apt29"}, "tool": {"cs": "cobalt strike"}})
    )
    resolver = AliasResolver(alias_file=str(alias_file))
    resolver._typedb_available = False

    assert resolver.resolve("actor", "Fancy Bear") == "apt28"
    assert resolver.resolve("actor", "Fancy-Bear") == "apt28"
    assert resolver.resolve("actor", "Midnight Blizzard") == "apt29"
    assert resolver.resolve("tool", "cs") == "cobalt strike"
    assert resolver.resolve("actor", "UnknownGroup") == "unknowngroup"


def test_actor_index_preserves_operator_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alias_file = tmp_path / "entity_aliases.json"
    aliases = {
        "violet-typhoon": "custom spelling",
        "zirconium": "custom title",
        "case actor": "apt31",
        "mustang panda": "custom group",
    }
    alias_file.write_text(json.dumps({"actor": aliases}))
    resolver = AliasResolver(alias_file)
    resolver._typedb_available = False
    assert resolver.resolve_for_index("actor", "violet-typhoon") == "custom-spelling"
    assert resolver.resolve_for_index("actor", "APT31") == "custom-title"
    assert resolver.resolve_for_index("actor", "Case Actor") == "apt31"
    assert resolver.resolve_for_index("actor", "BRONZE PRESIDENT") == "custom-group"

    monkeypatch.setattr(resolver, "_try_typedb_resolve", lambda *args: "apt40")
    assert resolver.resolve_for_index("actor", "Case Actor") == "apt40"
    assert resolver.resolve_for_index("actor", "Case Actor", local_only=True) == "apt31"
    assert (
        resolver.resolve_for_index("actor", "Violet-Typhoon", local_only=True) == "custom-spelling"
    )


def test_title_overrides_preserve_existing_direct_mappings(tmp_path: Path) -> None:
    path = tmp_path / "aliases.json"
    path.write_text(
        json.dumps(
            {
                "actor": {"apt28": "custom", "menupass": "internal"},
                "tool": {"emotet": "other"},
            }
        )
    )
    resolver = AliasResolver(path)
    resolver._typedb_available = False
    assert resolver.resolve_for_index("actor", "Fancy Bear") == "apt28"
    assert resolver.resolve_for_index("actor", "Stone Panda") == "apt10"
    assert resolver.resolve_for_index("actor", "Red Apollo") == "internal"
    assert resolver.resolve_for_index("tool", "Geodo") == "emotet"


def test_try_typedb_resolve_escapes_untrusted_entity_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    queries: list[str] = []

    class _FakeResolve:
        def resolve(self) -> list:
            return []

    class _FakeTx:
        def query(self, q: str) -> _FakeResolve:
            queries.append(q)
            return _FakeResolve()

        def close(self) -> None:
            pass

    class _FakeDriver:
        def transaction(self, db: str, tx_type: object) -> _FakeTx:
            return _FakeTx()

    class _FakeKG:
        database = "zettelforge"
        _driver = _FakeDriver()

    fake_typedb_mod = types.ModuleType("typedb")
    fake_driver_mod = types.ModuleType("typedb.driver")

    class _FakeTxType:
        READ = "READ"

    fake_driver_mod.TransactionType = _FakeTxType  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "typedb", fake_typedb_mod)
    monkeypatch.setitem(sys.modules, "typedb.driver", fake_driver_mod)

    import zettelforge.knowledge_graph as kg_mod

    monkeypatch.setattr(kg_mod, "get_knowledge_graph", lambda: _FakeKG())

    resolver = AliasResolver(alias_file=str(tmp_path / "missing.json"))
    resolver._try_typedb_resolve("actor", 'evil" ; match $x; "')

    assert len(queries) == 1
    assert r'has name "evil\" ; match $x; \""' in queries[0]


def test_bundled_actor_entries_do_not_depend_on_fallback() -> None:
    actors = alias_mod._bundled_aliases()["actor"]
    for alias in ("leviathan", "temp.periscope", "gingham typhoon"):
        assert actors[alias] == "apt40"
    assert actors["emissary panda"] == "apt27"
    assert actors["violet typhoon"] == "apt31"
    assert actors["bronze president"] == "mustang panda"
    for alias in ("hafnium", "silk typhoon", "naikon", "winnti"):
        assert alias not in actors


@pytest.fixture(params=["bundled", "fallback"])
def local_resolver(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[AliasResolver]:
    if request.param == "fallback":
        monkeypatch.setattr(alias_mod, "_bundled_aliases", lambda: {})
    # A title derived from the other table would mask missing fallback entries.
    alias_mod._persisted_titles.cache_clear()
    try:
        resolver = AliasResolver(tmp_path / "missing.json")
        resolver._typedb_available = False
        yield resolver
    finally:
        alias_mod._persisted_titles.cache_clear()


@pytest.mark.parametrize(
    ("canonical", "key", "aliases"),
    [
        (
            "hafnium",
            "hafnium",
            ("Hafnium", "HAFNIUM", "Silk Typhoon", "Operation Exchange Marauder"),
        ),
        ("apt40", "leviathan", ("APT40", "TEMP.Periscope", "Leviathan", "Gingham Typhoon")),
        ("naikon", "naikon", ("Naikon", "NAIKON")),
        ("apt30", "apt30", ("APT30",)),
        ("apt1", "apt1", ("Comment Crew", "Comment Panda", "PLA Unit 61398")),
        ("apt3", "apt3", ("Gothic Panda", "Buckeye")),
        ("apt10", "apt10", ("Stone Panda", "menuPass", "Red Apollo", "RED-APOLLO")),
        ("apt17", "apt17", ("Deputy Dog",)),
        (
            "apt27",
            "threat-group-3390",
            (
                "APT27",
                "Emissary Panda",
                "LuckyMouse",
                "Lucky Mouse",
                "Iron Tiger",
                "Threat Group-3390",
                "Linen Typhoon",
                "TG-3390",
            ),
        ),
        ("apt31", "zirconium", ("APT31", "Zirconium", "Judgment Panda", "Violet Typhoon")),
        (
            "apt41",
            "apt41",
            ("Double Dragon", "double-dragon", "Wicked Panda", "Barium", "Brass Typhoon"),
        ),
        ("winnti", "winnti", ("Winnti",)),
        ("winnti group", "winnti-group", ("Winnti Group",)),
        (
            "mustang panda",
            "mustang-panda",
            ("Mustang Panda", "BRONZE PRESIDENT", "RedDelta", "Red Delta", "TA416", "Earth Preta"),
        ),
    ],
)
def test_actor_aliases_and_stored_keys(
    local_resolver: AliasResolver, canonical: str, key: str, aliases: tuple[str, ...]
) -> None:
    for alias in aliases:
        assert local_resolver.resolve("actor", alias) == canonical
        assert local_resolver.resolve_for_index("actor", alias) == key
    if canonical.startswith("apt"):
        for spelling in ("APT-" + canonical[3:], "APT " + canonical[3:]):
            assert local_resolver.resolve_for_index("intrusion_set", spelling) == key
