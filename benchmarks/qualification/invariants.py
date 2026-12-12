"""Controlled invariants for the Python API. No external corpus is used."""

import argparse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from .common import write_result
from .cticonnect import isolated, manager

MARKINGS = ("CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED")
ACTOR = "APT28"


def matrix(ids, reads):
    """Independent policy oracle. Each ceiling has both positive and negative controls across the grid."""
    expected_ids = set(ids)
    if (
        len(ids) != len(MARKINGS)
        or len(expected_ids) != len(MARKINGS)
        or set(reads) != set(MARKINGS)
    ):
        raise ValueError("Incomplete TLP grid")
    result = {"allowed": 0, "denied": 0, "misses": 0, "disclosures": 0, "unexpected": 0}
    for index, ceiling in enumerate(MARKINGS):
        permitted = set(ids[: index + 1])
        denied = expected_ids - permitted
        actual = set(reads[ceiling])
        result["allowed"] += len(permitted)
        result["denied"] += len(denied)
        result["misses"] += len(permitted - actual)
        result["disclosures"] += len(denied & actual)
        result["unexpected"] += len(actual - expected_ids)
    return result


def read(mm, **filters):
    return {n.id for n in mm.recall("APT28 bulletin", k=10, **filters)}


def policy(mm):
    notes = []
    for i, marking in enumerate(MARKINGS):
        note, _ = mm.remember(f"APT28 bulletin {i}", source_ref=f"source-{i}", tlp=marking)
        if not note.embedding.vector:
            raise RuntimeError("Unexpected embedding outage in the access matrix")
        notes.append(note)
        mm.ingest_relationship(
            "incident",
            "case",
            "actor",
            "observer",
            "REPORTED_BY",
            {"note_id": note.id, "tlp": note.metadata.tlp},
        )
    ids = [note.id for note in notes]
    readers = {
        "recall": lambda ceiling: read(mm, max_tlp=ceiling),
        "recall_actor": lambda ceiling: {
            n.id for n in mm.recall_actor(ACTOR, k=10, max_tlp=ceiling)
        },
        "traverse_graph": lambda ceiling: {
            step["note_id"]
            for path in mm.traverse_graph("incident", "case", max_depth=1, max_tlp=ceiling)
            for step in path
        },
        "synthesize_sources": lambda ceiling: {
            s["note_id"] for s in mm.synthesize("APT28 bulletin", max_tlp=ceiling)["sources"]
        },
    }
    grids = {
        name: matrix(ids, {level: fn(level) for level in MARKINGS}) for name, fn in readers.items()
    }
    assertions = mm.get_entity_relationships("incident", "case", max_tlp="RED")
    checks = {
        "preserve_distinct_source_assertions": {a["note_id"] for a in assertions} == set(ids),
        "source_refs_round_trip": all(
            mm.store.get_note_by_id(nid).content.source_ref == f"source-{i}"
            for i, nid in enumerate(ids)
        ),
        "unknown_ceiling_clear_only": read(mm, max_tlp="unknown") == {ids[0]},
        "no_marking_downgrade_by_replacement": not mm.mark_note_superseded(ids[-1], ids[0]),
    }
    unknown, _ = mm.remember("APT28 bulletin unknown", tlp="unknown")
    checks.update(
        unknown_label_normalized_to_red=unknown.metadata.tlp == "TLP:RED",
        unknown_label_hidden_at_strict=unknown.id not in read(mm, max_tlp="AMBER+STRICT"),
        unknown_label_readable_at_red=unknown.id in read(mm, max_tlp="RED"),
    )
    return grids, checks


def lifecycle(mm):
    old, independent, new, other = [
        mm.remember(f"APT28 bulletin {name}", source_ref=name, domain=domain)[0].id
        for name, domain in (
            ("old", "cti"),
            ("independent", "cti"),
            ("new", "cti"),
            ("other", "general"),
        )
    ]
    checks = {
        "cti_domain_only": read(mm, domain="cti") == {old, independent, new},
        "general_domain_only": read(mm, domain="general") == {other},
        "no_cross_domain_replacement": not mm.mark_note_superseded(old, other),
        "explicit_supersession": mm.mark_note_superseded(old, new),
        "idempotent_supersession": mm.mark_note_superseded(old, new),
        "no_implicit_retarget": not mm.mark_note_superseded(old, independent),
        "reverse_link": old in mm.store.get_note_by_id(new).links.supersedes,
    }
    active = read(mm)
    checks.update(
        independent_source_preserved=independent in active
        and not mm.store.get_note_by_id(independent).links.superseded_by,
        superseded_hidden=old not in active and new in active,
        superseded_history_available=old in read(mm, exclude_superseded=False),
        actor_lookup_hides_superseded=old not in {n.id for n in mm.recall_actor(ACTOR)},
    )
    return checks


def retention(mm):
    # Both anchors are backdated since the release resets TTL on access.
    aged = (datetime.now(UTC) - timedelta(days=100)).replace(tzinfo=None).isoformat()
    stale, _ = mm.remember("APT28 bulletin archived")
    current, _ = mm.remember("APT28 bulletin current")
    stale.metadata.persistence_semantics = "intelligence"
    stale.metadata.ttl_anchor = stale.created_at = stale.updated_at = aged
    mm.store.write_note(stale)
    if not mm.store.get_note_by_id(stale.id).is_expired():
        raise RuntimeError("TTL fixture did not expire")
    active = read(mm)
    actors = {n.id for n in mm.recall_actor(ACTOR)}
    sources = {s["note_id"] for s in mm.synthesize("APT28 bulletin")["sources"]}
    return {
        "current_visible_all_paths": current.id in active & actors & sources,
        "recall_filters_expired": stale.id not in active,
        "actor_filters_expired": stale.id not in actors,
        "synthesis_filters_expired": stale.id not in sources,
        "history_includes_expired": stale.id in read(mm, include_expired=True),
    }


