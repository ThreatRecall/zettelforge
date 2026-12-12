"""Spec 003 — markings across ingestion, model calls and derived memory."""

from unittest.mock import Mock

import pytest

from zettelforge import MemoryManager
from zettelforge.config import get_config
from zettelforge.governance_validator import TLPEgressViolationError, source_tlp
from zettelforge.memory_evolver import MemoryEvolver
from zettelforge.memory_manager import _EnrichmentJob
from zettelforge.memory_updater import MemoryUpdater, UpdateOperation
from zettelforge.note_schema import Metadata


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "mock")
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("ZETTELFORGE_CLOUD_MAX_TLP", "AMBER")
    monkeypatch.setattr(get_config().llm, "fallback", "")
    monkeypatch.setattr(get_config().enrichment, "enabled", False)
    mm = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "lance"))
    try:
        yield mm
    finally:
        mm.store.close()


def test_headers_and_explicit_markings_survive_chunks_and_extraction(manager, monkeypatch):
    report = "Pilot report\nPublished Monday\nTLP:AMBER\nFirst observation. Second observation."
    chunks = manager.remember_chunked(report, chunk_size=38, tlp="green")
    assert len(chunks) == 2
    assert {n.metadata.tlp for n in chunks} == {"TLP:AMBER"}

    monkeypatch.setattr(
        "zettelforge.llm_client.generate",
        lambda *a, **kw: '[{"fact":"Extracted observation","importance":8}]',
    )
    monkeypatch.setattr(MemoryUpdater, "find_similar", lambda *a, **kw: [])
    facts = manager.remember_report(report, source_url="fixture", chunk_size=38)
    assert len(facts) == 2
    for note, status in facts:
        assert status == "added"
        stored = manager.store.get_note_by_id(note.id)
        assert stored.metadata.tlp == "TLP:AMBER"
        assert stored.metadata.importance == 8
        assert stored.content.source_ref.startswith("fixture:chunk:")

    fact, _ = manager.remember("Summary", evolve=True, metadata=Metadata(tlp="RED"))
    assert fact.metadata.tlp == "TLP:RED"
    assert source_tlp("TLP:UNKNOWN", "CLEAR") == "TLP:RED"
    assert source_tlp("Summary", "TLP:") == "TLP:RED"
    assert source_tlp("TLP:WHITE", "amber+strict") == "TLP:AMBER+STRICT"
    assert source_tlp("Plain unmarked content") == ""


@pytest.mark.parametrize("primary,fallback", [("litellm", ""), ("mock", "litellm")])
def test_guard_precedes_extraction_enrichment_and_evolution(
    manager, monkeypatch, primary, fallback
):
    public, _ = manager.remember("Meeting schedule", domain="cti", tlp="GREEN")
    restricted, _ = manager.remember("Confidential update", domain="cti", tlp="RED")
    monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", primary)
    monkeypatch.setattr(get_config().llm, "fallback", fallback)
    provider = Mock()
    monkeypatch.setattr("zettelforge.llm_client.generate", provider)
    monkeypatch.setattr("zettelforge.memory_evolver.generate", provider)
    with pytest.raises(TLPEgressViolationError):
        manager.remember_report("Quarterly report\nTLP:AMBER+STRICT\nNew schedule")
    with pytest.raises(TLPEgressViolationError):
        manager.remember("New schedule", evolve=True, tlp="unknown")
    with pytest.raises(TLPEgressViolationError):
        MemoryUpdater(manager).decide("New schedule", [restricted])
    with pytest.raises(TLPEgressViolationError):
        MemoryEvolver(manager).evaluate_evolution(public, restricted)
    with pytest.raises(TLPEgressViolationError):
        MemoryEvolver(manager).find_evolution_candidates(restricted)
    for run_job in (manager._run_enrichment, manager._run_llm_ner, manager._run_evolution):
        job = _EnrichmentJob(note_id=restricted.id, domain="cti", content_len=300)
        run_job(job)
        assert job.ledger_error_code
    provider.assert_not_called()


