# 007 — Decision Memory over MCP and directed relationship extraction

Target v2.13.0 Community source. Baseline [v2.12.0 at e289768](https://github.com/ThreatRecall/zettelforge/commit/e289768d254b4de31c653a3231fe4f5bdcfd9628).

## Outcomes

A case reviewer can use an MCP client to inspect an existing decision, its
earlier evidence and subsequent corrections without receiving note management
tools. An analyst ingesting public reports can inspect likely directed
relationships in context and decide which ones merit independent review.
[Spec 006](../006-decision-memory/spec.md) exposed the journal in Python.
The [previous evaluation](../../benchmarks/qualification/results-2.12/README.md)
found no exact directed matches among 243 mapped AZERG triples. Zero
predictions also meant the run gave no estimate of precision.

## Acceptance criteria

1. **Separate access profiles.** Preserve the existing seven tools by default.
   Setting any `ZETTELFORGE_MCP_DECISION_` variable selects a restricted stdio
   profile. Require an absolute existing root, tenant ID, domain and TLP
   ceiling from the server's environment. An optional JSON list restricts
   source IDs. An empty list denies every source. Reject incomplete,
   misspelled or invalid configuration without enabling ordinary tools.
   Reject caller-supplied access settings and unknown arguments. The host
   authenticates the user and isolates each process, environment and store.
2. **Read-only review.** Expose replay, revision history, bounded directed
   traversal and current policy precedents. Require an existing tenant-bound
   journal and use SQLite read-only connections, including linked note reads.
   Never construct a memory manager, contact a model, create a journal, write
   evidence or reconcile a source in this profile. Missing and inaccessible
   records produce identical public responses. Validate timestamps with an
   explicit offset, bound lists, graph depth and serialized responses, and
   never return a partial replay. Do not echo private arguments or database
   errors. Apply current access checks even at earlier knowledge cutoffs.
3. **Conservative extraction.** During ordinary CTI and threat intelligence
   ingestion, supplement exact source assertions with directed `candidate`
   edges for USES, TARGETS, EXPLOITS and ATTRIBUTED_TO. Handle direct and
   passive constructions and named entities without an LLM. Bound parsing
   work. Abstain on ambiguous subjects, questions, negation, speculation and
   co-mentions. Never infer a validity window. Preserve strict assertion
   priority and normalize aliases before deduplication per note. Keep
   co-mentions, assertions, candidates and analyst-reviewed facts distinct.
4. **Traceability.** Carry the managed note ID, marking, extraction method,
   SHA-256 digest of UTF-8 source text and half-open character offsets on
   each candidate. Honor live source restrictions, expiry, supersession and
   deletion. Invalidate candidates when their source content, reference or
   domain changes. Show them in ordinary relationship inspection with their
   review status. Exclude them from ranked graph recall. No automated
   promotion, changes to historical decisions or retroactive extraction.
5. **Qualification.** Run fresh public and controlled measurements with the
   same pinned data, versions of dependencies, model settings and scoring
   rules. Preserve the original AZERG test split, direction, normalization,
   mappings and negatives. Score all directed predictions including
   candidates. Break out judged and unjudged candidates and verify stored
   evidence independently. Require a nonzero candidate match count, zero
   hits on explicit negatives, zero invalid candidate evidence and no failed
   access, replay or ingestion controls. These are regression criteria.
   Do not tune to the held-out labels or infer broad precision from sparse
   judgments. Record timing separately. Keep unavailable inputs unverified.
6. **Verification and delivery.** Exercise both MCP profiles through the
   protocol, including malformed requests, denial and late correction.
   Test direction, aliases, abstention, evidence binding and lifecycle on
   SQLite. Compare against the pinned source in a separate checkout. Update
   package metadata, README, API and operator guides, results and GitHub
   Pages. Verify tests, distributions, checks and deployed documentation.
   Keep package publication separate.

## Scope and limits

This implements a local reader and deterministic English-language suggestions.
It provides no remote service, password authentication, model-based relation
scoring, client writes or automatic case disposition. Human review remains
necessary to verify meaning and establish applicable times. An independent
analyst study and deployment budgets are still needed for production claims.
