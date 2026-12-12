# ruff: noqa: S101
"""Spec 005 eligibility, source selection and deferred vector indexing."""

from unittest.mock import Mock, call

import pytest

from zettelforge import MemoryManager, config
from zettelforge.cti_vocabulary import technique_name
from zettelforge.memory_defense import _leave_one_out_jsd, _lexical_jsd


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
    monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "mock")
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
    monkeypatch.setenv("ZETTELFORGE_RERANK_ENABLED", "false")
    monkeypatch.setattr(config, "_config", None)
    mm = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "vectors"))
    monkeypatch.setattr(mm, "_refresh_vector", Mock())
    try:
        yield mm
    finally:
        mm.flush()
        mm.store.close()


@pytest.fixture
def mixed(manager):
    stale, replaced, restricted, other, current = [
        manager.remember(
            f"APT28 bulletin {label}",
            domain="general" if label == "other" else "cti",
            source_ref=label,
            tlp="RED" if label == "restricted" else "GREEN",
        )[0]
        for label in ("archived", "replaced", "restricted", "other", "current")
    ]
    stale.metadata.persistence_semantics = "intelligence"
    stale.metadata.ttl_anchor = stale.created_at = stale.updated_at = "2020-01-01"
    manager.store.write_note(stale)
    assert manager.mark_note_superseded(replaced.id, current.id)
    current = manager.store.get_note_by_id(current.id)
    current.links.related = [n.id for n in (stale, replaced, restricted, other)]
    manager.store.write_note(current)
    return stale, replaced, restricted, other, current


def test_lance_refills_until_an_eligible_row_and_filters_links(manager, mixed, monkeypatch):
    # Use deterministic distances and rank the eligible note after all exclusions.
    rows = [{"id": "removed", "content": "", "_distance": 0.0}]
    rows.extend({"id": n.id, "content": n.content.raw, "_distance": 0.1} for n in mixed)
    db = Mock()
    search = db.open_table.return_value.search.return_value
    query = search.distance_type.return_value.select.return_value
    query.limit.side_effect = lambda depth: Mock(to_list=lambda: rows[:depth])
    monkeypatch.setattr(manager._lance_store, "_lancedb", db)
    retriever = manager.retriever
    lookup = Mock(wraps=retriever._note_lookup)
    monkeypatch.setattr(retriever, "_note_lookup", lookup)
    monkeypatch.setattr(retriever, "_retrieve_via_memory", Mock(side_effect=AssertionError))
    hits = retriever.retrieve("bulletin", domain="cti", k=1, max_tlp="GREEN", include_links=False)
    assert [note.id for note in hits] == [mixed[-1].id]
    assert query.limit.call_args_list == [call(2), call(4), call(8)]
    assert lookup.call_args_list == [call(row["id"]) for row in rows]
    context = manager.get_context("bulletin", domain="cti", k=5, max_tlp="GREEN")
    assert mixed[-1].id in context
    for excluded in mixed[:-1]:
        assert excluded.content.raw not in context
        assert excluded.id not in context


@pytest.mark.parametrize("path", ["memory", "entity", "legacy", "lexical", "recall"])
def test_excluded_hits_do_not_consume_budget_or_leak_through_history(
    manager, mixed, monkeypatch, path
):
    stale, replaced, _, _, current = mixed
    if path == "legacy":
        monkeypatch.setattr(manager.store, "get_note_ids_for_entity", lambda *args: [])
        monkeypatch.setattr(
            manager.indexer, "get_note_ids", lambda *args: ["deleted", *(n.id for n in mixed)]
        )
    if path == "recall":
        # Ordinary recall must remain scoped when embeddings are unavailable.
        monkeypatch.setattr("zettelforge.vector_retriever.get_embedding", lambda query: [])

    def read(**kwargs):
        kwargs.update(domain="cti", max_tlp="GREEN")
        if path == "memory":
            hits = manager.retriever.retrieve("bulletin", use_lancedb=False, **kwargs)
        elif path in ("entity", "legacy"):
            hits = manager.recall_entity("actor", "APT28", **kwargs)
        elif path == "lexical":
            hits = manager._lexical_fallback("bulletin", **kwargs)
        else:
            hits = manager.recall("APT28 bulletin", **kwargs)
        return {n.id for n in hits}

    assert read(k=1) == {current.id}
    assert read(k=10, include_expired=True) == {stale.id, current.id}
    assert manager.store.get_note_by_id(stale.id).is_expired()
    assert read(k=10, exclude_superseded=False) == {replaced.id, current.id}
    assert read(k=10, include_expired=True, exclude_superseded=False) == {
        stale.id,
        replaced.id,
        current.id,
    }


