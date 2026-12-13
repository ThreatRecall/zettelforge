---
title: "Resolve Threat Actor Aliases"
description: "Resolve actor and software names offline, check dated mentions and explicit source claims, and reproduce the bundled MITRE ATT&CK vocabulary."
diataxis_type: "how-to"
audience: "CTI analysts, platform engineers configuring entity resolution"
tags: [alias-resolver, entity-resolution, typedb, threat-actor, cti]
last_updated: "2026-12-12"
version: "2.11.0"
---

# Resolve Threat Actor Aliases

Use an alias to find notes about the same actor or software family. The bundled names work offline in SQLite mode. The published v2.10.0 package includes 106 curated MITRE/MISP mappings. The v2.11.0 source candidate also includes a filtered vocabulary from MITRE ATT&CK® Enterprise 20.1. The new technique helpers and relationship evidence fields below require that source version.

## Look up an actor or tool

With ZettelForge installed, open the store you want to search. Use a TLP ceiling appropriate to your investigation.

```python
from zettelforge.memory_manager import MemoryManager

mm = MemoryManager()
notes = mm.recall_actor("Fancy Bear", k=5, max_tlp="GREEN")
for note in notes:
    print(note.id)
```

To inspect a lookup without saving a note, compare the canonical name with the key used for indexing.

```python
from zettelforge.alias_resolver import AliasResolver

resolver = AliasResolver()
print(resolver.resolve("actor", "Fancy Bear"))               # apt28
print(resolver.resolve("actor", "Lazarus Group"))            # lazarus
print(resolver.resolve("tool", "CS Beacon"))                 # cobalt strike
print(resolver.resolve_for_index("actor", "BRONZE PRESIDENT"))  # mustang-panda
print(resolver.resolve_for_index("tool", "CrashOverride"))   # industroyer
print(resolver.resolve_for_index("actor", "APT-10"))         # apt10
```

These examples assume the default mappings. Lookup ignores case and tries space and hyphen variants. Unknown names retain their spelling in lowercase after trimming. The index uses hyphens for spaces in multiword actor and software names.

## Set a local override

Merge your mappings into `entity_aliases.json` in the data directory (`AMEM_DATA_DIR` or `~/.amem` by default). For example, to let analysts search by an internal nickname, add a mapping under `actor`.

```json
{
  "actor": {"case team violet": "apt28"},
  "tool": {"internal beacon label": "cobalt strike"}
}
```

Create a new `AliasResolver` or `MemoryManager` after editing the file. Check that `AliasResolver().resolve("actor", "Case Team Violet")` returns `apt28`. An override changes lookup and the mapping of recognized mentions. An unfamiliar nickname appearing in free text still needs an extraction rule before it can be indexed automatically.

When checking a suggested relationship, locate each name in the original
passage first. Then check the type and identity returned by lookup.
A successful lookup of a supplied alias does not establish that the
indexer recognized the name in the report. The proposed
[independent review](judge-relationship-precision.md) measures these
steps separately.

The resolver tries the following sources in order.

1. An `alias-of` relation in TypeDB when the Enterprise backend is available.
2. Local overrides in the matching entity bucket.
3. The curated `cti_aliases.json` mappings (85 actor and 21 tool aliases).
4. Unambiguous names in the bundled Enterprise vocabulary, preserving established local keys where possible.
5. The lowercase input.

The local resolver groups intrusion sets and threat actors under `actor` and malware under `tool` unless a more specific bucket exists. The additional vocabulary excludes short labels, selected ordinary words and ambiguous names from automatic matching. An alias match alone cannot establish attribution.

## Check dates and source claims

To see what the deterministic extractor recognizes, try a date in context.

```python
from zettelforge.entity_indexer import EntityExtractor

text = "In 2019, then 2024-02-29 and 5 Apr 2024."
print(EntityExtractor().extract_regex(text)["temporal"])
# ['2019', '2024-02-29', '5 apr 2024']
```

