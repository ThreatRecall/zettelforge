---
title: Review extracted relationships
description: Inspect directed candidates in prose and technique tables, verify the quoted text and keep suggestions separate from analyst decisions.
diataxis_type: how-to
last_updated: "2026-12-14"
version: "2.13.1"
---

# Review extracted relationships

A report says that a program was used by a group. The group belongs on the
left of `USES`, even though its name occurs last. ZettelForge v2.13.1 can
suggest that direction and show which passage it used. A reviewer still
needs to check the report, actor, policy and dates.

## 1. Inspect a passage without storing anything

Run `python -m pip install zettelforge==2.13.1` with Python 3.11+. This example
uses fictional names. No database or model is required.

```python
from zettelforge import extract_relationships

text = "Update. AmberMoth is a backdoor that has been used by APT81 in operations."
edge, = extract_relationships(text)
assert (edge.from_value, edge.relationship, edge.to_value) == (
    "apt81", "USES", "ambermoth"
)
print(edge.from_type, edge.to_type, text[edge.start:edge.end])
```

The helper returns immutable `RelationshipCandidate` values. The endpoint
types are `from_type` and `to_type`. Values are lowercased and spaces become
hyphens. The helper reports surface forms before [alias resolution](resolve-aliases.md).
Offsets are Python character positions including the start and excluding the end.

## 2. Recognize the evidence type

| Graph result | Interpretation |
|---|---|
| `MENTIONED_IN` or `CO_MENTIONED_WITH` | Discovery link. Shared text alone provides no direction. |
| `asserted` with `explicit_text` | A narrow grammar identified a complete source assertion with known endpoints. |
| `candidate` with `directed_text` | The parser proposes a direction from the wording, including passive voice or a reporting clause. |
| `candidate` with `technique_procedure` | A technique table ties a named subject and its described action to an ID. |
| `candidate` with `technique_capability` | The table describes what the subject **can** do. Do not use this as proof that the action occurred. |

The parser can retain the actor in passive observations such as
“APT81 was observed to use AmberMoth.” It skips Markdown fenced blocks
within a note. When ingesting chunks, make sure examples remain inside
a marked block in each chunk. It has no access to surrounding chunks.

The parser also recognizes some named applications, services and actions
listed under a subject heading. A blank line or an unsupported bullet ends
the heading's scope. An affirmative procedure can support a separate
relationship when it names its own object. A capability alone cannot.

A table needs a technique ID, a title and a procedure with its own named
subject. A leading tactic column is optional. Use tabs, pipes or at least
two spaces between columns. The full row is the evidence span. The parser
does not check that an author supplied the correct title or ATT&CK mapping.

```python
row = "T1083  File and Directory Discovery  SkyQuill can list the working directory."
mapping, = extract_relationships(row)
assert mapping.to_type == "attack_pattern" and mapping.to_value == "t1083"
assert mapping.method == "technique_capability"
```

The parser considers English patterns for `USES`, `TARGETS`, `EXPLOITS` and
`ATTRIBUTED_TO`. It skips many titles, uncertain statements, ambiguous
subjects and pronouns. Some unfamiliar names have generic types such as
`entity` or `target`. Named algorithms and protocols can appear as `mechanism`.
One pass returns up to 32 distinct candidates from the first 65,536 characters,
considering complete sentences and rows of at most 1,024 characters. Table
mappings are visited first. Unsupported or rejected text returns no suggestion.
An empty result never demonstrates the absence of a relationship.

## 3. Check a stored suggestion

Use a disposable store for the example below. In an application, authenticate
the reader and select a trusted tenant directory and clearance before retrieval.
Use an authorized local embedding provider. See [offline setup](../reference/memory-manager-api.md).

```python
from hashlib import sha256
from zettelforge import MemoryManager

mm = MemoryManager()
note, _ = mm.remember(text, source_ref="training-note", domain="cti",
                      tlp="GREEN", evolve=False)
try:
    edges = mm.get_entity_relationships("actor", "APT81", max_tlp="GREEN")
    saved, = [e for e in edges if e["note_id"] == note.id and e["edge_type"] == "candidate"]
    props = saved["edge_properties"]
    assert props["source_sha256"] == sha256(note.content.raw.encode()).hexdigest()
    print(note.content.raw[props["evidence_start"]:props["evidence_end"]])
finally:
    mm.flush()
    mm.store.close()
```

For new `cti` and `threat_intel` notes the manager resolves aliases and
deduplicates by directed relation and source. Exact statements take
priority. Each independent source keeps its own evidence. For chunked
ingestion verify against the stored chunk, using that chunk's offsets.

The ordinary `zettelforge_graph` tool shows the review status, note ID,
method, digest and offsets on candidate steps. Paths end at a candidate.
A newly suggested name may exist only in the graph. Ranked graph recall,
shortest paths and the Neo4j relationship export skip candidate edges.
A name introduced only by a candidate also stays out of the Neo4j export.
An independent mention can still create an ordinary node. Full-store exports
require trusted access. A conflicting causal import for the same source and
triple raises `ValueError`. Supply independent provenance or an explicit,
verified assertion.

Current source restrictions still apply. Replacing text, reference, source
type or domain invalidates the stored candidates in SQLite. A changed
document requires a new review. Older notes are not backfilled automatically.

## 4. Review before recording

Read the original passage and surrounding report. Resolve ambiguous names,
check whether the claim is an observation or inference, and verify its dates
and handling restrictions. The digest identifies the source text. It does
not establish whether a claim is true.

If a reviewer accepts a fact, the trusted writer can construct a new
[Fact](../reference/decision-memory.md#input-records) with an explicit reviewer,
source note ID, quote span, effective time and marking. Call `record_note_fact`
on the manager's journal. There is no automatic transfer to the reviewed
graph, and the [decision MCP reader](review-decisions-over-mcp.md) cannot
approve a suggestion. See [what the public benchmark measures](../reference/qualification.md).

## 5. Evaluate a set of suggestions

Checking a single claim helps an investigation. Estimating precision requires
an independently selected report sample, including reports without predictions.
Use the [Spec 008 review guide and blank worksheet](judge-relationship-precision.md)
to separate name errors, wrong endpoints and unsupported claims. This study
is proposed. Its judgments are separate from the decision journal.
