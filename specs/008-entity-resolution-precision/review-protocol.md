# Independent relationship review protocol

This is the study design for [Spec 008](spec.md). The current runner has no
relationship-review importer. The [analyst worksheet](../../docs/assets/relationship-review.csv)
and [review guide](../../docs/how-to/judge-relationship-precision.md) support
a manual pilot. Blank forms and synthetic examples provide no study evidence.

## 1. Freeze what will be judged

**Question.** Of the distinct relationship suggestions shown to an authorized
reader in the target report population, how many are supported as displayed?
A correct reading of a source does not certify that the event happened.

- Write a dated plan naming the report population, source rights, dates,
  languages, eligibility rules, access snapshot, grouping keys, sampling
  seed, type crosswalk, treatment of conflicting reports, review rubric
  and owners. Hash the plan, report revisions, product trees, vocabulary,
  overrides, models and configuration. Keep the key private.
- Start with authorized public data. Use the 25 unjudged AZERG suggestions
  for error analysis or reviewer training only. Keep the original public
  scores unchanged. Exclude development, pilot and related source families
  from confirmation, including syndicated copies and overlapping campaigns,
  investigations and reports. Group related items before splitting.
- For both pilot and confirmation, randomly select complete report clusters
  from each declared population with equal inclusion probability. Include
  reports with zero predictions and record every exclusion. Use pilot yield
  and between-cluster
  variance to choose confirmation size and a minimum number of independent
  clusters. Freeze both versions, supported predicates, thresholds, mandatory
  slices, recall and coverage floors, paired margins, workload and hardware
  before opening a later confirmation set. Do not stop when a score passes.
- Keep curated hard negatives, rare predicates and adversarial fixtures in
  a separate challenge set. Report its outcomes separately from population
  precision. An enriched sample must never inflate the main estimate.

## 2. Build independent reference data

**Source-first annotation.** Randomly choose a prespecified subset of sampled
reports before inspecting output. Two qualified analysts outside development
independently mark all eligible mentions and relationships in the complete
text. A third resolves disagreements. Record exact character spans, types,
canonical or scoped local identities, ordered roles, predicate, mode and
supporting passages. Mark genuinely unknown names and accepted alternative
spellings explicitly. Freeze the annotations before showing predictions.
Keep reports without edges. They identify unsupported predictions and
prevent conditioning recall on the system finding something.

**Prediction review.** Run both systems on identical authorized revisions
in isolated stores. Read back visible candidates under the same access and
time snapshot. Account for failed writes and changed permissions. Keep a
private record of every report and arm, including zero-output runs. Require
successful ingestion and readback of every eligible sampled report in both
arms before a pass. A failed write is never a successful abstention.

Use a distinct review unit for each combination of source revision,
typed subject and object identities in order, predicate, stated mode and
cited passage. Resolve chunk coordinates to the same original passage only
when the mapping is verifiable. Collapse duplicate deliveries within an arm.
Keep distinct revisions, citations, modes and reversed pairs separate. For
identical proposals across arms collect one review and restore membership
to both afterward. Report the duplicate rate. Score strict assertions and
candidates separately even when the same review can serve both.

Give reviewers a neutral rendering of the proposed typed endpoints, direction,
predicate, mode, cited words and authorized surrounding context. Use new
opaque item IDs and randomize order for each reviewer. Hide system, arm,
rank, rule, confidence, benchmark labels and other votes. Keep arm-specific
metadata out of the packet. Judge the same visible claim for both versions.
Check new machine-reported endpoint spans in a separate diagnostic so a
missing legacy field cannot determine the winner.

## 3. Collect and adjudicate votes

Obtain two sealed independent votes on **every** pooled item. Reviewers must
be distinct, authorized and outside the development team. Use separate sessions
or reviewers from the source-first pass. Verify independence and actual
blinding outside the scoring software. Keep only opaque reviewer IDs in
analysis files. Store one [worksheet](../../docs/assets/relationship-review.csv)
per reviewer. Use one row per item with these values.

