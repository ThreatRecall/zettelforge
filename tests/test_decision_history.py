"""Spec 006 persistence, two-clock selection and current access invariants."""

# ruff: noqa: S101

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from threading import Barrier

import pytest

from zettelforge._decision_journal import Snapshot
from zettelforge.decision_memory import Decision, DecisionMemory, Fact, Scope, SourceStatus

MON = datetime(2026, 12, 7, 9, tzinfo=UTC)
WED = MON + timedelta(days=2)
FRI = MON + timedelta(days=4)
END = MON + timedelta(days=7)
TICK = timedelta(microseconds=1)
TEXT = "📋 Résumé of the approved policy.\r\n"
READER = Scope(domain="ops", max_tlp="AMBER")


@dataclass
class Clock:
    now: datetime = MON

    def __call__(self):
        return self.now


def open_store(path, clock):
    return DecisionMemory(path, tenant_id="north", clock=clock)


def fact(revision_id="f1", **changes):
    fields = dict(
        fact_id="approval",
        revision_id=revision_id,
        domain="ops",
        source_id="report",
        subject_type="team",
        subject="A",
        predicate="assigned",
        object_type="policy",
        object_value="B",
        valid_from=MON,
        valid_until=END,
        reviewer="Rey",
        tlp="GREEN",
        quote_start=2,
        quote_end=8,
    )
    return Fact(**(fields | changes))


def verdict(**changes):
    fields = dict(
        case_id="case",
        revision_id="d1",
        domain="ops",
        disposition="closed",
        rationale="Reviewed the signed report.",
        analyst="Alex",
        policy_revision="policy-9",
        decided_at=WED,
        evidence=("f1",),
        tlp="AMBER",
    )
    return Decision(**(fields | changes))


def reconcile(db, now, source_id="report", **changes):
    fields = dict(
        domain="ops",
        source_id=source_id,
        owner="Board",
        reconciled_at=now,
        refresh_seconds=10 * 86400,
        tlp="GREEN",
    )
    db.reconcile(SourceStatus(**(fields | changes)))


def ids(rows):
    return sorted(r["revision_id"] for r in rows)


def test_inclusive_knowledge_and_half_open_validity_across_timezones(tmp_path):
    clock = Clock(WED)
    db = open_store(tmp_path, clock)
    offset = timezone(timedelta(hours=5, minutes=30))
    db.record_fact(fact(valid_from=MON.astimezone(offset)), source_text=TEXT)

    def visible(valid, known):
        return db.facts(READER, valid_at=valid.astimezone(offset), known_at=known)

    assert not visible(MON, WED - TICK)
    assert not visible(MON - TICK, WED)
    assert ids(visible(MON, WED.astimezone(offset))) == ["f1"]
    assert ids(visible(END - TICK, WED)) == ["f1"]
    assert not visible(END, WED)
    with pytest.raises(ValueError):
        db.facts(READER, valid_at=MON.replace(tzinfo=None), known_at=WED)
    with pytest.raises(ValueError):
        db.facts(READER, valid_at=MON, known_at=WED.replace(tzinfo=None))


