# 006 — Decision memory and bitemporal context graphs

Target v2.12.0 Community source. Compare with [v2.11.0 source at 826ff36](https://github.com/ThreatRecall/zettelforge/commit/826ff366694351e7e64e74659ba2f5bbbed1dc78).
This implements the [decision replay proposal](../005-evidence-integrity/decision-replay.md).
The v2.11.0 graph can filter a validity window. Replacing an edge can change
yesterday's answer without preserving the evidence used for a decision.

## User outcome

An authorized reviewer can see the decision as recorded, the exact evidence
available to its author, and what a later correction changes. A case closed
Wednesday under an exception that was retrospectively shortened on Friday
should be reviewable even though the exception can no longer support a new case.
Reviewers can also follow typed relationships and retrieve comparable precedents
under a particular policy revision, ordered by decision time. A precedent never grants an exception.

## Acceptance criteria

1. **Two clocks.** Each directed fact has typed endpoints, a stable ID, a
   revision ID, a reviewer and an observation or inference label. Use timezone-aware
   UTC timestamps, inclusive recorded cutoffs and half-open validity intervals.
   At a given knowledge cutoff select the newest revision per identity *before*
   testing validity or retraction. A correction replaces the complete assertion.
   Use separate IDs for disjoint assertions. Never infer knowledge time from
   validity, note creation dates or a caller's decision time.
2. **Durable history.** Append facts, source reconciliations and decisions in
   transactions. Serialize competing writers, reject clock regression, conflicting
   IDs, missing and stale parents, and preserve identical retries across restart.
   Order simultaneous events by a stable sequence. Do not manufacture history for
   old mutable edges. Keep the existing graph and ordinary retrieval compatible.
3. **Evidence.** Bind a fact to the source identity, SHA-256 of the supplied
   text, exact nonempty character span, marking and quote. Support stored notes
   and external reports. Record analyst, case, disposition, rationale, policy
   revision, decision instant and exact revision IDs. Reject evidence unavailable
   or invalid at the decision instant. Link exceptions to bounded evidence.
   Preserve corrections, review outcomes and reversals as revisions. A reversal
   may refer to withdrawn evidence inherited from its immediate parent.
   Any new evidence still has to pass the time checks.
4. **Replay and traversal.** Return original and corrected evidence at the
   decision instant, review reasons, and access-filtered directed graph queries
   at both cutoffs. Track missing, stale or conflicting sources, owner, last
   successful reconciliation, expected interval and lag. Match precedents by
   current policy revision. Exclude superseded evidence, expired exceptions,
   unresolved conflicts, missing feeds, stale observations and reversed cases.
5. **Access.** Use a separate tenant-bound SQLite file per data directory.
   Require an explicit current domain, TLP ceiling and optional source allowlist.
   Apply current restrictions even to old revisions and fail closed on any
   inaccessible dependency, including linked notes. Keep accessible superseded
   notes available for historical inspection and exclude them from current
   precedent search. Create new journals with owner-only permissions on POSIX. Do not expose hidden IDs,
   evidence, decision text or traversal paths. No shared result cache, remote
   generation, inferred verdicts or unreviewed promotion from automatic extraction.
   Callers authenticate and select trusted storage roots and scopes. Isolate
   complete application installations per tenant. This is a local Python API.
6. **Qualification.** Reproduce the late-correction gap on the pinned baseline.
   Require exact revision sets and no unauthorized or future evidence across
   controlled cutoffs, restart, clock ties, duplicate delivery, out-of-order
   events, competing writes, retraction, tighter access, unavailable embeddings,
   and identical case keys in two stores. Compare historical projections to a
   separate reference calculation. Measure replay latency separately from feed lag.
   Leave unsupported baseline metrics and missing analyst judgments unscored.
7. **Regression and delivery.** Rerun all available Spec 004/005 public tracks
   on both versions with identical inputs and preserve earlier reports. Require
   zero controlled failures and explain relevance or timing changes. Test the
   package, run CI, review docs, merge after checks pass and verify the deployed
   Pages site. Publish no package as part of this change.

## Review findings and verification

A loaded test run exposed a race in background consolidation. The worker could
restore its original snapshot after an analyst changed an observation. Require a
conditional tier-only promotion. The [regression](../../tests/test_consolidation_race.py)
interleaves five changes after enumeration, including a deletion and a tighter
marking. Only the unchanged sixth row may be promoted.

| Area | Verification |
|---|---|
| Inputs and time zones | [Record validation](../../tests/test_decision_models.py) |
| Atomicity, access, lifecycle and directed lookup | [History tests](../../tests/test_decision_history.py) |
| Two clocks, reversals, tenant boundaries, unavailable embeddings | [Controlled replay](../../benchmarks/qualification/decisions.py) |
| Paired evidence and missing data | [Comparison tests](../../tests/test_spec006_comparison.py) and [results](../../benchmarks/qualification/results-2.12/README.md) |
| Operation | [Walkthrough](../../docs/how-to/replay-a-decision.md) and [API contract](../../docs/reference/decision-memory.md) |

## Boundaries

SQLite is authoritative for the opt-in reviewed graph. Live access decisions
override historical visibility. The service operating the store must supply a
trusted clock, reviewers, feed reconciliations and revocations. This release
does not guarantee independent verification of analyst statements, distributed
tenant isolation, real-time feed ingestion, or a production latency budget.
Independent prospective case judgments and the gated CTI-Rationale inputs remain
required for the corresponding production claims.
