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