def test_full_source_binding_and_conflicting_retries_after_restart(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    with pytest.raises(ValueError):
        db.record_fact(fact(quote_end=len(TEXT) + 1), source_text=TEXT)
    db.record_fact(fact(), source_text=TEXT)
    [original] = db.facts(READER, valid_at=MON, known_at=MON)
    assert original["quote"] == "Résumé"
    assert original["source_sha256"] == sha256(TEXT.encode()).hexdigest()

    clock.now = WED
    db = open_store(tmp_path, clock)
    db.record_fact(fact(), source_text=TEXT)
    # Both texts contain the same cited span. Identity covers the entire source.
    with pytest.raises(ValueError):
        db.record_fact(fact(), source_text=TEXT + "Correction")
    with pytest.raises(ValueError):
        db.record_fact(fact(reviewer="Another reviewer"), source_text=TEXT)
    [stored] = db.facts(READER, valid_at=MON, known_at=WED)
    assert stored["recorded_at"] == original["recorded_at"]
    assert stored["source_sha256"] == original["source_sha256"]
    with pytest.raises(ValueError):
        DecisionMemory(tmp_path, tenant_id="south", clock=clock)
    assert ids(open_store(tmp_path, clock).facts(READER, valid_at=MON, known_at=MON)) == ["f1"]


def test_only_one_competing_writer_can_advance_a_revision(tmp_path):
    clock = Clock()
    left = open_store(tmp_path, clock)
    left.record_fact(fact(), source_text=TEXT)
    right = open_store(tmp_path, clock)
    clock.now = WED
    gate = Barrier(2)

    def advance(store, revision):
        gate.wait(timeout=15)
        try:
            store.record_fact(fact(revision, prior_revision_id="f1"), source_text=TEXT)
        except ValueError:
            return None
        return revision

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(advance, left, "left"), pool.submit(advance, right, "right")]
        outcomes = [f.result() for f in results]
        assert outcomes.count(None) == 1
        winner = next(revision for revision in outcomes if revision is not None)
    db = open_store(tmp_path, clock)
    assert ids(db.facts(READER, valid_at=MON, known_at=WED)) == [winner]
    assert ids(db.facts(READER, valid_at=MON, known_at=MON)) == ["f1"]
    # A retry of the original event must never promote it to the head.
    db.record_fact(fact(), source_text=TEXT)
    assert ids(db.facts(READER, valid_at=MON, known_at=WED)) == [winner]


def test_exception_after_insert_rolls_back_revision_and_watermark(tmp_path, monkeypatch):
    clock = Clock()
    db = open_store(tmp_path, clock)
    db.record_fact(fact(), source_text=TEXT)
    original_append = Snapshot.append

    def interrupt_after_insert(*args, **kwargs):
        original_append(*args, **kwargs)
        raise OSError("Interrupted commit")

    clock.now = FRI
    with monkeypatch.context() as patch:
        patch.setattr(Snapshot, "append", interrupt_after_insert)
        with pytest.raises(OSError, match="Interrupted commit"):
            db.record_decision(verdict())
    db = open_store(tmp_path, clock)
    assert db.replay("case", READER, known_at=FRI) is None
    clock.now = WED
    db.record_decision(verdict())
    assert ids(db.history("case", READER)) == ["d1"]