def test_remote_model_guard_and_operator_ceiling(manager, monkeypatch):
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("AMEM_EMBEDDING_URL", "https://embedding.example.invalid")
    remote = Mock()
    monkeypatch.setattr("zettelforge.note_constructor.get_embedding", remote)
    with pytest.raises(TLPEgressViolationError):
        manager.remember("Confidential update", tlp="RED")
    remote.assert_not_called()
    monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("ZETTELFORGE_LLM_URL", "https://llm.example.invalid")
    model = Mock(return_value="[]")
    monkeypatch.setattr("zettelforge.llm_client.generate", model)
    with pytest.raises(TLPEgressViolationError):
        manager.remember_with_extraction("Confidential update", tlp="RED")
    model.assert_not_called()
    monkeypatch.setenv("ZETTELFORGE_CLOUD_MAX_TLP", "RED")
    assert manager.remember_with_extraction("Confidential update", tlp="RED") == []
    model.assert_called_once()


def test_age_and_relevance_do_not_identify_a_replacement(manager, monkeypatch):
    first, _ = manager.remember("Initial notice", domain="cti")
    second, _ = manager.remember("Later notice", domain="cti", tlp="RED")
    updater = MemoryUpdater(manager)
    model = Mock(return_value='{"operation":"UPDATE"}')
    monkeypatch.setattr("zettelforge.llm_client.generate", model)
    assert updater.decide_with_target("Revision", [first, second]) == (UpdateOperation.ADD, None)
    model.return_value = '{"operation":"UPDATE","target_id":"' + second.id + '"}'
    op, target = updater.decide_with_target("Revision", [first, second])
    assert target == second
    revised, status = updater.apply(op, "Revision", 7, "fixture", [target], tlp="green")
    assert status == "updated"
    assert revised.metadata.tlp == "TLP:RED"
    assert manager.store.get_note_by_id(first.id).links.superseded_by is None
    assert manager.store.get_note_by_id(second.id).links.superseded_by == revised.id


def test_evolution_and_rollback_preserve_high_water_mark(manager, monkeypatch):
    prior, _ = manager.remember("Draft", tlp="GREEN")
    source, _ = manager.remember("Amendment", tlp="RED")
    refresh = Mock(wraps=manager._refresh_vector)
    monkeypatch.setattr(manager, "_refresh_vector", refresh)
    evolver = MemoryEvolver(manager)
    updated = evolver.apply_evolution(prior, "Revised schedule", source.id)
    assert manager.store.get_note_by_id(prior.id).metadata.tlp == "TLP:RED"
    assert evolver.rollback(updated)
    assert manager.store.get_note_by_id(prior.id).metadata.tlp == "TLP:RED"
    assert refresh.call_count == 2


def test_stale_evolution_cannot_undo_a_concurrent_marking_change(manager, monkeypatch):
    prior, _ = manager.remember("Draft", tlp="GREEN")
    source, _ = manager.remember("Amendment", tlp="GREEN")

    def change_marking(_text):
        current = manager.store.get_note_by_id(prior.id)
        current.metadata.tlp = "TLP:RED"
        manager.store.rewrite_note(current)
        return []

    monkeypatch.setattr("zettelforge.memory_evolver.get_embedding", change_marking)
    with pytest.raises(ValueError, match="no longer current"):
        MemoryEvolver(manager).apply_evolution(prior, "New draft", source.id)
    stored = manager.store.get_note_by_id(prior.id)
    assert stored.metadata.tlp == "TLP:RED"
    assert stored.content.raw == "Draft"


def test_failed_graph_write_rolls_back_note_and_entity_index(manager, monkeypatch):
    monkeypatch.setattr(manager, "_update_knowledge_graph", Mock(side_effect=RuntimeError("write")))
    with pytest.raises(RuntimeError, match="write"):
        manager.remember("APT28 shared observation")
    assert manager.store.count_notes() == 0
    assert not manager.store.get_note_ids_for_entity("intrusion_set", "apt28")
    assert not manager.store.search_lexical("observation")


def test_synthesis_protects_the_query_without_any_retrieved_notes(monkeypatch):
    from zettelforge.synthesis_generator import SynthesisGenerator

    generator = SynthesisGenerator()
    model = Mock(return_value={"answer": "No evidence"})
    monkeypatch.setattr(generator, "_generate_synthesis", model)
    monkeypatch.setattr(get_config().llm, "fallback", "")
    monkeypatch.setenv("ZETTELFORGE_CLOUD_MAX_TLP", "AMBER")
    monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "litellm")
    query = "TLP:RED\nSummarize the quarterly review"
    with pytest.raises(TLPEgressViolationError):
        generator.synthesize(query)
    model.assert_not_called()
    monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "mock")
    assert generator.synthesize(query)["metadata"]["tlp"] == "TLP:RED"
