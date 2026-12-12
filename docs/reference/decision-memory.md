---
title: Decision memory API
description: Reference for reviewed facts, source reconciliation, decision revisions, bitemporal traversal and current access checks.
diataxis_type: reference
last_updated: "2026-12-12"
version: "2.13.0"
---

# Decision memory API

Use Python to record reviewed decisions and directed facts in a local journal.
The **v2.13.0 source** adds read-only access in Python and through a
[dedicated MCP profile](mcp-protocol.md#decision-tools). The public
**v2.10.0** packages predate this journal. Start with the
[Python walkthrough](../how-to/replay-a-decision.md) or
[review a decision over MCP](../how-to/review-decisions-over-mcp.md).

Ordinary note tools, the vector index and automatic relationship extraction
leave this journal untouched. A reviewer checks a suggested relationship
against its source and explicitly records an approved fact.

## Open a store

- `DecisionMemory(directory, *, tenant_id=..., read_only=False)` opens or creates
  `decisions.sqlite3` in the supplied directory. The first open binds it to one
  tenant. A mismatch stops the operation. Each call opens its own SQLite
  transaction. The optional `clock` callable is for deterministic tests.
- With `read_only=True`, the directory and tenant-bound journal must already
  exist. The reader uses SQLite `mode=ro` and refuses write transactions.
  It never initializes a store or repairs a broken binding. For linked facts,
  supply a trusted `note_lookup` callback that returns a current `MemoryNote`
  or `None` for a given source ID. The caller controls the callback's access.
- `manager.decision_memory(tenant_id=...)` opens the same file beside that
  manager's notes. It supplies a lookup for managed note IDs. Reopen this way
  to continue resolving notes after restart. A store without a note lookup
  hides evidence that requires one.

For example, reopen an existing journal of external observations for review.

```python
from zettelforge import DecisionMemory, Scope

reader = DecisionMemory("/srv/example-team", tenant_id="example-team", read_only=True)
scope = Scope(domain="ops", max_tlp="GREEN", source_ids=frozenset({"policy"}))
result = reader.replay("case-42", scope)
```

The MCP profile supplies a read-only lookup against the sibling
`zettelforge.db`. The trusted launcher sets the root, tenant and scope before
startup. Earlier servers ignore these settings and can expose ordinary tools.
Check the version and [tool list](mcp-protocol.md#decision-tools) before
authorizing a session.

**Trust boundary.** Only trusted application code should select the directory,
tenant, clock, reviewer identities and read scope. The library does not authenticate
users. Use separate data directories, operating system access controls, processes,
indexes, backups and logs per tenant. Keep the clock synchronized. A clock
earlier than the latest stored event stops both reads and writes. Restore the
complete store if a tenant binding is damaged.

## Two time axes

| Argument | Meaning | Default |
|---|---|---|
| `known_at` | Include revisions recorded by this instant, including equality. Future values are capped at the current time. | Current UTC time |
| `valid_at` | Select effective relationships or decisions at this instant, independently of when the store learned about them. | Resolved knowledge time |

Supply aware Python `datetime` objects. The API normalizes to UTC and returns
ISO 8601 strings. At a knowledge cutoff the newest recorded fact revision
wins. Equal timestamps use journal insertion order. Then the store checks
`valid_from <= valid_at < valid_until` and excludes retractions. Omitting
`valid_until` leaves the upper bound open. A shortened interval never falls
back to an older assertion. Use a separate fact ID for a disjoint interval.
Each correction replaces the complete assertion for its identity.

In `replay`, `valid_at` selects the most recent known verdict whose
`decided_at` is at or before that instant. Corrected evidence is evaluated **at
that verdict's decision instant** using facts known at the requested cutoff.
This lets a reviewer revisit an earlier verdict after a later one superseded it.

## Input records

Import `DecisionMemory`, `Scope`, `SourceStatus`, `Fact` and `Decision` from
`zettelforge`. Construct records with keyword arguments. They are immutable.
Identifiers are nonblank and case sensitive. Supply explicit TLP levels
(`CLEAR`, `GREEN`, `AMBER`, `AMBER+STRICT`, `RED`), optionally prefixed with
`TLP:`. An unknown or empty marking is rejected.

| Record | Required fields | Optional fields |
|---|---|---|
| `Scope` | `domain`, `max_tlp` | `source_ids` as a frozenset. An empty set denies every source. Omitting it allows all otherwise eligible sources in the domain. |
| `SourceStatus` | `domain`, `source_id`, `owner`, `reconciled_at`, positive integer `refresh_seconds`, `tlp` | `blocked` and `conflicting` default to false. |
| `Fact` | `domain`, `fact_id`, `revision_id`, `subject_type`, `subject`, `predicate`, `object_type`, `object_value`, `valid_from`, `reviewer`, `source_id`, `tlp`, `quote_start`, `quote_end` | `valid_until`, `prior_revision_id`, `kind` (observation or inference), `retracted` |
| `Decision` | `domain`, `case_id`, `revision_id`, `disposition`, `rationale`, `analyst`, `policy_revision`, `decided_at`, `evidence`, `tlp` | `prior_revision_id`, `exception_revision_id`, `outcome`, `reversed` |

### Writes

- `reconcile(status)` records the latest **successful** source check. A feed
  adapter supplies this information. Future or regressing watermarks fail.
  Lifting a block, reducing a marking, resolving a conflict or lengthening
  the interval requires a newer watermark.
- `record_fact(fact, source_text=...)` stores the exact Python string slice
  `[quote_start:quote_end]` (1 to 16,384 characters) and the SHA-256 digest of
  the full UTF-8 text. `record_note_fact(fact)` obtains the text from an eligible
  managed note. Use a stable source ID and linkage type for each fact. Reviewers
  label observations and inferences explicitly. The library checks the span
  and source marking. It cannot verify that the text entails an assertion.
- `record_decision(decision)` pins 1 to 128 distinct fact revision IDs supplied
  as a tuple. Each must have been recorded, visible and effective at
  `decided_at`. A verdict cannot be dated in the future. An exception must be
  one of the cited revisions and have a finite end time. Use the governing
  policy revision from the case system. Cite applicable policy facts as evidence.
  Matching a revision string alone cannot establish policy authority.

Choose globally unique revision IDs within the store. Retrying the same
fact or decision with identical input is harmless. For a correction use
the same fact or case identity, a new revision ID and the current
`prior_revision_id`. Stale parents and lower markings are rejected.
Keep `decided_at` when recording an outcome for the original decision.
For a new verdict supply a later decision instant and evidence valid then.
Use `retracted=True` on a fact revision or `reversed=True` on a decision
revision to withdraw it. A reversal may cite a withdrawn revision from the
immediate parent as the reason for review. The service still checks access.
Any newly cited evidence must be available and valid at the reversal time.
History remains available to authorized readers.

### Reads

| Call | Result |
|---|---|
| `facts(scope, *, valid_at=None, known_at=None)` | Visible, effective fact dictionaries with quote, source digest, timestamps and feed status. |
| `traverse(scope, *, subject_type, subject, max_depth=2, valid_at=None, known_at=None, limit=None)` | Directed breadth-first edges, optionally limited to the first `limit` visible edges. `max_depth` accepts 1 to 10 hops. Both endpoint type and value must match. Inaccessible edges cannot bridge a path. |
| `replay(case_id, scope, *, valid_at=None, known_at=None)` | `decision`, pinned `evidence`, `current_evidence`, `needs_review` and `reasons`. Returns `None` for a missing or inaccessible case. |
| `history(case_id, scope, *, known_at=None, limit=None)` | Newest `limit` revisions in chronological order, or all revisions by default. Absent and denied cases both return an empty list. |
| `precedents(scope, *, policy_revision, limit=10)` | Current reviewable examples for the specified policy, latest decision time first, breaking ties by recording order. Limit 1 to 100. Excludes decisions needing review. |

Python list limits accept integers from 1 to 100. For `history` and `traverse`,
`None` leaves the result size unrestricted. The [MCP reader](mcp-protocol.md#input-and-response-limits)
defaults to 10 rows and caps lists at 50 rows, traversal at five hops and
serialized tool results at 256 KiB. It has no bulk `facts` tool.

A source can be `fresh`, `missing`, `conflicting` or `stale`. The elapsed
`lag_seconds` since reconciliation reaches the stale threshold at
`refresh_seconds`. A missing feed has no lag value. These flags describe
the feed at the knowledge cutoff. Missing, stale or conflicting data still
supports historical inspection. Other reasons to review include `corrected`,
`retracted`, `inactive`, `reversed` and, on current reads of managed notes,
`source_changed` or `source_inactive`. The original quote is preserved. Review reasons are
diagnostics for people. They never change the disposition automatically.

## Access and retention

Reads check the supplied scope and current source restrictions, including for
past dates. A restricted dependency in a decision's history hides the case.
Tightening a revision's marking protects earlier revisions. Linked notes must
still exist and pass current domain and handling checks. Expiry and
supersession exclude a note from current fact lookup and precedent search.
Authorized replay and historical graph queries can still inspect its quote.
External reports require explicit reconciliation or revocation by their owner.

Restrict file and backup access. On POSIX systems new journals use owner-only
permissions. An existing journal accessible to other users must have its
permissions tightened before opening. On Windows restrict the directory ACL
before creating the store. Protect backups with the same restrictions. The journal holds sensitive excerpts and
rationales in plaintext. An inaccessible or deleted note suppresses linked
reads but leaves the recorded quote on disk. The append-only API provides
neither cryptographic tamper protection nor individual erasure. Review retention
requirements before enabling it. See [upgrade and rollback](../how-to/upgrade.md)
and [qualification limits](qualification.md).
