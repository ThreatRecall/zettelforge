# ruff: noqa: S101
"""Vector scores compare actor identities while preserving raw semantic mentions."""

from pathlib import Path
from unittest.mock import Mock, call

import pytest

from zettelforge.note_constructor import NoteConstructor
from zettelforge.vector_retriever import VectorRetriever


@pytest.fixture
def retriever(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> VectorRetriever:
    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    monkeypatch.setattr("zettelforge.config._config", None)
    instance = VectorRetriever(memory_store=Mock())
    instance.resolver._typedb_available = False
    return instance


@pytest.mark.parametrize(
    ("query", "stored", "other"),
    [
        ("Violet Typhoon", "ZIRCONIUM", "Naikon"),
        ("APT-31 and ZIRCONIUM", "Violet Typhoon and APT31", "APT30"),
        ("APT27", "Emissary Panda", "APT31"),
        ("Gingham Typhoon", "Leviathan", "Silk Typhoon"),
        ("Silk Typhoon", "HAFNIUM", "APT40"),
        ("Naikon", "Naikon", "APT30"),
    ],
)
def test_actor_boost_once_per_identity(
    retriever: VectorRetriever, query: str, stored: str, other: str
) -> None:
    constructor = NoteConstructor()
    match = constructor.construct(stored)
    unrelated = constructor.construct(other)
    # Equal vectors isolate the entity multiplier from similarity.
    unrelated.embedding.vector = match.embedding.vector
    notes = [unrelated, match]
    retriever._note_iterator = lambda: iter(notes)
    scored = retriever._apply_entity_boost_scored([(n, 1.0) for n in notes], query)
    memory = retriever._retrieve_via_memory(
        query, None, 2, False, match.embedding.vector, lambda _: True
    )
    for hits in (scored, memory):
        assert [note for note, _ in hits] == [match, unrelated]
        assert [score for _, score in hits] == pytest.approx([retriever.entity_boost, 1.0])
    assert retriever._apply_entity_boost(notes, query) == [match, unrelated]


def test_candidate_aliases_stay_local(
    retriever: VectorRetriever, monkeypatch: pytest.MonkeyPatch
) -> None:
    lookup = Mock(return_value=None)
    monkeypatch.setattr(retriever.resolver, "_try_typedb_resolve", lookup)
    note = NoteConstructor().construct("Violet Typhoon and Cobalt Strike.")
    results = retriever._apply_entity_boost_scored([(note, 1.0)] * 3, "APT31")
    assert [score for _, score in results] == [retriever.entity_boost] * 3
    assert lookup.call_args_list == [call("intrusion_set", "apt31")]


def test_candidate_keeps_the_typedb_query_key(
    retriever: VectorRetriever, monkeypatch: pytest.MonkeyPatch
) -> None:
    lookup = Mock(return_value="apt31")
    monkeypatch.setattr(retriever.resolver, "_try_typedb_resolve", lookup)
    constructor = NoteConstructor()
    notes = [constructor.construct(text) for text in ("APT31", "APT-31", "Violet Typhoon", "APT30")]
    scores = retriever._apply_entity_boost_scored([(n, 1.0) for n in notes], "Violet Typhoon")
    assert [score for _, score in scores] == [retriever.entity_boost] * 3 + [1.0]
    assert lookup.call_args_list == [call("actor", "violet typhoon")]


@pytest.mark.parametrize(
    ("query", "stored"),
    [
        ("Mustang Panda", "Mustang Panda"),
        ("Volt Typhoon", "VOLT TYPHOON"),
        ("Violet Typhoon", "Violet Typhoon"),
        ("APT31 and Violet Typhoon", "APT31 and Violet-Typhoon"),
    ],
)
def test_exact_actor_match_once_per_group(
    retriever: VectorRetriever, query: str, stored: str
) -> None:
    retriever.exact_match_boost = 1.5
    note = NoteConstructor().construct(stored)
    boosted = retriever._apply_entity_boost_scored([(note, 1.0)], query)
    assert boosted[0][1] == retriever.entity_boost * retriever.exact_match_boost


def test_exact_actor_match_requires_the_full_query_name(retriever: VectorRetriever) -> None:
    retriever.exact_match_boost = 1.5
    unrelated = NoteConstructor().construct("APT30")
    assert retriever._entity_multiplier("APT3")(unrelated) == 1.0
    same_actor = NoteConstructor().construct("ZIRCONIUM")
    assert retriever._entity_multiplier("Violet Typhoon")(same_actor) == retriever.entity_boost
