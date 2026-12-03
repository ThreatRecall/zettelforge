---
title: "Resolve Threat Actor Aliases"
description: "Use AliasResolver to map threat actor and tool aliases (Fancy Bear, Pawn Storm, Midnight Blizzard, CS Beacon) to canonical names via 106 bundled MITRE/MISP mappings, user overrides, and optional TypeDB."
diataxis_type: "how-to"
audience: "CTI analysts, platform engineers configuring entity resolution"
tags: [alias-resolver, entity-resolution, typedb, threat-actor, cti]
last_updated: "2026-12-02"
version: "2.9.0"
---

# Resolve Threat Actor Aliases

Map threat actor and tool aliases to canonical names automatically. ZettelForge's `AliasResolver` ships with **106 bundled MITRE ATT&CK / MISP mappings** (`85` threat actor + `21` tool) in `src/zettelforge/data/cti_aliases.json`, layered beneath user overrides in `~/.amem/entity_aliases.json` and optional TypeDB `alias-of` relations (Enterprise). Zero external services are required in default SQLite mode.

## Prerequisites

- ZettelForge installed (`pip install zettelforge`)
- TypeDB running (optional — Enterprise only; the bundled catalog + local JSON overrides work out of the box)

## Steps

### 1. Observe automatic alias resolution via `recall_actor()`

```python
from zettelforge.memory_manager import MemoryManager

mm = MemoryManager()

# "Fancy Bear" resolves to "apt28" internally
notes = mm.recall_actor("Fancy Bear", k=5)

print(f"Found {len(notes)} notes for Fancy Bear (resolved to apt28)")
for note in notes:
    print(f"  {note.id}: {note.content.raw[:80]}")
```

All query methods resolve aliases before lookup. These queries return identical results:

```python
mm.recall_actor("Fancy Bear")      # resolves -> apt28
mm.recall_actor("Pawn Storm")      # resolves -> apt28
mm.recall_actor("Forest Blizzard") # resolves -> apt28
mm.recall_actor("APT28")           # already canonical
```

### 2. Use AliasResolver directly

```python
from zettelforge.alias_resolver import AliasResolver

resolver = AliasResolver()

# Actor aliases
print(resolver.resolve("actor", "Fancy Bear"))       # "apt28"
print(resolver.resolve("actor", "Cozy Bear"))        # "apt29"
print(resolver.resolve("actor", "Hidden Cobra"))     # "lazarus"
print(resolver.resolve("actor", "Bronze Silhouette"))# "volt typhoon"
print(resolver.resolve("actor", "Scattered Spider")) # "scattered spider" / canonical

# Tool aliases
print(resolver.resolve("tool", "CS Beacon"))         # "cobalt strike"
print(resolver.resolve("tool", "MSF"))               # "metasploit"

# Unknown entities pass through unchanged
print(resolver.resolve("actor", "NewGroup42"))       # "newgroup42"
```

> [!NOTE]
> Resolution is case-insensitive with space/hyphen normalization. `"Fancy Bear"`, `"fancy-bear"`, and `"FANCY BEAR"` all resolve to `"apt28"`.

### 3. View bundled MITRE/MISP alias mappings (106 entries)

Starting in v2.9.0, `src/zettelforge/data/cti_aliases.json` ships 106 curated MITRE ATT&CK / MISP actor and tool mappings loaded automatically by `AliasResolver` in SQLite/offline mode:

| Canonical | Sample Bundled Aliases |
|-----------|------------------------|
| `apt28` | Fancy Bear, Pawn Storm, Sofacy, Sednit, Strontium, Forest Blizzard |
| `apt29` | Cozy Bear, The Dukes, Nobelium, Midnight Blizzard |
| `lazarus` | Lazarus Group, Hidden Cobra, Zinc, Diamond Sleet *(note: `apt38` is kept distinct from `lazarus`)* |
| `volt typhoon` | Bronze Silhouette, Vanguard Panda |
| `sandworm` | Voodoo Bear, Iridium, Seashell Blizzard |
| `cobalt strike` | CobaltStrike, CS Beacon |

### 4. Add custom aliases via the JSON override file

User-defined aliases live in `~/.amem/entity_aliases.json` and take precedence over the bundled `cti_aliases.json` catalog:

```python
import json
from pathlib import Path

alias_file = Path.home() / ".amem" / "entity_aliases.json"
alias_file.parent.mkdir(parents=True, exist_ok=True)

# Load existing overrides
aliases = {}
if alias_file.exists():
    aliases = json.loads(alias_file.read_text())

# Add custom actor alias
aliases.setdefault("actor", {})
aliases["actor"]["charming kitten"] = "apt35"
aliases["actor"]["phosphorus"] = "apt35"

# Add custom tool alias
aliases.setdefault("tool", {})
aliases["tool"]["sliver c2"] = "sliver"

alias_file.write_text(json.dumps(aliases, indent=2))
print(f"Written to {alias_file}")
```

Verify:

```python
resolver = AliasResolver()  # Loads bundled cti_aliases.json + user overrides
print(resolver.resolve("actor", "Charming Kitten"))  # "apt35"
```

### 5. Seed TypeDB with alias relations (Enterprise)

For Enterprise deployments using TypeDB:

```bash
python -m zettelforge.schema.seed_aliases
```

```
Seeded alias relations into TypeDB.
```

> [!TIP]
> TypeDB alias resolution is queried live on each `resolve()` call (with caching). Adding aliases to TypeDB makes them available immediately without restarting ZettelForge.

### 6. Verify TypeDB alias resolution

```python
from zettelforge.alias_resolver import AliasResolver

resolver = AliasResolver()

# Force TypeDB path (bypasses local JSON)
canonical = resolver._try_typedb_resolve("actor", "fancy bear")
print(f"TypeDB resolved: {canonical}")  # "apt28" or None if TypeDB unavailable
```

> [!WARNING]
> If TypeDB is unreachable, `_try_typedb_resolve()` returns `None` and sets `_typedb_available = False` for the lifetime of that `AliasResolver` instance. The bundled `cti_aliases.json` catalog and `~/.amem/entity_aliases.json` overrides handle all resolution seamlessly offline.

## LLM Quick Reference

**Task**: Map threat actor and tool aliases to canonical names for consistent entity indexing.

**Resolution order**: (1) TypeDB `alias-of` relation query (Enterprise, if configured), (2) user overrides in `~/.amem/entity_aliases.json`, (3) 106 bundled MITRE ATT&CK / MISP mappings (`85` actor + `21` tool) in `src/zettelforge/data/cti_aliases.json` (`apt38` kept distinct from `lazarus`), (4) passthrough (normalized input returned as-is).

**Automatic usage**: All `MemoryManager` methods (`remember()`, `recall()`, `recall_actor()`, `recall_entity()`, `traverse_graph()`, `get_entity_relationships()`) resolve aliases internally before indexing or querying.

**Direct API**: `AliasResolver().resolve(entity_type, entity_value)` returns canonical name as `str`. Entity types: `"actor"`, `"tool"`, `"malware"`.

**Custom aliases**: Write to `~/.amem/entity_aliases.json` with structure `{"actor": {"alias": "canonical"}, "tool": {"alias": "canonical"}}`. User overrides take precedence over bundled mappings; reload by creating a new `AliasResolver()` instance.

**Normalization**: Input is lowercased with space/hyphen normalization before lookup. `"Fancy-Bear"` and `"fancy bear"` are equivalent.