The calendar matcher accepts years from 1900 through 2099. It checks ISO calendar dates, English month and year expressions, and English dates in either day or month order. A year alone requires a cue such as `in`, `during` or `since`. Invalid dates and years embedded in CVE IDs are skipped. A `temporal` mention records the wording in the note. Event times and relationship validity still require separate evidence.

For new notes in `cti` and `threat_intel`, the graph records direct claims when a complete affirmative statement has two recognized endpoints. For example, the sentence “Fancy Bear used CS Beacon.” supports a directed `USES` claim.

| Relationship | Source | Destination |
| --- | --- | --- |
| `USES` | Actor, intrusion set, campaign or tool | Tool or technique ID |
| `TARGETS` | Actor, intrusion set, campaign or tool | Recognized location |
| `EXPLOITS` | Actor, intrusion set, campaign or tool | CVE |
| `ATTRIBUTED_TO` | Campaign or tool | Actor or intrusion set |

Questions, negations, speculative wording and ambiguous lists of subjects are skipped by this rule. Co-mentions can still appear as discovery links. An asserted edge records what the source said and requires independent verification. In v2.13.0 [additional suggestions](review-relationships.md) carry `edge_type="candidate"` and their own extraction method. They require separate review.

Use the source note ID and character offsets to check the evidence. In this example, `mm` is the manager opened above. Retrieve the authorized original note by its ID and use `note.content.raw[start:end]` to inspect the statement. The end offset is exclusive.

```python
for edge in mm.get_entity_relationships("actor", "APT28", max_tlp="GREEN"):
    props = edge.get("edge_properties") or {}
    if edge.get("edge_type") == "asserted" and props.get("method") == "explicit_text":
        start, end = props["evidence_start"], props["evidence_end"]
        print(edge["note_id"], edge["relationship"], start, end)
```

**Existing notes.** Upgrading or changing aliases does not automatically re-extract historical notes or create missing graph claims. Lookups can find existing keys, but older notes may lack the new mentions and evidence offsets. A vector index rebuild alone cannot add these. For a historical comparison, ingest authorized original sources into a separate store with the same markings and source references.

## Reproduce the offline vocabulary

The [pinned Enterprise ATT&CK 20.1 bundle](https://raw.githubusercontent.com/mitre-attack/attack-stix-data/f59b03ecf828579d5f9e93683ce25b7e2e5fd9d7/enterprise-attack/enterprise-attack-20.1.json) supplies 178 active intrusion sets, 95 tools, 747 malware entries and 706 technique titles. The generated file stores names, aliases, technique IDs and provenance. The builder skips revoked and deprecated records and discards descriptions, procedures and relationships. No benchmark labels are used.

Save the linked file as `enterprise-attack-20.1.json` without changing its bytes. From the repository root, use Python 3.11 or later and a new output path. The builder works offline, verifies the pinned SHA-256 before parsing and refuses to overwrite an existing file.

```bash
python scripts/build_cti_vocabulary.py enterprise-attack-20.1.json rebuilt-names.json
python -c "from pathlib import Path; import hashlib; print(hashlib.sha256(Path('rebuilt-names.json').read_bytes()).hexdigest())"
```

The expected SHA-256 of `src/zettelforge/data/enterprise_names.json` with LF line endings is `3504648e02d1b8031af03242cb2b4be3f6e66cfa66fc56bb1178fafe2d8b9de8`. Keep `src/zettelforge/data/MITRE-ATTACK-LICENSE.txt` with redistributed copies. See the [upstream license](https://github.com/mitre-attack/attack-stix-data/blob/f59b03ecf828579d5f9e93683ce25b7e2e5fd9d7/LICENSE.txt).

© 2026 The MITRE Corporation. This work is reproduced and distributed with the permission of The MITRE Corporation.

## LLM Quick Reference

- Use `AliasResolver.resolve()` for the canonical name and `resolve_for_index()` for the stored key.
- Use `MemoryManager.recall_actor()` with an appropriate `max_tlp` to look up authorized notes.
- Use `technique_name()` and `is_technique_name()` from `zettelforge.cti_vocabulary` for complete technique IDs and titles respectively.
- Check `edge_type`, `method`, the source note and the evidence span before reporting a source claim.