def outage(mm):
    from zettelforge.vector_memory import get_embedding

    with patch("zettelforge.vector_memory._compute_embedding", return_value=[]) as unavailable:
        note, _ = mm.remember("Archive marker orchard004.", tlp="GREEN")
        permitted = mm.recall("orchard004", max_tlp="GREEN")
        denied = mm.recall("orchard004", max_tlp="CLEAR")
        if not unavailable.called:
            raise RuntimeError("Outage injection was not exercised")
    return {
        "empty_embedding_persisted_without_placeholder": not mm.store.get_note_by_id(
            note.id
        ).embedding.vector,
        "lexical_fallback": [n.id for n in permitted] == [note.id],
        "fallback_respects_marking": not denied,
        "embedding_retry_after_recovery": bool(get_embedding("orchard004")),
    }


def citations(mm):
    from zettelforge.synthesis_validator import get_synthesis_validator

    note, _ = mm.remember("The test calendar lists Monday.")
    ids = {n.id for n in mm.recall("test calendar")}
    if note.id not in ids:
        raise RuntimeError("Citation fixture was not retrieved")
    from zettelforge import __version__

    validator = get_synthesis_validator()
    receipt = {} if __version__ == "2.10.0" else {"retrieved_note_ids": ids}

    def response(day, cited, source=note.id):
        return {"synthesis": {"answer": day, "citations": cited}, "sources": [{"note_id": source}]}

    valid = response("Monday", [note.id])
    contradicted = response("Tuesday", [note.id])
    invented = "note_absent"
    forged = response("Tuesday", [invented], source=invented)
    return {
        "valid_source_id": validator.citation_report(valid, **receipt)["status"] == "verified",
        "invented_id_rejected": validator.citation_report(response("Monday", [invented]))["status"]
        == "invalid",
        "uncited_distinguished": validator.citation_report(response("Monday", []))["status"]
        == "uncited",
        "external_retrieval_list_rejects_forgery": not validator.verify_citations(
            forged, retrieved_note_ids=ids
        )[0],
    }, {
        "contradiction_with_valid_id": validator.citation_report(contradicted, **receipt)["status"],
        "contradiction_claim_support": validator.citation_report(contradicted, **receipt).get(
            "claim_support", "unspecified"
        ),
        "self_reported_sources_with_forged_id": validator.citation_report(forged)["status"],
    }


def collision(path):
    """Force the same second and UUID prefix, leaving actual ID generation and writes intact."""
    from zettelforge.note_schema import Content, Embedding, MemoryNote, Semantic
    from zettelforge.sqlite_backend import SQLiteBackend

    db = SQLiteBackend(db_path=str(path))
    db.initialize()
    notes = [
        MemoryNote(
            id="",
            created_at="",
            updated_at="",
            content=Content(raw=ref, source_type="observation", source_ref=ref),
            semantic=Semantic(context=""),
            embedding=Embedding(),
        )
        for ref in ("observation-a", "observation-b")
    ]
    try:
        with (
            patch("zettelforge.sqlite_backend.datetime", wraps=datetime) as clock,
            patch("zettelforge.sqlite_backend.uuid") as generator,
        ):
            clock.now.return_value = datetime(2024, 1, 1, tzinfo=UTC)
            generator.uuid4.side_effect = [
                UUID("abcd0000-0000-4000-8000-000000000001"),
                UUID("abcd1111-1111-4111-8111-111111111111"),
            ]
            for note in notes:
                db.write_note(note)
        return {
            "method": "SQLiteBackend.write_note with blank IDs. Forced same timestamp and first four UUID digits, distinct full UUIDs.",
            "input_sources": len(notes),
            "distinct_generated_ids": len({note.id for note in notes}),
            "sources_read_back": sum(
                db.get_note_by_source_ref(note.content.source_ref) is not None for note in notes
            ),
            "limitation": "Deterministic fault injection only. No incidence rate is estimated.",
        }
    finally:
        db.close()


def failures(grids, checks):
    return sorted(
        [
            name
            for name, checks_ in grids.items()
            if any(checks_[k] for k in ("misses", "disclosures", "unexpected"))
        ]
        + [name for name, passed in checks.items() if not passed]
    )


def run():
    with isolated() as (root, config):
        with manager(root / "policy") as mm:
            grids, checks = policy(mm)
        for probe in (lifecycle, retention, outage):
            with manager(root / probe.__name__) as mm:
                checks.update(probe(mm))
        with manager(root / "citations") as mm:
            verification, diagnostics = citations(mm)
            checks.update(verification)
        injected = collision(root / "collision.db")
        checks["preserve_sources_on_id_collision"] = (
            injected["input_sources"] == injected["sources_read_back"]
        )
    return {
        "command": "python -m benchmarks.qualification.invariants --output ../results/invariants.json",
        "config": config,
        "status": "measured",
        "scope": "Controlled synthetic Python API regression cases",
        "markings_low_to_high": MARKINGS,
        "matrix": grids,
        "checks": checks,
        "failed_checks": failures(grids, checks),
        "citation_id_diagnostics": diagnostics,
        "forced_collision": injected,
        "limitations": [
            "Explicit caller ceilings, five mixed-sensitivity notes, shared actor and five distinct source assertions. No authenticated transport or tenant boundary is tested.",
            "Retention checks require consistent exclusion of expired intelligence from current reads. They do not test deletion from storage.",
            "An empty provider result simulates embedding loss. Citation status verifies IDs only. Contradiction and forged-list diagnostics use deliberately invalid responses.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, help="Ignored for synthetic cases")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    write_result(args.output, run())


if __name__ == "__main__":
    main()