def test_exact_id_survives_expansion_and_reranking(manager, monkeypatch):
    title = technique_name("T1059")
    literal, _ = manager.remember("Archive T1059.", domain="cti")
    by_name, _ = manager.remember("Archive. " * 100 + f"Reference for {title}.", domain="cti")
    manager.remember("T1059.001", domain="cti")
    vector = Mock(return_value=[])
    monkeypatch.setattr(manager.retriever, "retrieve", vector)
    reranker = Mock()
    reranker.rerank.side_effect = lambda query, docs: [int(title in doc) for doc in docs]
    monkeypatch.setattr("zettelforge.memory_manager._get_reranker", lambda: reranker)
    config.get_config().retrieval.rerank_enabled = True
    hits = manager.recall("t1059", domain="cti", k=3)
    assert vector.call_args.kwargs["query"] == title
    query, docs = reranker.rerank.call_args.args
    assert query == title
    assert any(title in doc for doc in docs)
    assert all(len(doc) <= config.get_config().retrieval.rerank_doc_chars for doc in docs)
    assert [note.id for note in hits] == [literal.id, by_name.id]
    assert manager._lexical_fallback("T1059", domain="cti", k=1)[0].id == literal.id
    manager.recall("T1059", domain="general", k=1)
    assert vector.call_args.kwargs["query"] == "T1059"


def test_recheck_markings_changed_during_reranking(manager, monkeypatch):
    first, second = [
        manager.remember(f"Weather report {label}.", tlp="CLEAR")[0]
        for label in ("morning", "evening")
    ]

    def reclassify(query, docs):
        first.metadata.tlp = "TLP:RED"
        manager.store.rewrite_note(first)
        return [1.0] * len(docs)

    monkeypatch.setattr(manager.retriever, "retrieve", Mock(return_value=[]))
    reranker = Mock()
    reranker.rerank.side_effect = reclassify
    monkeypatch.setattr("zettelforge.memory_manager._get_reranker", lambda: reranker)
    config.get_config().retrieval.rerank_enabled = True
    hits = manager.recall("weather report", max_tlp="CLEAR")
    reranker.rerank.assert_called_once()
    assert [note.id for note in hits] == [second.id]
    assert manager.store.get_note_by_id(first.id).metadata.tlp == "TLP:RED"


def test_one_passage_per_report_before_backfill(manager, monkeypatch):
    notes = [
        manager.remember(text, domain="cti", source_ref=ref)[0]
        for text, ref in [
            ("T1059.", "first#c0"),
            ("T1059.", "first#c1"),
            (f"Longer independent source mentioning {technique_name('T1059')}.", "second#c0"),
        ]
    ]
    monkeypatch.setattr(manager.retriever, "retrieve", Mock(return_value=[]))
    hits = manager.recall("T1059", domain="cti", k=2)
    assert {n.content.source_ref.split("#")[0] for n in hits} == {"first", "second"}
    fallback = manager._lexical_fallback("T1059", domain="cti", k=2)
    assert {n.content.source_ref.split("#")[0] for n in fallback} == {"first", "second"}
    assert {n.id for n in manager.recall("T1059", domain="cti", k=3)} == {n.id for n in notes}


