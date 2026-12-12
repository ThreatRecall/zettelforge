# ruff: noqa: S101
"""Independent retrieval receipts, eligibility and verbatim evidence."""

from unittest.mock import Mock

import pytest

from zettelforge.mcp import server
from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic
from zettelforge.passages import excerpt
from zettelforge.synthesis_generator import SynthesisGenerator
from zettelforge.synthesis_validator import SynthesisValidator


def note(
    key="note_real", raw="The event took place Monday.", *, domain="cti", tier="A", tlp="GREEN"
):
    return MemoryNote(
        id=key,
        created_at="2020-01-01",
        updated_at="2020-01-01",
        content=Content(raw=raw, source_type="report", source_ref="record-" + key),
        semantic=Semantic(context=""),
        embedding=Embedding(),
        metadata=Metadata(domain=domain, tier=tier, tlp=tlp, persistence_semantics="knowledge"),
    )


@pytest.mark.parametrize(
    ("raw", "query", "size", "needle"),
    [
        ("".join(["ß"] * 120) + " City COUNCIL meeting", "city council", 18, "City COUNCIL"),
        (
            "Orange. " * 60 + "Orange and mango.",
            "What about mango and orange?",
            24,
            "Orange and mango",
        ),
        ("short", "absent", 16, "short"),
        ("evergreen", "absent", 4, "ever"),
        ("redwood", "", 3, "red"),
        ("no", "no", 0, ""),
    ],
)
def test_excerpt_is_a_verbatim_character_interval(raw, query, size, needle):
    passage, start, end = excerpt(raw, query, size)
    assert 0 <= start <= end <= len(raw)
    assert end - start <= size
    assert raw[start:end] == passage
    assert needle in passage


def test_expired_duplicate_and_filtered_hits_do_not_spend_the_budget(monkeypatch):
    manager = Mock()
    stale = note("expired")
    stale.metadata.persistence_semantics = "intelligence"
    replaced = note("superseded")
    replaced.links.superseded_by = "note_real"
    other = note("wrong_domain", domain="private")
    restricted = note("restricted", tlp="RED")
    lower = note("lower_tier", tier="B")
    allowed = note()
    manager.recall_entity.return_value = [stale, stale, replaced, other, restricted]
    manager.recall.side_effect = lambda query, k, **kwargs: [lower, replaced, restricted, allowed][
        :k
    ]
    monkeypatch.setattr(
        "zettelforge.entity_indexer.EntityExtractor.extract_all",
        lambda self, text: {"actor": ["example"]},
    )
    sources = SynthesisGenerator()._retrieve_notes(
        "example", manager, 1, ["A"], max_tlp="GREEN", domain="cti"
    )
    assert sources == [allowed]
    assert manager.recall_entity.call_args.kwargs["domain"] == "cti"
    assert manager.recall.call_args.kwargs["max_tlp"] == "GREEN"
    assert manager.recall.call_count == 2


def test_no_eligible_evidence_abstains_before_model_invocation(monkeypatch):
    manager = Mock()
    manager.recall_entity.return_value = manager.recall.return_value = [note(tlp="RED")]
    generator = SynthesisGenerator()
    model = Mock()
    monkeypatch.setattr(generator, "_generate_synthesis", model)
    result = generator.synthesize("meeting", manager, max_tlp="GREEN")
    assert result["sources"] == []
    assert result["citation_verification"]["status"] == "uncited"
    assert result["synthesis"]["confidence"] == 0
    model.assert_not_called()


def test_late_evidence_is_in_both_the_prompt_and_the_source(monkeypatch):
    text = "Background. " * 500 + "The park meeting took place Monday. " + "Archive. " * 100
    record = note(raw=text)
    manager = Mock()
    manager.recall_entity.return_value = []
    manager.recall.return_value = [record]
    generator = SynthesisGenerator(max_context_tokens=220)
    model = Mock(return_value={"answer": "Tuesday", "sources": ["note_real"]})
    monkeypatch.setattr(generator, "_generate_synthesis", model)
    result = generator.synthesize("park meeting", manager, max_tlp="GREEN")
    context = model.call_args.args[1]
    assert len(context) <= 4 * 220
    (source,) = result["sources"]
    assert source["source_ref"] == "record-note_real" and source["tlp"] == "GREEN"
    assert source["quote"] == text[source["quote_start"] : source["quote_end"]]
    assert "park meeting took place Monday" in source["quote"]
    assert source["quote"] in context
    report = result["citation_verification"]
    assert report["status"] == "verified" and report["scope"] == "retrieved_note_ids"
    assert report["claim_support"] == "unverified"


def test_forged_lists_and_nested_ids_cannot_establish_receipt():
    validator = SynthesisValidator()
    response = {
        "synthesis": {"answer": "Tuesday", "citations": ["note_forged"]},
        "sources": [{"note_id": "note_forged"}],
    }
    assert validator.citation_report(response)["status"] == "unverified"
    assert not validator.verify_citations(response)[0]
    assert not validator.validate_response(response)[0]
    report = validator.citation_report(response, retrieved_note_ids=["note_real"])
    assert report["status"] == "invalid" and report["unknown_ids"] == ["note_forged"]
    response["sources"] = [{"note_id": "note_real"}]
    response["synthesis"] = {"themes": [{"citations": [{"note_id": "note_forged"}]}]}
    assert (
        validator.citation_report(response, retrieved_note_ids={"note_real"})["status"] == "invalid"
    )
    response["synthesis"] = {"answer": "No citations"}
    assert (
        validator.citation_report(response, retrieved_note_ids={"note_real"})["status"] == "uncited"
    )
    assert not validator.validate_response(response, retrieved_note_ids={"note_real"})[0]


def test_generator_combats_forged_source_projection(monkeypatch):
    manager = Mock()
    manager.recall_entity.return_value = []
    manager.recall.return_value = [note()]
    generator = SynthesisGenerator()
    monkeypatch.setattr(generator, "_note_to_source", Mock(return_value={"note_id": "note_fake"}))
    monkeypatch.setattr(
        generator, "_generate_synthesis", Mock(return_value={"citations": ["note_fake"]})
    )
    result = generator.synthesize("calendar", manager)
    assert result["citation_verification"]["status"] == "invalid"
    assert result["citation_verification"]["unknown_ids"] == ["note_fake"]
    manager.synthesize.return_value = result
    monkeypatch.setattr(server, "get_mm", lambda: manager)
    output = server.handle_tool_call(
        "zettelforge_synthesize",
        {"query": "calendar", "domain": "cti", "retrieved_note_ids": ["note_fake"]},
    )
    assert output["citation_verification"]["status"] == "invalid"
    assert output["claim_support"] == "unverified"
    assert output["citation_scope"] == "retrieved_note_ids"
    manager.synthesize.assert_called_once_with(
        "calendar", format="direct_answer", k=10, domain="cti"
    )
