# 005 — Evidence integrity, source retrieval and qualification

Target v2.11.0 Community source. Compare with the [Spec 004 results](../../benchmarks/qualification/README.md)
on v2.10.0 (`cce4044c401f87b063c0c51462ce54c51c8e9ac5`). Retain [Spec 003](../003-cti-memory-integrity/spec.md)
handling and compatibility guarantees. This change authorizes a source review and a documentation
deployment. Distribution is a separate decision.

## Acceptance criteria

1. **Observation identity.** Generate high-entropy note IDs. Insert new generated
   observations without replacing a previously assigned ID. Retry a collision
   within the transaction or fail explicitly. Retain explicit-ID and update
   compatibility. Test equal UUID prefixes, actual ID conflicts, concurrent writes,
   reopened stores and FTS identity. Keep the prior ID format readable and citable.
2. **Current evidence.** Filter expired, superseded and out-of-scope sources
   before selection on ordinary, entity, context, graph and synthesis routes.
   Preserve explicit historical access, domain separation, TLP ceilings and
   fallback during an embedding outage. Exclusions must not consume the entire
   result budget when an eligible candidate remains. Exercise mixed controls.
3. **Claim history.** Distinct source and validity information must survive
   both SQLite and legacy graph reads after reopen. Preserve idempotent replay,
   existing corrections and unqualified legacy edges. Require complete structured
   EuRepoC readback on the same eligible claims with no future claims.
4. **Citation semantics.** Bind producer-side verification to independently
   retrieved IDs. Distinguish untrusted lists, ID membership and actual claim
   support. Keep the existing MCP tool surface. Prefer query-relevant verbatim
   excerpts with source identity, markings and offsets. Test contradictions,
   fabricated IDs, missing citations and evidence late in a report.
5. **Entity coverage.** Use documented independent vocabulary and conservative
   token boundaries for aliases, tools, technique IDs and calendar mentions.
   Extract only explicit directional claims from supported affirmative language.
   Keep discovery edges separate. Include source provenance. Test ambiguous
   names, negation, speculation, direction and co-mentions. Do not train from
   evaluation labels or equate a date mention with a validity interval.
6. **Retrieval.** Preserve literal matches when expanding technique identifiers
   with independent names. Keep strong lexical candidates for short CTI lookups,
   avoid redundant chunk hits and use relevant passages for ranking. Keep
   reranking bounded. Evaluate ordinary reports, chunked reports, rare labels,
   general passages and the operational incident proxy separately.
7. **Cost and integrity.** Use the FTS5 rank ordering optimization only with
   eligibility predicates intact. Compare ordered IDs and scores with the old
   SQL under the same inputs. Profile incoming-note validation and vector
   indexing. Reduce repeated work while preserving anomaly decisions, fresh
   readback, recovery and current-source checks. Report regressions and
   tradeoffs, including any remaining cost of richer indexing.

## Verification and delivery

- Freeze product inputs and record a source fingerprint for the candidate.
  Preserve all baseline artifacts. Run the same Spec 004 tracks with the same
  denominators, labels, embedding model and scoring rules. Identify any change
  of adapter or interpretation. Keep raw data, queries, model files and logs
  out of Git. Use only available public research inputs under their terms.
- Require zero failed controlled checks, no unauthorized source decision and
  no new assertion on an explicitly unrelated AZERG pair. Compare retrieval
  and latency with the release. Treat exploratory improvements as workload
  specific. Missing CTI-Rationale, independent analyst reviews, confirmation
  data and deployment budgets stay unverified and preclude production sign-off.
- Run offline regressions, real local embedding checks, Ruff, package checks,
  CI and a documentation build. Review the changes and clarify migration,
  defaults, limitations and benchmark provenance in README, documentation and
  GitHub Pages. Open a PR, merge after required checks pass and verify the
  deployed page. Do not create a release or publish packages in this change.

## Evidence map

| Acceptance area | Automated checks | Independent or controlled evidence |
|---|---|---|
| Observation identity and claim history | [Storage regressions](../../tests/test_spec005_storage.py) | [Collision and handling](../../benchmarks/qualification/results-2.11/invariants.json), [dated claims](../../benchmarks/qualification/results-2.11/eurepoc.json) |
| Eligibility and search | [Retrieval regressions](../../tests/test_spec005_retrieval.py) | [Full reports](../../benchmarks/qualification/results-2.11/cyber.json), [chunked reports](../../benchmarks/qualification/results-2.11/cyber_chunks.json) |
| Citation semantics | [Synthesis regressions](../../tests/test_spec005_synthesis.py) | [Source retention and quote checks](../../benchmarks/qualification/results-2.11/cticonnect.json) |
| Entity coverage | [Entity regressions](../../tests/test_spec005_entities.py) | [AnnoCTR](../../benchmarks/qualification/results-2.11/annoctr.json), [AZERG](../../benchmarks/qualification/results-2.11/azerg.json), [SMAH-CTI](../../benchmarks/qualification/results-2.11/smah.json) |
| Cost and reproducibility | [Comparison regressions](../../tests/test_spec005_comparison.py) | [Paired SQL](../../benchmarks/qualification/results-2.11/sql_probe.json), [vector writes](../../benchmarks/qualification/results-2.11/writes-2.11.json) |

Read the [comparison](../../benchmarks/qualification/results-2.11/README.md) for the
remaining gaps. Completion of this specification does not certify a deployment.

The [decision replay proposal](decision-replay.md) describes a separate future
experiment for late corrections, case outcomes and access changes.
