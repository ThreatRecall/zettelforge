---
title: Replay an analyst decision
description: Record a reviewed exception, replay an earlier verdict and assess the impact of a late correction.
diataxis_type: how-to
last_updated: "2026-12-12"
version: "2.13.0"
---

# Replay an analyst decision

On Monday a policy owner approves an exception through December. On Wednesday
an analyst closes a case using that exception. On Friday the owner corrects the
record. The exception actually ended on Tuesday.

The reviewer needs two answers. Was the original decision supported by the
evidence available on Wednesday? Does the corrected evidence still support it?

Use the **v2.13.0 source** in a clean Python 3.11+ environment. The public
v2.10.0 packages predate decision memory. This walkthrough records and
reviews a case locally in Python without an embedding service. The
[MCP reader](review-decisions-over-mcp.md) can inspect the same journal.

```bash
git clone https://github.com/ThreatRecall/zettelforge.git
cd zettelforge
python -m pip install -e .
python -c "import zettelforge; print(zettelforge.__version__)"
```

## 1. Record a reviewed fact

Run the Python blocks together in order. The example uses a temporary directory
and a simulated UTC clock. For a live installation, choose a private directory
for each tenant and omit the clock argument. The store assigns knowledge time
when recording each revision.

```python
from datetime import UTC, datetime
from tempfile import TemporaryDirectory

from zettelforge import Decision, DecisionMemory, Fact, Scope, SourceStatus

monday = datetime(2026, 12, 7, 9, tzinfo=UTC)
tuesday = monday.replace(day=8)
wednesday = monday.replace(day=9)
friday = monday.replace(day=11)
now = monday
folder = TemporaryDirectory()
store = DecisionMemory(folder.name, tenant_id="example-team", clock=lambda: now)
reader = Scope(domain="ops", max_tlp="GREEN", source_ids=frozenset({"policy"}))

store.reconcile(SourceStatus(
    source_id="policy", domain="ops", owner="Policy team", tlp="GREEN",
    reconciled_at=now, refresh_seconds=7 * 86400,
))
text = "Review exception for service A expires on January 1."
original = Fact(
    fact_id="exception-17", revision_id="fact-1", domain="ops",
    subject_type="service", subject="A", predicate="HAS_EXCEPTION",
    object_type="exception", object_value="17",
    valid_from=monday, valid_until=datetime(2027, 1, 1, tzinfo=UTC),
    reviewer="Alex", source_id="policy", tlp="GREEN",
    quote_start=0, quote_end=len(text),
)
store.record_fact(original, source_text=text)
```

The store retains the exact quote and a SHA-256 digest of the full supplied
text. The reviewer is responsible for confirming the assertion. To follow the
edge to other reviewed facts, use `store.traverse(reader, subject_type="service", subject="A")`.

## 2. Pin the evidence behind a verdict

```python
now = wednesday
store.record_decision(Decision(
    case_id="case-42", revision_id="verdict-1", domain="ops",
    disposition="closed", analyst="Sam", decided_at=now,
    rationale="The active exception covers service A.",
    policy_revision="policy-v3", tlp="GREEN",
    evidence=("fact-1",), exception_revision_id="fact-1",
))
assert len(store.precedents(reader, policy_revision="policy-v3")) == 1
```

The service checks that every cited revision was both known and effective
at the decision time. The exception must be cited and have a finite expiry.
A suggested precedent always requires a human decision.

## 3. Apply a late correction and compare

```python
now = friday
correction = "The service A exception ended on Tuesday at 09:00 UTC."
amended = original.model_copy(update={
    "revision_id": "fact-2", "prior_revision_id": "fact-1",
    "valid_until": tuesday, "quote_end": len(correction),
})
store.record_fact(amended, source_text=correction)

then = store.replay("case-42", reader, valid_at=wednesday, known_at=wednesday)
today = store.replay("case-42", reader, valid_at=wednesday, known_at=friday)
assert then and today
assert then["current_evidence"][0]["revision_id"] == "fact-1"
assert today["evidence"][0]["quote"] == text
assert today["current_evidence"] == []
assert today["needs_review"] and "corrected" in today["reasons"]
assert store.precedents(reader, policy_revision="policy-v3") == []
```

| Question | Answer |
|---|---|
| What did the analyst see? | The recorded exception and the rationale for closing the case. |
| What changed? | Friday's revision ends the exception before Wednesday. The original quote remains available to authorized reviewers. |
| What should happen next? | Review the case. Record the outcome as a new decision revision. Precedent search has already excluded this case. |

To [try the MCP reader](review-decisions-over-mcp.md) now, keep this Python
session open. Run `print(folder.name)` and use the absolute path as the
reader's root. Confirm that its clock is later than the simulated Friday
record. Stop the reader before continuing to the cleanup below.

## 4. Record the review outcome

A reversal can cite the original approval even though it was withdrawn.
That reference explains which decision is being reversed. It cannot qualify
the case as a precedent.

```python
store.record_decision(Decision(
    case_id="case-42", revision_id="verdict-2", prior_revision_id="verdict-1",
    domain="ops", disposition="reopened", reversed=True, decided_at=friday,
    analyst="Alex", policy_revision="policy-v3", evidence=("fact-1",),
    tlp="GREEN", rationale="The updated expiry predates the original closure.",
    outcome="Sent for reassessment.",
))
assert [item["disposition"] for item in store.history("case-42", reader)] == [
    "closed", "reopened"
]
folder.cleanup()
```

## 5. Use a real note or case system

For a stored note, open `manager.decision_memory(tenant_id="example-team")` on
an existing [MemoryManager](../reference/memory-manager-api.md). Set the fact's
`source_id` to the note ID and call `record_note_fact(fact)`. This binds the quote
to the note's raw content and rechecks access on subsequent reads. A missing
or inaccessible dependency hides the entire case. Use `record_fact` for external
reports whose access and freshness you reconcile separately.

Before integrating a feed, read the [decision memory reference](../reference/decision-memory.md)
and [upgrade instructions](upgrade.md). For test coverage and remaining gaps, see
the [qualification report](../reference/qualification.md).