def test_flush_committed_chunks_even_when_a_later_write_fails(manager, monkeypatch):
    batch = Mock()
    monkeypatch.setattr(manager._lance_store, "index_chunks", batch)
    enforce = manager.governance.enforce

    def reject_last(operation, text):
        if text.startswith("Third"):
            raise ValueError("blocked passage")
        return enforce(operation, text)

    monkeypatch.setattr(manager.governance, "enforce", reject_last)
    with pytest.raises(ValueError, match="blocked passage"):
        manager.remember_chunked(
            "First sentence. Second sentence. Third sentence.",
            source_ref="report",
            chunk_size=16,
            tlp="GREEN",
        )
    batch.assert_called_once()
    accepted = batch.call_args.args[0]
    assert [n.content.source_ref for n in accepted] == ["report#c0", "report#c1"]
    assert all(n.metadata.tlp == "TLP:GREEN" for n in accepted)
    assert {n.id for n in accepted} == {n.id for n in manager.store.iterate_notes()}
    manager._refresh_vector.assert_not_called()
    ordinary, _ = manager.remember("Ordinary write after the error.")
    manager._refresh_vector.assert_called_once_with(ordinary)


def test_chunk_batches_are_bounded_and_preserve_source_order(manager, monkeypatch):
    batch = Mock()
    monkeypatch.setattr(manager._lance_store, "index_chunks", batch)
    report = " ".join(f"Passage number {i}." for i in range(34))
    notes = manager.remember_chunked(report, source_ref="doc", chunk_size=18)
    groups = [args.args[0] for args in batch.call_args_list]
    assert [len(group) for group in groups] == [32, 2]
    assert [n.id for group in groups for n in group] == [n.id for n in notes]
    assert [n.content.source_ref for n in notes] == [f"doc#c{i}" for i in range(34)]


def test_batch_upserts_and_retries_each_committed_id(manager, monkeypatch):
    store = manager._lance_store
    db = Mock()
    db.list_tables.return_value = {"tables": ["notes_general"]}
    monkeypatch.setattr(store, "_lancedb", db)
    monkeypatch.setattr(store, "_ensure_lance_maintenance_started", Mock())
    monkeypatch.setattr(store, "_index_in_lance", Mock())
    merge = db.open_table.return_value.merge_insert
    match = merge.return_value.when_matched_update_all.return_value
    execute = match.when_not_matched_insert_all.return_value.execute
    notes = manager.remember_chunked(
        "First sentence. Second sentence. Third sentence.", source_ref="doc", chunk_size=16
    )
    merge.assert_called_once_with("id")
    execute.assert_called_once()
    assert [row["id"] for row in execute.call_args.args[0]] == [n.id for n in notes]
    store._index_in_lance.assert_not_called()
    execute.side_effect = OSError("simulated transient write conflict")
    store.index_chunks(notes)
    assert store._index_in_lance.call_args_list == [call(note) for note in notes]


@pytest.mark.parametrize(
    "texts",
    [[], [""], ["one"], ["", "a", " "], ["repeat", "repeat"], ["abc", "aba", "東京", "", "abc"]],
)
def test_sparse_divergence_matches_individual_reference_scores(texts):
    expected = [_lexical_jsd(text, texts[:i] + texts[i + 1 :], 2) for i, text in enumerate(texts)]
    assert _leave_one_out_jsd(texts, 2) == pytest.approx(expected, abs=1e-12)


def test_single_result_reranks_eligible_head_before_truncation(manager, monkeypatch):
    notes = [
        manager.remember(f"Calendar {word}", source_ref=word)[0]
        for word in ("morning", "evening", "midday")
    ]
    monkeypatch.setattr(manager.retriever, "retrieve", Mock(return_value=[]))
    monkeypatch.setattr(
        manager.store,
        "search_lexical",
        Mock(return_value=[(n, 3 - i) for i, n in enumerate(notes)]),
    )
    cfg = config.get_config().retrieval
    cfg.rerank_enabled = True
    cfg.rerank_max_candidates = 2
    model = Mock()
    model.rerank.return_value = [0.1, 0.9]
    monkeypatch.setattr("zettelforge.memory_manager._get_reranker", lambda: model)
    results = manager.recall("calendar", k=1)
    model.rerank.assert_called_once_with("calendar", ["Calendar morning", "Calendar evening"])
    assert [n.id for n in results] == [notes[1].id]
    assert [manager.store.get_note_by_id(n.id).metadata.access_count for n in notes] == [0, 1, 0]