| Fields | Allowed values and meaning |
|---|---|
| `item_id`, `reviewer_id` | Opaque identifiers unique to the packet item and reviewer. Never include system names. |
| `status` | `complete` for a readable authorized item, `blocked` for inaccessible or corrupt material. Leave judgment fields empty when blocked. |
| `subject_identity`, `subject_type`, `object_identity`, `object_type` | `yes` or `no` for each proposed identity and its type, considering source-local definitions. |
| `direction`, `predicate`, `mode` | `yes` or `no` for who acted on whom, the specific relation and whether the source reports action or capability. |
| `support` | `yes` only if the cited passage in context supports the complete proposal. Mere co-occurrence, ambiguous attribution or a denial cannot support an affirmative edge. |
| `reason` | One primary code from `ok`, `identity`, `type`, `direction`, `predicate`, `mode`, `unsupported`, `ambiguous` or `blocked`. Retain all dimension votes. |

Require `ok` exactly when every dimension passes. A complete but unsupported
claim is incorrect, even when the underlying event is uncertain. A blocked
packet remains missing evidence. Never replace it with an easier example.
Record pre-adjudication exact agreement on the binary decision and each
dimension, with counts and denominators. Send **any** disagreement to a
third distinct, blinded adjudicator. Preserve both original votes, the
resolution and rationale code. An adjudicator cannot overwrite a vote.

## 4. Keep a verifiable private record

The future validator should join the following private records. Store them
outside Git, logs and Pages. No report text, organization identifiers, source
keys, reviewer identities or individual votes belong in published receipts.

| Record | Required information |
|---|---|
| Study | Phase, frozen plan and input hashes, eligible cluster and report counts, arm versions, scope, time and intended sample size |
| Report | Opaque source, revision and cluster IDs, authorization, cutoff, arm status, prediction count, membership in the source-first sample |
| Item | Random ID, source revision, typed proposal, mode, exact passage binding and private arm membership with original graph identifiers |
| Reference | Independent mention spans, typed identities and directed claims for each source-first revision, including empty lists |
| Review | Two original votes, third decision on conflicts, audit of reviewer separation and evidence access |

Fail validation on unknown rows, duplicate votes, mismatched snapshots,
inconsistent counts, invalid offsets, contradictory verdicts, overlap between
phases, a reviewer adjudicating their own item, or a missing membership key.
Never silently drop a missing report, item or judgment. Preserve the original
population count when recording incomplete coverage. Stop disclosure and
follow access policy if eligibility changes during review.

## 5. Compute and report

For each arm let `N` be distinct eligible predictions, `J` completed judgments
after adjudication, and `C` judgments passing **all eight** dimensions.

| Measure | Calculation |
|---|---|
| Judged precision | `C / J`. Show correct, incorrect and unjudged counts. |
| Review coverage | `J / N`. Complete confirmation requires `J = N` with a nonempty denominator. |
| Incomplete-review range | `[C / N, (C + N - J) / N]`. These are worst and best cases for missing judgments, separate from sampling uncertainty. |
| Yield and abstention | Predictions per sampled report and fraction of successfully processed reports with zero predictions. Report failures and truncations separately. |
| End-to-end recall | Distinct supported reference claims recovered divided by all eligible claims on the source-first subset. Match ordered typed identities, predicate, mode and source revision one-to-one. Require adjudicated support from the prediction's own cited passage. Count a claim with multiple valid quotes once. |
| Resolution coverage | Gold pairs for which both reference spans map to the correct typed identities in their respective roles divided by all eligible reference pairs. This test does not require a predicted edge. |

Use null for a zero denominator, including precision when a system emits
nothing. Publish micro totals and counts by predicate, endpoint type,
reported action versus capability, alias use and extraction method. Flag
sparse or unavailable slices. Keep identity resolution on gold mentions
separate from recognition followed by resolution on raw reports.

Use the [existing paired convention](../../benchmarks/qualification/PROTOCOL.md#blinded-analyst-study).
Resample whole independent clusters together for both arms, 2,000 draws
with seed 4. Preserve all reports and multiplicities within a sampled cluster.
Recompute each ratio from summed counts and the candidate-minus-baseline
difference within each draw. Report 2.5th and 97.5th percentiles. Record
undefined draws. With insufficient clusters, an undefined required ratio or
a degenerate all-success or all-failure sample, withhold the affected bound
and any dependent pass. Never substitute zero or silently discard a draw.

Missing independent labels are `unverified`. Incomplete
adjudication or pilot-only evidence is `partial`. A violated check is
`failed` and remains visible alongside missing inputs. Complete measurements
are `measured`. Report each required bound against its frozen target.
An absolute precision result can be reported when the baseline is silent,
but the paired change remains undefined. Production qualification still
requires independent review under [Spec 004](../004-independent-benchmarks/spec.md).
