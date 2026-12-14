"""Exercise the public VectorMemory API against a local LanceDB table."""

from pathlib import Path

import pytest

from zettelforge.vector_memory import VectorMemory


@pytest.fixture
def memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> VectorMemory:
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    store = VectorMemory(tmp_path / "vectors")
    store.add("First note", session_key="a", source="manual", chunk=False)
    store.add("Second note", session_key="a", source="manual", chunk=False)
    store.add("Another session", session_key="b", source="import", chunk=False)
    return store


def test_recent_filters_before_taking_newest(memory: VectorMemory) -> None:
    assert [row["text"] for row in memory.get_recent("a", limit=1)] == ["Second note"]


def test_count_includes_all_sessions(memory: VectorMemory) -> None:
    assert memory.count() == 3


def test_stats_group_rows_by_source(memory: VectorMemory) -> None:
    stats = memory.stats()
    assert stats["total_entries"] == 3
    assert stats["by_source"] == {"manual": 2, "import": 1}


def test_reopen_preserves_entries(memory: VectorMemory) -> None:
    reopened = VectorMemory(memory.db_path)
    reopened.init()
    assert reopened.count() == 3
