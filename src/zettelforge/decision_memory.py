"""Reviewed decisions and directed facts with independent valid and knowledge times."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from zettelforge._decision_journal import Journal, Record, Snapshot, utc_now
from zettelforge.decision_models import Decision, Fact, Scope, SourceStatus, as_utc
from zettelforge.governance_validator import source_tlp, tlp_allowed
from zettelforge.note_schema import MemoryNote

__all__ = ["Decision", "DecisionMemory", "Fact", "Scope", "SourceStatus"]


def _check_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")


def _applies(fact: Record, when: datetime) -> bool:
    return (
        not fact["retracted"]
        and datetime.fromisoformat(fact["valid_from"]) <= when
        and (fact["valid_until"] is None or when < datetime.fromisoformat(fact["valid_until"]))
    )


def _pending(tx: Snapshot, kind: str, key: str, data: Record) -> bool:
    existing = tx.revision(data["revision_id"])
    if existing:
        if {k: v for k, v in existing.items() if k != "recorded_at"} != data:
            raise ValueError("Revision ID already used for different content")
        return False
    head = tx.latest(kind, data["domain"], key)
    if (head and head["revision_id"]) != data["prior_revision_id"]:
        raise ValueError("Missing or stale prior revision")
    if head:
        if not tlp_allowed(head["tlp"], data["tlp"]):
            raise ValueError("A revision cannot lower the handling level")
        if kind == "fact" and (head["source_id"], head["linked_note"]) != (
            data["source_id"],
            data["linked_note"],
        ):
            raise ValueError("A different source requires a new fact ID")
        if kind == "decision" and datetime.fromisoformat(
            data["decided_at"]
        ) < datetime.fromisoformat(head["decided_at"]):
            raise ValueError("An updated decision cannot precede the original")
    return True


def _status(tx: Snapshot, row: Record, known: datetime) -> Record:
    status = tx.latest("source", row["domain"], row["source_id"], known)
    if not status:
        return {**row, "freshness": "missing", "lag_seconds": None, "source_status": None}
    lag = (known - datetime.fromisoformat(status["reconciled_at"])).total_seconds()
    state = (
        "conflicting"
        if status["conflicting"]
        else "stale"
        if lag >= status["refresh_seconds"]
        else "fresh"
    )
    return {**row, "freshness": state, "lag_seconds": lag, "source_status": status}


class DecisionMemory:
    """One local tenant. Construct scopes and choose directories in trusted application code.

    The optional clock exists for deterministic simulation. Production applications
    should leave it unset. Each operation uses a new SQLite transaction.
    Set read_only=True to require an existing journal and disable all writes.
    """

    def __init__(
        self,
        directory: Path | str,
        *,
        tenant_id: str,
        clock: Callable[[], datetime] = utc_now,
        note_lookup: Callable[[str], MemoryNote | None] | None = None,
        read_only: bool = False,
    ) -> None:
        self._journal = Journal(Path(directory), tenant_id, clock, read_only=read_only)
        self._note_lookup = note_lookup

    def reconcile(self, status: SourceStatus) -> None:
        """Append an authoritative watermark. Older reports cannot reopen a restricted feed."""
        status = SourceStatus.model_validate(status)
        data = status.model_dump(mode="json")
        with self._journal.transaction(write=True) as tx:
            if status.reconciled_at > tx.now:
                raise ValueError("Reconciliation cannot be in the future")
            last = tx.latest("source", status.domain, status.source_id)
            if last:
                if all(last[k] == v for k, v in data.items()):
                    return
                previous = datetime.fromisoformat(last["reconciled_at"])
                if status.reconciled_at < previous:
                    raise ValueError("Stale reconciliation")
                if status.reconciled_at == previous and (
                    (last["blocked"] and not status.blocked)
                    or (last["conflicting"] and not status.conflicting)
                    or not tlp_allowed(last["tlp"], status.tlp)
                    or last["refresh_seconds"] < status.refresh_seconds
                ):
                    raise ValueError("Reopening a feed requires a newer reconciliation")
            tx.append("source", status.source_id, data)

    def _note(
        self, source_id: str, domain: str, ceiling: str, *, archival: bool = False
    ) -> MemoryNote | None:
        note = self._note_lookup(source_id) if self._note_lookup else None
        if (
            not note
            or note.id != source_id
            or not note.eligible(
                domain=domain,
                max_tlp=ceiling,
                include_expired=archival,
                exclude_superseded=not archival,
            )
        ):
            return None
        if not tlp_allowed(source_tlp("\n".join(note.content.raw.splitlines())), ceiling):
            return None
        return note

    def record_note_fact(self, fact: Fact) -> None:
        """Read a managed source by note ID and require a live binding on all future reads."""
        fact = Fact.model_validate(fact)
        note = self._note(fact.source_id, fact.domain, fact.tlp)
        if not note:
            raise ValueError("Source note is absent or ineligible")
        self._record(fact, note.content.raw, linked=True)

    def record_fact(self, fact: Fact, *, source_text: str) -> None:
        """Commit a reviewed fact from external text, retaining only the digest and quote."""
        self._record(Fact.model_validate(fact), source_text, linked=False)

    def _record(self, fact: Fact, text: str, *, linked: bool) -> None:
        if not isinstance(text, str) or fact.quote_end > len(text):
            raise ValueError("Quote is outside the supplied source")
        quote = text[fact.quote_start : fact.quote_end]
        if not quote.strip() or len(quote) > 16384:
            raise ValueError("Quote must contain text and fit within 16384 characters")
        if not tlp_allowed(source_tlp("\n".join(text.splitlines())), fact.tlp):
            raise ValueError("Fact marking is below the source marking")
        data = fact.model_dump(mode="json")
        data.update(
            quote=quote, source_sha256=sha256(text.encode()).hexdigest(), linked_note=linked
        )
        with self._journal.transaction(write=True) as tx:
            if _pending(tx, "fact", fact.fact_id, data):
                status = tx.latest("source", fact.domain, fact.source_id)
                if status and not tlp_allowed(status["tlp"], fact.tlp):
                    raise ValueError("Fact marking is below the feed restriction")
                tx.append("fact", fact.fact_id, data)

    def _visible(
        self, tx: Snapshot, row: Record, scope: Scope, known: datetime, *, archival: bool = False
    ) -> bool:
        if row["domain"] != scope.domain or not tlp_allowed(row["tlp"], scope.max_tlp):
            return False
        source = row["source_id"]
        if scope.source_ids is not None and source not in scope.source_ids:
            return False
        status = tx.latest("source", scope.domain, source)
        if status and (status["blocked"] or not tlp_allowed(status["tlp"], scope.max_tlp)):
            return False
        if known < tx.now:
            historical = tx.latest("source", scope.domain, source, known)
            if historical and (
                historical["blocked"] or not tlp_allowed(historical["tlp"], scope.max_tlp)
            ):
                return False
        # A stricter revision protects all older quotes for the same identity.
        current = tx.latest("fact", scope.domain, row["fact_id"])
        if not current or not tlp_allowed(current["tlp"], scope.max_tlp):
            return False
        return (
            not row["linked_note"]
            or self._note(source, scope.domain, scope.max_tlp, archival=archival) is not None
        )

    def record_decision(self, decision: Decision) -> None:
        """Pin revisions available when the decision was made. Never resolve a floating ID."""
        decision = Decision.model_validate(decision)
        scope = Scope(domain=decision.domain, max_tlp=decision.tlp)
        data = decision.model_dump(mode="json")
        with self._journal.transaction(write=True) as tx:
            if not _pending(tx, "decision", decision.case_id, data):
                return
            if decision.decided_at > tx.now:
                raise ValueError("Decision cannot be in the future")
            # An inherited citation identifies the evidence being withdrawn.
            # It can never support a fresh decision without passing the ordinary checks.
            parent = (
                tx.revision(decision.prior_revision_id)
                if decision.reversed and decision.prior_revision_id
                else None
            )
            for revision in decision.evidence:
                inherited = parent is not None and revision in parent["evidence"]
                fact = tx.revision(revision)
                if (
                    not fact
                    or "fact_id" not in fact
                    or not self._visible(tx, fact, scope, decision.decided_at, archival=inherited)
                ):
                    raise ValueError("Unavailable evidence")
                if revision == decision.exception_revision_id and not fact["valid_until"]:
                    raise ValueError("An exception requires an explicit expiry")
                if inherited:
                    continue
                then = tx.latest("fact", decision.domain, fact["fact_id"], decision.decided_at)
                if (
                    not then
                    or then["revision_id"] != revision
                    or not _applies(fact, decision.decided_at)
                ):
                    raise ValueError("Evidence was not available and valid at the decision instant")
            tx.append("decision", decision.case_id, data)

    def facts(
        self, scope: Scope, *, valid_at: datetime | None = None, known_at: datetime | None = None
    ) -> list[Record]:
        """Project directed facts. With one historical cutoff, validity defaults to that instant."""
        scope = Scope.model_validate(scope)
        with self._journal.transaction() as tx:
            known = tx.cutoff(known_at)
            valid = known if valid_at is None else as_utc(valid_at)
            return [
                _status(tx, row, known)
                for row in tx.heads("fact", scope.domain, known)
                if _applies(row, valid)
                and self._visible(tx, row, scope, known, archival=known < tx.now or valid < tx.now)
            ]

    def traverse(
        self,
        scope: Scope,
        *,
        subject_type: str,
        subject: str,
        max_depth: int = 2,
        valid_at: datetime | None = None,
        known_at: datetime | None = None,
        limit: int | None = None,
    ) -> list[Record]:
        """Follow only authorized directed edges at one consistent snapshot."""
        if type(max_depth) is not int or not 1 <= max_depth <= 10:
            raise ValueError("Depth must be between 1 and 10")
        if limit is not None:
            _check_limit(limit)
        scope = Scope.model_validate(scope)
        start = (subject_type, subject)
        seen = {start}
        queue = deque([(start, 0)])
        result = []
        with self._journal.transaction() as tx:
            known = tx.cutoff(known_at)
            valid = known if valid_at is None else as_utc(valid_at)
            while queue:
                node, depth = queue.popleft()
                for edge in tx.outgoing(scope.domain, node, known):
                    if not _applies(edge, valid) or not self._visible(
                        tx, edge, scope, known, archival=known < tx.now or valid < tx.now
                    ):
                        continue
                    result.append({**_status(tx, edge, known), "depth": depth + 1})
                    if len(result) == limit:
                        return result
                    target = (edge["object_type"], edge["object_value"])
                    if depth + 1 < max_depth and target not in seen:
                        seen.add(target)
                        queue.append((target, depth + 1))
        return result

    def _project(
        self, tx: Snapshot, decision: Record, scope: Scope, known: datetime
    ) -> Record | None:
        # A visible response includes the parent ID. Check the complete dependency
        # chain first, so replacing the cited list cannot expose restricted history.
        live = tx.latest("decision", scope.domain, decision["case_id"])
        if not live or not tlp_allowed(live["tlp"], scope.max_tlp):
            return None
        pinned = []
        row: Record | None = decision
        while row:
            for revision in row["evidence"]:
                fact = tx.revision(revision)
                if not fact or not self._visible(tx, fact, scope, known, archival=True):
                    return None
                if row is decision:
                    pinned.append(fact)
            parent = row["prior_revision_id"]
            row = tx.revision(parent) if parent else None

        decided = datetime.fromisoformat(decision["decided_at"])
        evidence = []
        corrected = []
        reasons = set()
        if decision["reversed"]:
            reasons.add("reversed")
        for fact in pinned:
            observed = _status(tx, fact, known)
            evidence.append(observed)
            if observed["freshness"] != "fresh":
                reasons.add(observed["freshness"])
            # A linked note has no independent revision log. Its live text must
            # never influence reasons in a historical reconstruction.
            if known == tx.now and fact["linked_note"]:
                note = self._note(fact["source_id"], scope.domain, scope.max_tlp, archival=True)
                if not note:
                    return None
                if not note.eligible(domain=scope.domain, max_tlp=scope.max_tlp):
                    reasons.add("source_inactive")
                if sha256(note.content.raw.encode()).hexdigest() != fact["source_sha256"]:
                    reasons.add("source_changed")
            current = tx.latest("fact", scope.domain, fact["fact_id"], known)
            if current is None or not self._visible(tx, current, scope, known, archival=True):
                return None
            if current["revision_id"] != fact["revision_id"]:
                reasons.add("retracted" if current["retracted"] else "corrected")
            if _applies(current, decided):
                corrected.append(_status(tx, current, known))
            if not _applies(current, known):
                reasons.add("inactive")
        return {
            "decision": decision,
            "evidence": evidence,
            "current_evidence": corrected,
            "needs_review": bool(reasons),
            "reasons": sorted(reasons),
        }

    def replay(
        self,
        case_id: str,
        scope: Scope,
        *,
        valid_at: datetime | None = None,
        known_at: datetime | None = None,
    ) -> Record | None:
        """Reconstruct a verdict and compare its pinned facts with corrected history."""
        scope = Scope.model_validate(scope)
        with self._journal.transaction() as tx:
            known = tx.cutoff(known_at)
            head = tx.latest("decision", scope.domain, case_id, known)
            valid = known if valid_at is None else as_utc(valid_at)
            while head and datetime.fromisoformat(head["decided_at"]) > valid:
                parent = head["prior_revision_id"]
                head = tx.revision(parent) if parent else None
            return self._project(tx, head, scope, known) if head else None

    def history(
        self,
        case_id: str,
        scope: Scope,
        *,
        known_at: datetime | None = None,
        limit: int | None = None,
    ) -> list[Record]:
        """List the newest authorized revisions in chronological order, including ties."""
        if limit is not None:
            _check_limit(limit)
        scope = Scope.model_validate(scope)
        with self._journal.transaction() as tx:
            known = tx.cutoff(known_at)
            row = tx.latest("decision", scope.domain, case_id, known)
            if not row or self._project(tx, row, scope, known) is None:
                return []
            result = []
            while row:
                result.append(row)
                if len(result) == limit:
                    break
                parent = row["prior_revision_id"]
                row = tx.revision(parent) if parent else None
            return result[::-1]

    def precedents(self, scope: Scope, *, policy_revision: str, limit: int = 10) -> list[Record]:
        """Show recent comparable decisions for human review. Never authorize a new case."""
        scope = Scope.model_validate(scope)
        _check_limit(limit)
        with self._journal.transaction() as tx:
            result = []
            for row in tx.policy_heads(scope.domain, policy_revision):
                if row["reversed"]:
                    continue
                item = self._project(tx, row, scope, tx.now)
                if item and not item["needs_review"]:
                    result.append(item)
                    if len(result) >= limit:
                        break
            return result