def test_atomic_failure_and_clock_regression_leave_history_writable(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    db.record_fact(fact(), source_text=TEXT)
    clock.now = FRI
    with pytest.raises(ValueError):
        db.record_decision(verdict(evidence=("f1", "missing")))
    assert db.replay("case", READER, known_at=FRI) is None

    # A failed event at Friday must neither consume d1 nor advance the watermark.
    clock.now = WED
    db.record_decision(verdict())
    db = open_store(tmp_path, clock)
    clock.now = WED - TICK
    correction = fact("f2", prior_revision_id="f1", retracted=True)
    with pytest.raises(ValueError):
        db.record_fact(correction, source_text=TEXT)
    clock.now = FRI
    db.record_fact(correction, source_text=TEXT)
    assert ids(db.facts(READER, valid_at=MON, known_at=WED)) == ["f1"]
    assert not db.facts(READER, valid_at=MON, known_at=FRI)


def test_decisions_reject_future_expired_or_unbounded_exception_evidence(tmp_path):
    clock = Clock(WED)
    db = open_store(tmp_path, clock)
    db.record_fact(fact(valid_until=None), source_text=TEXT)
    db.record_fact(fact("ended", fact_id="old", valid_until=WED), source_text=TEXT)
    clock.now = FRI
    for invalid in (
        verdict(decided_at=WED - TICK),
        verdict(decided_at=FRI + TICK),
        verdict(evidence=("ended",)),
        verdict(exception_revision_id="f1"),
    ):
        with pytest.raises(ValueError):
            db.record_decision(invalid)
    db.record_decision(verdict())
    assert db.replay("case", READER, known_at=WED) is None
    assert ids(db.replay("case", READER, known_at=FRI)["evidence"]) == ["f1"]


def test_corrected_history_replaces_the_complete_claim_then_retraction_removes_it(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    reconcile(db, MON)
    db.record_fact(fact(), source_text=TEXT)
    clock.now = WED
    db.record_decision(verdict(exception_revision_id="f1"))
    clock.now = FRI
    db.record_fact(fact("f2", prior_revision_id="f1", object_value="C"), source_text=TEXT)
    before = db.replay("case", READER, known_at=FRI - TICK)
    after = db.replay("case", READER, known_at=FRI)
    assert ids(before["current_evidence"]) == ["f1"]
    assert not before["needs_review"]
    assert ids(after["evidence"]) == ["f1"]
    assert ids(after["current_evidence"]) == ["f2"]
    assert after["current_evidence"][0]["object_value"] == "C"
    assert after["needs_review"] and after["reasons"]
    assert not db.precedents(READER, policy_revision="policy-9")

    # Same recorded time. The latest insertion wins, even if it removes the edge.
    db.record_fact(fact("f3", prior_revision_id="f2", retracted=True), source_text=TEXT)
    current = open_store(tmp_path, clock).replay("case", READER, known_at=FRI)
    assert ids(current["evidence"]) == ["f1"]
    assert not current["current_evidence"]
    assert current["needs_review"]


def test_traversal_respects_direction_endpoint_type_and_hidden_bridge(tmp_path):
    db = open_store(tmp_path, Clock())
    edges = [
        fact(),
        fact(
            "f2",
            fact_id="next",
            subject_type="policy",
            subject="B",
            object_value="C",
            source_id="memo",
        ),
        fact("f3", fact_id="wrong-type", subject="B", object_value="D"),
        fact("f4", fact_id="incoming", subject="X", object_type="team", object_value="A"),
        fact("f5", fact_id="third", subject_type="policy", subject="C", object_value="E"),
    ]
    for edge in edges:
        db.record_fact(edge, source_text=TEXT)

    def walk(reader, depth):
        return ids(
            db.traverse(
                reader,
                subject_type="team",
                subject="A",
                max_depth=depth,
                valid_at=MON,
                known_at=MON,
            )
        )

    assert walk(READER, 1) == ["f1"]
    assert walk(READER, 2) == ["f1", "f2"]
    assert walk(READER, 3) == ["f1", "f2", "f5"]
    limited = Scope(domain="ops", max_tlp="AMBER", source_ids=frozenset({"report"}))
    assert walk(limited, 3) == ["f1"]


def test_one_inaccessible_dependency_hides_the_whole_case_even_at_an_old_cutoff(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    for source in ("report", "memo"):
        reconcile(db, MON, source)
    db.record_fact(fact(), source_text=TEXT)
    db.record_fact(fact("f2", fact_id="proof", source_id="memo"), source_text=TEXT)
    clock.now = WED
    db.record_decision(verdict(evidence=("f1", "f2")))
    assert db.replay("case", READER, known_at=WED)
    for denied in (
        Scope(domain="other", max_tlp="RED"),
        Scope(domain="ops", max_tlp="GREEN"),
        Scope(domain="ops", max_tlp="RED", source_ids=frozenset({"memo"})),
    ):
        assert db.replay("case", denied, known_at=WED) is None
        assert not db.precedents(denied, policy_revision="policy-9")
    clock.now = FRI
    reconcile(db, FRI, "memo", tlp="RED")
    assert db.replay("case", READER, known_at=WED) is None
    assert ids(db.facts(READER, valid_at=WED, known_at=WED)) == ["f1"]
    assert not db.precedents(READER, policy_revision="policy-9")


def test_reversal_preserves_original_outcome_and_prevents_reuse(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    reconcile(db, MON)
    db.record_fact(fact(), source_text=TEXT)
    clock.now = WED
    db.record_decision(verdict())
    assert len(db.precedents(READER, policy_revision="policy-9")) == 1
    assert not db.precedents(READER, policy_revision="policy-8")
    clock.now = FRI
    db.record_decision(
        verdict(
            revision_id="d2",
            prior_revision_id="d1",
            decided_at=FRI,
            reversed=True,
            outcome="Reopened",
        )
    )
    db = open_store(tmp_path, clock)
    db.record_decision(verdict())
    with pytest.raises(ValueError):
        db.record_decision(verdict(rationale="Altered rationale"))
    assert not db.replay("case", READER, known_at=WED)["decision"].get("outcome")
    assert db.replay("case", READER, known_at=FRI)["decision"]["outcome"] == "Reopened"
    assert not db.precedents(READER, policy_revision="policy-9")


def test_case_revisions_do_not_escape_earlier_source_restrictions(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    for source in ("report", "memo"):
        reconcile(db, MON, source)
    db.record_fact(fact(), source_text=TEXT)
    db.record_fact(fact("f2", fact_id="review", source_id="memo"), source_text=TEXT)
    clock.now = WED
    db.record_decision(verdict())
    db.record_decision(verdict(revision_id="d2", prior_revision_id="d1", evidence=("f2",)))
    assert [d["revision_id"] for d in db.history("case", READER)] == ["d1", "d2"]
    assert ids(db.replay("case", READER)["evidence"]) == ["f2"]

    clock.now = FRI
    reconcile(db, FRI, blocked=True)
    with pytest.raises(ValueError):
        reconcile(db, MON)
    with pytest.raises(ValueError):
        reconcile(db, FRI)
    assert ids(db.facts(READER)) == ["f2"]
    assert not db.history("case", READER, known_at=WED)
    assert db.replay("case", READER, known_at=WED) is None
    assert not db.precedents(READER, policy_revision="policy-9")


def test_recent_precedent_limit_applies_after_policy_access_and_freshness(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    reconcile(db, MON)
    db.record_fact(fact(), source_text=TEXT)
    db.record_fact(fact("f2", fact_id="review", source_id="unreconciled"), source_text=TEXT)
    clock.now = WED
    db.record_decision(verdict())
    clock.now = FRI
    db.record_decision(verdict(revision_id="d2", case_id="second", decided_at=FRI))
    db.record_decision(verdict(revision_id="d3", case_id="restricted", decided_at=FRI, tlp="RED"))
    db.record_decision(
        verdict(revision_id="d4", case_id="missing", decided_at=FRI, evidence=("f2",))
    )
    db.record_decision(
        verdict(revision_id="d5", case_id="other", decided_at=FRI, policy_revision="p2")
    )
    db.record_decision(verdict(revision_id="d6", case_id="backfill", decided_at=MON))
    [recent] = db.precedents(READER, policy_revision="policy-9", limit=1)
    assert recent["decision"]["revision_id"] == "d2"


def test_partial_restore_cannot_rebind_existing_events(tmp_path):
    import sqlite3
    from contextlib import closing

    clock = Clock()
    db = open_store(tmp_path, clock)
    db.record_fact(fact(), source_text=TEXT)
    with closing(sqlite3.connect(tmp_path / "decisions.sqlite3")) as conn, conn:
        conn.execute("DELETE FROM binding")
    with pytest.raises(ValueError):
        DecisionMemory(tmp_path, tenant_id="south", clock=clock)
    with pytest.raises(ValueError):
        db.facts(READER)


def test_two_cutoffs_reconstruct_an_earlier_decision_after_review(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    db.record_fact(fact(), source_text=TEXT)
    clock.now = WED
    db.record_decision(verdict())
    clock.now = FRI
    db.record_fact(
        fact("f2", prior_revision_id="f1", subject="Beta", valid_from=FRI), source_text=TEXT
    )
    db.record_decision(
        verdict(
            revision_id="d2",
            prior_revision_id="d1",
            decided_at=FRI,
            evidence=("f2",),
            reversed=True,
        )
    )
    assert db.replay("case", READER, valid_at=MON, known_at=FRI) is None
    old = db.replay("case", READER, valid_at=WED, known_at=FRI)
    assert old["decision"]["revision_id"] == "d1"
    assert "corrected" in old["reasons"] and not old["current_evidence"]
    assert db.replay("case", READER)["decision"]["revision_id"] == "d2"
    assert not db.traverse(READER, subject_type="team", subject="A", valid_at=WED)
    assert ids(db.traverse(READER, subject_type="team", subject="Beta")) == ["f2"]


def test_later_reopening_does_not_reveal_a_restricted_owner_or_allow_backfill(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    db.record_fact(fact(), source_text=TEXT)
    clock.now = WED
    reconcile(db, WED, owner="restricted reviewer", tlp="RED")
    clock.now = FRI
    reconcile(db, FRI)
    assert not db.facts(READER, known_at=WED)
    assert db.facts(READER)[0]["source_status"]["owner"] == "Board"
    with pytest.raises(ValueError):
        db.record_decision(verdict())


def test_linked_notes_digest_and_access_are_rechecked(tmp_path):
    from zettelforge import MemoryManager
    from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic

    manager = MemoryManager(str(tmp_path / "notes.jsonl"), str(tmp_path / "vectors"))
    try:
        assert not (tmp_path / "decisions.sqlite3").exists()
        db = manager.decision_memory(tenant_id="north")
        with pytest.raises(ValueError):
            db.record_note_fact(fact())
        now = datetime.now(UTC)
        note = MemoryNote(
            id="report",
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
            content=Content(raw=TEXT, source_type="observation", source_ref="memo"),
            semantic=Semantic(context=""),
            embedding=Embedding(),
            metadata=Metadata(domain="ops", tlp="TLP:GREEN"),
        )
        manager.store.write_note(note)
        reconcile(db, now)
        db.record_note_fact(fact(valid_from=now, valid_until=None))
        db.record_decision(verdict(decided_at=datetime.now(UTC)))
        original = db.replay("case", READER)
        instant = datetime.fromisoformat(original["decision"]["recorded_at"])
        assert not original["needs_review"]
        assert not DecisionMemory(tmp_path, tenant_id="north").facts(READER)
        note.links.superseded_by = "replacement"
        manager.store.write_note(note)
        assert db.replay("case", READER, known_at=instant)["decision"] == original["decision"]
        assert db.history("case", READER) == [original["decision"]]
        assert not db.facts(READER)
        assert ids(db.facts(READER, known_at=instant)) == ["f1"]
        assert db.replay("case", READER)["reasons"] == ["source_inactive"]
        assert not db.precedents(READER, policy_revision="policy-9")
        note.links.superseded_by = None
        note.content.raw = "Edited source"
        manager.store.write_note(note)
        assert db.replay("case", READER, known_at=instant)["reasons"] == []
        assert db.replay("case", READER)["reasons"] == ["source_changed"]
        assert not db.precedents(READER, policy_revision="policy-9")
        note.metadata.tlp = "TLP:RED"
        manager.store.write_note(note)
        assert db.replay("case", READER, known_at=instant) is None
        assert not db.facts(READER)
        assert not db.history("case", READER)
    finally:
        manager.store.close()


def test_reversal_keeps_invalidated_evidence_without_permitting_new_invalid_support(tmp_path):
    clock = Clock()
    db = open_store(tmp_path, clock)
    db.record_fact(fact(), source_text=TEXT)
    db.record_fact(fact("a1", fact_id="other"), source_text=TEXT)
    clock.now = WED
    db.record_decision(verdict())
    clock.now = FRI
    db.record_fact(fact("f2", prior_revision_id="f1", valid_until=WED), source_text=TEXT)
    db.record_fact(
        fact("a2", fact_id="other", prior_revision_id="a1", retracted=True), source_text=TEXT
    )
    change = dict(revision_id="d2", prior_revision_id="d1", decided_at=FRI)
    with pytest.raises(ValueError):
        db.record_decision(verdict(**change))
    with pytest.raises(ValueError):
        db.record_decision(verdict(**change, reversed=True, evidence=("f1", "a1")))
    db.record_decision(verdict(**change, reversed=True, disposition="reopened"))
    assert db.replay("case", READER)["decision"]["reversed"]
    assert ids(db.replay("case", READER)["evidence"]) == ["f1"]
    assert ids(db.history("case", READER)) == ["d1", "d2"]
    assert db.replay("case", READER, valid_at=WED)["decision"]["revision_id"] == "d1"
    reconcile(db, FRI, blocked=True)
    assert not db.history("case", READER)


@pytest.mark.skipif(os.name != "posix", reason="Windows uses inherited ACLs")
def test_existing_shared_directory_keeps_new_journal_private(tmp_path):
    db = open_store(tmp_path, Clock())
    db.record_fact(fact(), source_text=TEXT)
    path = tmp_path / "decisions.sqlite3"
    assert path.stat().st_mode & 0o077 == 0
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        open_store(tmp_path, Clock())
