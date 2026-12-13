---
title: Judge relationship precision
description: Prepare a blinded review, check both endpoints and score relationship suggestions with a worked example.
diataxis_type: how-to
last_updated: "2026-12-12"
---

# Judge relationship precision

A suggestion can quote the right sentence and still reverse the actor
and tool. This guide helps two analysts check the meaning of each proposed
relationship independently.

!!! info "Proposed study under Spec 008"
    [Spec 008](https://github.com/ThreatRecall/zettelforge/blob/master/specs/008-entity-resolution-precision/spec.md)
    describes future product changes and evaluation. You can use the
    worksheet manually today. Independent precision remains **unverified**.
    The v2.13.0 benchmark runner has no importer for this worksheet.

## 1. Prepare a blind review

The study coordinator chooses authorized reports independently of the
systems' predictions. Reserve new report families for confirmation. Have
analysts annotate a random subset from the original text before anyone
shows them predictions. Include reports that yield no suggestions. This
separate reference set lets you measure what the systems missed.

Run both frozen versions with the same scope and source snapshots. Pool the
[stored suggestions](review-relationships.md) from each and assign random
item IDs. Show each shared proposal once. Keep different directions, modes
and citations separate. Store the mapping to versions privately.

Give two independent reviewers the same authorized evidence in different
random orders. Include the proposed subject and object with their types,
the predicate, whether it describes an action or capability, the quotation
and enough surrounding context to interpret it. Hide rank, extraction
method, version, benchmark labels and other votes.

## 2. Check each proposal

[Download the blank review worksheet](../assets/relationship-review.csv).
Each reviewer uses a separate copy with opaque item and reviewer IDs. Keep
completed files in the authorized study environment. Do not put source
text, case identifiers or reviewer names in the worksheet.

For an accessible item set `status` to `complete`. Answer each field with
`yes` or `no`.

| Check | What the reviewer should decide |
|---|---|
| Subject identity and type | Does the proposed subject identify the named entity? Does its type fit this use of the name? |
| Object identity and type | Is the object the right entity and type? Check [local aliases](resolve-aliases.md) and distinguish similarly named services, organizations and software. |
| Direction | Is the named actor or program on the correct side of the relationship, including in passive voice? |
| Predicate | Does the passage support this specific relationship? Mentioning an actor beside a tool is insufficient. |
| Mode | Does the proposal distinguish what could happen from what the source reports happened? |
| Support | Does the exact passage support the complete claim when read in context? Check denials, corrections and uncertainty. |

Use `reason=ok` only for eight yes votes. Otherwise select the primary
problem from `identity`, `type`, `direction`, `predicate`, `mode`,
`unsupported` or `ambiguous`. Keep every field. Mark an unreadable or
inaccessible packet `blocked` in both `status` and `reason` and leave its
judgments empty. A readable passage that fails to support a claim receives
a negative judgment.

## 3. Check a fictional example

> The AmberMoth utility was used by the North Kite group. AmberMoth can
> list files. Investigators ruled out use by the South Kite group.

| Proposed reading | Decision |
|---|---|
| North Kite used AmberMoth. | Supported if the named group and utility are correctly identified and typed. |
| AmberMoth used North Kite. | Reject the reversed direction. |
| AmberMoth listed files in this incident. | Reject the change from capability to observed action. |
| South Kite used AmberMoth. | Reject the claim because the source explicitly rules it out. |

Seal both worksheets before comparing them. Count agreement before
adjudication. A third independent reviewer resolves each disagreement
without knowing the system. Keep the original votes and the final decision.

## 4. Calculate precision and disclose gaps

Suppose a system returned four suggestions. Three have final judgments
and two are fully supported. The remaining item is blocked.

| Measure | Calculation | Result |
|---|---|---:|
| Precision among judged suggestions | 2 ÷ 3 | 66.7% |
| Review coverage | 3 ÷ 4 | 75% |
| Possible precision over the whole set | 2 ÷ 4 through 3 ÷ 4 | 50–75% |

These are illustrative counts. The range describes the missing judgment.
It does not measure sampling uncertainty. The study is incomplete. With
no judged predictions, report precision as **undefined**. Never infer
perfect precision from a system that abstains.

For sampling, private records, uncertainty and the acceptance decision,
use the [full review protocol](https://github.com/ThreatRecall/zettelforge/blob/master/specs/008-entity-resolution-precision/review-protocol.md).
The [current public results](../reference/qualification.md) remain separate.
Review judgments never authorize a write to [Decision Memory](../reference/decision-memory.md).
