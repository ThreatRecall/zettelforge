# 008 — Entity recognition, endpoint resolution and relationship precision

**Proposed for implementation and independent evaluation** · 12 December 2026

Baseline [v2.13.0 source at 005c8e1](https://github.com/ThreatRecall/zettelforge/commit/005c8e104ef4d8dcfd56a80ca9e85551bde6ea06).
This proposal changes no runtime behavior or package version.

## What should an analyst be able to trust?

For a suggested relationship, an analyst should be able to locate both names,
tell which entities they identify and verify the direction and meaning of the
claim from the cited text. Measure these three steps independently.

[Spec 007](../007-decision-mcp-relations/spec.md) introduced suggestions with
source evidence. Its [paired comparison](../../benchmarks/qualification/results-2.13/README.md)
provides the starting point.

| Observation on v2.13.0 | Implication |
|---|---|
| The [AZERG index](../../benchmarks/qualification/results-2.13/azerg.json) contained both endpoint names for 4 of 243 mapped triples. | Count spans, types and identities separately. The index diagnostic ignores predicted type. The parser can find names outside the index. |
| Name hits by gold class included 0/113 identities, 0/90 infrastructure names, 13/286 tools, 36/171 malware names and 9/38 threat actors. | Prioritize these five classes. Protect the 89/89 attack-pattern and 30/33 vulnerability hits. |
| All 108 passages were stored. All 25 suggestions had valid spans. None landed on judged pairs. Matches were 0/243 and hits on explicit negatives were 0/73. | Keep `no_directed_candidate_matches` open. Precision is undefined. A matching source digest cannot establish support. |
| The [ATT&CK probe](../../benchmarks/qualification/results-2.13/attack-relations-2.13.json) recovered 84/158 positive links and 83 without scorer alias expansion. | Retain this component diagnostic. It shares product vocabulary and omits storage, endpoint typing and independent negatives. |

## Implementation order

Reserve fresh sources and freeze the [review design](review-protocol.md)
before changing recognition rules. Implement P1 and P2 in order. Prepare
P3 in parallel and judge frozen outputs. Independent precision remains a
qualification requirement even if both engineering stages improve.

### P1 · Recognize mentions with evidence

1. Share occurrence records between the [entity indexer](../../src/zettelforge/entity_indexer.py)
   and [relationship extractor](../../src/zettelforge/relationship_extractor.py).
   Preserve the current dictionary of deduplicated values for callers.
   Capture separate occurrences before grouping a repeated name.
2. Keep note ID, SHA-256 of the stored UTF-8 text, original spelling,
   half-open character offsets, proposed type and recognition method.
   Recover the exact original slice after case folding, indicator refanging
   or Markdown parsing. Use chunk-local offsets and retain the parent source.
3. Cover named organizations, infrastructure, software and actors. Distinguish
   a victim organization from a place, software from its operator and a
   service from a bare indicator. A denial can contain genuine mentions
   without supporting the relationship. Preserve parser bounds and count
   truncations. Keep candidate-only surfaces out of ordinary mention indexing
   unless the recognizer independently finds them.
4. Score exact typed spans one-to-one by revision, start, end and type.
   Report micro and per-class precision, recall and F1, boundary errors,
   wrong types and misses. Use independent span annotations for this measure.
   Where only names are labeled, keep name coverage separate. Never invent
   gold offsets by searching for a label in the passage. If the baseline
   exposes no spans, mark its span score unavailable. Use the shared
   name diagnostic for a paired comparison and a preregistered absolute
   target for the new span measure.

### P2 · Resolve both endpoints before emitting a directed candidate

1. Use a consistent typed key for ingestion, lookup, graph reads, restart
   and an explicitly requested index rebuild. Preserve the
   [resolver's lookup order](../../src/zettelforge/alias_resolver.py),
   including configured TypeDB, operator overrides, bundled mappings and
   offline fallback. Record resolver settings and vocabulary hashes. Freeze
   a scoring crosswalk for actor and software families. Report fine-grained
   type errors even where two types share a lookup bucket.
2. A resolution records its mention reference, typed key or null, scope,
   method, outcome and reason. Distinguish unique canonical matches,
   source-local matches, ambiguity and unknown names. Bind a local alias
   to an explicit definition in the same authorized source revision.
   Preserve the definition span. Never add it to the global alias map.
3. Abstain on ties, contradictory definitions, incomplete endpoints or
   disallowed type pairings. Co-mention and popularity cannot resolve a tie.
   Keep unresolved mentions inspectable within scope and count reasons.
   Compare typed, scoped keys for self-links. Identical text can refer to
   different entities.
4. Bind each suggestion to two ordered mention references, predicate,
   statement mode (reported action or capability), supporting passage,
   note ID, digest, method and marking. Check all spans against the same
   revision. Preserve [assertion priority](../../src/zettelforge/memory_manager.py)
   and separate source provenance. Count aliases of one claim once. Never
   silently convert a capability to an observation during deduplication.
5. Test resolution on gold mentions first, then on raw reports. Report
   correct links, wrong links, ambiguity, unknowns, incorrect merges,
   split identities and correctly declined unknowns by endpoint role.
   Divide gold triples with both typed identities correctly recovered in
   order by all eligible gold triples. Include missed endpoints in the
   denominator, even when no edge was proposed.

### P3 · Require independent relationship judgments

Use [blinded review and adjudication](review-protocol.md) on fresh authorized
public reports. Pool the suggestions visible from both versions. Separately
annotate a sample of reports before seeing predictions, including reports
where neither version emits an edge. Measure all four predicates (`USES`,
`TARGETS`, `EXPLOITS` and `ATTRIBUTED_TO`). Report capabilities separately.

Publish supported and incorrect counts, review coverage, disagreement,
uncertainty, recall, abstention and review workload. Keep strict source
assertions, candidate edges and challenge cases separate. The
[analyst search pilot](../../benchmarks/qualification/PROTOCOL.md#blinded-analyst-study)
answers a different question and cannot supply relationship judgments.

## Regression fixtures

| Case | Expected outcome |
|---|---|
| Repeated names, Unicode, link labels and defanged indicators | Recover original text and offsets before and after SQLite reopen. |
| Fancy Bear, APT-28 and APT28 under default mappings | One actor identity. Test custom overrides separately. A lookup alias alone does not prove recognition. |
| A vendor and a tool share a name | Retain distinct typed keys. Abstain when context cannot resolve the role. |
| Two reports define the same nickname differently | Keep both local bindings isolated. A third report inherits neither. |
| A passive sentence names the tool first | The group is the subject of `USES`. Reversing the endpoints fails the judgment. |
| A table describes a capability and a later sentence denies execution | Retain capability only. Neither passage supports an observed action. |
| A note changes during ingestion, expires, is superseded or is deleted | Recheck source identity and current access at commit and read time. Never return stale evidence. |
| A report has no supported edges, fenced examples or a truncated tail | Count abstentions and truncations. Retain the report in the recall sample. |
| Duplicate reviewers, incomplete votes or confirmation overlap | Reject invalid inputs. Withhold qualification for missing or contaminated evidence. |

## Evaluation and acceptance

On development data, compare v2.13.0, recognition only, recognition plus
resolution, then the full system in isolated stores. Keep other settings
fixed. Use just the frozen baseline and one candidate for confirmation.
For every missed reference triple report the first observed failure in
recognition, typing, linking, predicate or direction, abstention or persistence.
Report extra predictions separately.

| Check | Proposed acceptance rule |
|---|---|
| Recognition | Improve aggregate name hits across the five priority classes under the unchanged diagnostic. Report each class and preserve attack-pattern and vulnerability hits. Meet the independent typed-span F1 target. |
| Resolution | Exceed 4/243 on the original both-name diagnostic. Improve independently labeled ordered endpoint coverage. Pass all alias, collision and unknown-name fixtures. |
| Directed matches | Preserve AZERG passages, mappings, normalization and direction. Require a correct candidate match, 108/108 passages retained, zero explicit negative hits and zero invalid bindings. Keep alias-expanded scores separate. |
| Precision | Complete the independent confirmation pool. Meet the preregistered absolute precision lower bound, recall and coverage floors, and paired change limits. Unavailable required bounds leave qualification open. |
| Continuity | Preserve 32 invariant checks, 100 access decisions, 20 journal checks, 49 time pairs and 19 MCP checks. Keep candidates out of ranked graph retrieval, Neo4j export and automatic Decision Memory writes. |
| Cost | Measure ingestion time, query p95, index growth, suggestions per report and analyst review time against frozen workload and hardware budgets. |

## Implementation deliverables

- Offline recognition and linking with regression fixtures and a compatibility
  plan. No automatic backfill, alias rewriting or promotion to assertions.
- A supplemental relationship evaluation with input validation, a reproducible
  command, offline known-answer tests and aggregate-only results. Preserve
  the existing 16-track inventories and historical comparisons.
- Use per-version capabilities in [ATT&CK](../../benchmarks/qualification/attack_relations.py),
  [MCP](../../benchmarks/qualification/decision_mcp.py), the [runner](../../benchmarks/qualification/run.py)
  and [comparison](../../benchmarks/qualification/compare.py). When v2.13.0
  becomes the baseline, reproduce its 84/158, 19/19 and failed AZERG check.
  Changing version constants alone can disable those measurements.
- Rerun the paired suite and supplemental probes. Publish failures, costs,
  unavailable inputs, a per-stage error analysis and updated operator guidance.

**Current status** · Independent precision remains unverified. Deployment
owners must set operating thresholds and confirmation size before evaluation.
Missing evidence or budgets keep [Spec 004 qualification](../004-independent-benchmarks/spec.md)
open. No Spec 008 implementation, independent study or release is claimed here.
