"""Unit tests for AliasResolver TypeQL escaping and local alias resolution (Spec 002 FR-011)."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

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


def test_try_typedb_resolve_escapes_untrusted_entity_value(monkeypatch, tmp_path: Path) -> None:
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


def test_chinese_apt40_aliases_resolve_case_insensitively(tmp_path: Path) -> None:
    resolver = AliasResolver(alias_file=str(tmp_path / "missing.json"))
    resolver._typedb_available = False

    assert resolver.resolve("actor", "Hafnium") == "apt40"
    assert resolver.resolve("actor", "HAFNIUM") == "apt40"
    assert resolver.resolve("actor", "TEMP.Periscope") == "apt40"
    assert resolver.resolve("actor", "Leviathan") == "apt40"
    assert resolver.resolve("actor", "Gingham Typhoon") == "apt40"


def test_chinese_apt41_and_apt10_aliases(tmp_path: Path) -> None:
    resolver = AliasResolver(alias_file=str(tmp_path / "missing.json"))
    resolver._typedb_available = False

    for alias in ("Double Dragon", "double-dragon", "Wicked Panda", "Barium"):
        assert resolver.resolve("actor", alias) == "apt41"
    for alias in ("Stone Panda", "menuPass", "Red Apollo", "RED-APOLLO"):
        assert resolver.resolve("actor", alias) == "apt10"


def test_chinese_apt27_aliases(tmp_path: Path) -> None:
    resolver = AliasResolver(alias_file=str(tmp_path / "missing.json"))
    resolver._typedb_available = False

    for alias in ("Emissary Panda", "LuckyMouse", "Lucky Mouse", "Iron Tiger", "Threat Group-3390"):
        assert resolver.resolve("actor", alias) == "apt27"


def test_mustang_panda_and_additional_chinese_apt_aliases(tmp_path: Path) -> None:
    resolver = AliasResolver(alias_file=str(tmp_path / "missing.json"))
    resolver._typedb_available = False

    for alias in ("BRONZE PRESIDENT", "RedDelta", "Red Delta", "TA416", "Earth Preta"):
        assert resolver.resolve("actor", alias) == "mustang panda"

    assert resolver.resolve("actor", "Gothic Panda") == "apt3"
    assert resolver.resolve("actor", "Deputy Dog") == "apt17"
    assert resolver.resolve("actor", "Naikon") == "naikon"
    assert resolver.resolve("actor", "Zirconium") == "apt31"


def test_recall_actor_preserves_pre_upgrade_historical_keys(tmp_path: Path, monkeypatch) -> None:
    from zettelforge import MemoryManager
    from zettelforge.config import reload_config

    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
    monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
    reload_config()
    mm = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "vectors"))
    try:
        note, _ = mm.remember("Historical Threat Group-3390 activity.", domain="cti")
        # Simulate an index row persisted before Threat Group-3390 -> apt27 mapping
        with mm.store.write_transaction():
            mm.store.add_entity_mapping("actor", "threat-group-3390", note.id)
        assert any(n.id == note.id for n in mm.recall_actor("Emissary Panda"))
    finally:
        mm.store.close()
        reload_config()


def test_chinese_apt_hardcoded_fallback_without_bundled_json(monkeypatch, tmp_path: Path) -> None:
    import zettelforge.alias_resolver as alias_mod

    monkeypatch.setattr(alias_mod, "_bundled_aliases", lambda: {})
    resolver = AliasResolver(alias_file=str(tmp_path / "missing.json"))
    resolver._typedb_available = False

    assert resolver.resolve("actor", "Hafnium") == "apt40"
    assert resolver.resolve("actor", "Emissary Panda") == "apt27"
    assert resolver.resolve("actor", "Red Apollo") == "apt10"
    assert resolver.resolve("actor", "Double Dragon") == "apt41"
    assert resolver.resolve("actor", "TA416") == "mustang panda"
