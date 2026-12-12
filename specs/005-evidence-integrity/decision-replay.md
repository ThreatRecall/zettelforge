# Proposed follow-up · Replaying analyst decisions

**Status** Proposed experiment for a future change. This page does not describe a shipped API or a result of the v2.11.0 benchmark.

[David Melamed’s article on SOC context graphs](https://torq.io/blog/ai-soc-context-graph/)
suggests two useful design choices for ZettelForge. Record when the system learned a
fact separately from when it applied. Preserve the analyst’s decision and supporting
evidence as a record that can be reviewed later. The article is a design reference.
The [Spec 005 evidence](../../benchmarks/qualification/results-2.11/README.md)
provides the basis for prioritizing an experiment here.

## Why start with reviewed decisions?

The candidate retained every structured EuRepoC claim. It extracted none of
243 mapped AZERG relationships, and the GUIDE proxy showed no reliable triage gain.
Start with decisions supplied by reviewers or existing case systems. Keep an
automatically inferred link in a separate proposal state until reviewed. A
retrieved precedent should never silently grant an exception.

## Minimal data contract

- **Fact revision.** Keep a stable fact ID, an immutable revision ID, typed
  endpoints, effective dates and the time the store received the revision.
  Link corrections to the prior revision. Preserve the source ID, content
  digest, quote offsets, handling label and reviewer. Distinguish a source
  observation from an analyst’s inference.
- **Decision.** Record the case ID, disposition, rationale, analyst or service
  identity, decision time, applicable policy revision and the exact evidence
  revisions used. Link any authorized exception and its expiry. Append later
  corrections, review outcomes and reversals as new records.
- **Freshness and access.** Record the source’s last successful reconciliation,
  expected refresh interval and authoritative owner. Surface stale or conflicting
  evidence. Apply current authorization to every read, including replay. Separate
  each tenant’s notes, graph, indexes, caches and logs at the storage boundary.
  Domain names and handling labels alone do not demonstrate tenant isolation.

## First benchmark

Fix one case and two review times. An analyst closes the case on Wednesday
using a policy exception recorded on Monday. On Friday a reviewer learns that
the exception ended Tuesday and records a correction effective Tuesday.

| Question | Required behavior |
|---|---|
| What evidence was available at Wednesday’s decision? | Show the original revision and rationale to an authorized reader. Exclude Friday’s correction. |
| What do we now believe about Wednesday? | Show the corrected interval and flag the prior decision for review. Preserve the original record. |
| May this precedent be used for a new case? | Exclude expired exceptions and surface any missing or stale policy evidence. |
| What if access was tightened after the decision? | Enforce current restrictions, including on IDs, quotes and cached paths. |
| What if another tenant uses the same case and evidence IDs? | No foreign records, rankings, cached results or explanations may appear. |

Repeat with out-of-order ingestion, retractions, duplicate delivery, missing source
feeds, process restart and an unavailable embedding service. Require exact evidence
revision sets for controlled cases, zero future knowledge and zero cross-store
disclosures. Compare a materialized current view against a full revision replay
before relying on a cache. Measure refresh lag and p95 read cost separately.

Then use the [blinded analyst protocol](../../benchmarks/qualification/PROTOCOL.md#blinded-analyst-study)
to compare ordinary retrieval against retrieval with policy-scoped prior decisions.
Measure supported decisions, missed contradictions, abstention, review time and
overturned recommendations on later cases. Keep outcomes hidden until scoring.
Obtain independent judgments and workload-specific budgets before making a
deployment claim.
