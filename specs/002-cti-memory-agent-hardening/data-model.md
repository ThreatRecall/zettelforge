# Data Model & Contracts: CTI Memory Agent Hardening

**Spec**: [spec.md](./spec.md) | **Date**: 2026-12-01

---

## Phase 1 (No SQLite Schema Migration)

### 1. Salience Entity Priority Map (`zettelforge.memory_salience`)

Normalize all `EntityExtractor` keys onto the CTI priority scale without breaking existing STIX-named callers:

| Extractor / STIX Entity Type | Priority | Rationale |
|:-----------------------------|:---------|:----------|
| `threat_actor`, `actor`, `intrusion_set` | `1.0` | Adversary identity — highest CTI signal |
| `malware` | `0.9` | Malware families & implants |
| `vulnerability`, `cve` | `0.85` | Exploited / tracked vulnerabilities |
| `attack_pattern` | `0.8` | MITRE ATT&CK techniques |
| `infrastructure`, `ipv4`, `ipv6`, `domain`, `url`, `md5`, `sha1`, `sha256`, `email`, `sigma_rule`, `yara_rule` | `0.75` | Technical IOCs & detection rules |
| `tool` | `0.7` | Dual-use & offensive tooling |
| `campaign` | `0.65` | Named threat campaigns |
| `industry`, `geopolitical`, `organization`, `location` | `0.5` | Victimology & geopolitical context |
| `person`, `event`, `activity`, `temporal`, `generic` (fallback) | `0.3` | Conversational / uncategorized entities |

### 2. Durable CTI Decay Protection Predicate (`zettelforge.tiered_decay`)

```python
def is_protected_cti_note(note: MemoryNote) -> bool:
    """Return True if a note holds authoritative or durable CTI knowledge
    that must cap at COLD rather than auto-freezing to FROZEN."""
    meta = note.metadata
    if (meta.tier or "").upper() == "A":
        return True
    if (meta.persistence_semantics or "").lower() == "knowledge":
        return True
    if meta.vuln is not None and meta.vuln.cisa_kev:
        return True
    if meta.detection is not None:
        return True
    return False
```

When `compute_tier(note, config)` would otherwise return `MemoryTier.FROZEN`, if `is_protected_cti_note(note)` is `True`, it returns `MemoryTier.COLD` (`0.1` multiplier — lower priority than active `HOT`/`WARM` intel, but never invisible to `recall()`).

### 3. UTC Timestamp Normalization Contract

All internal timestamp writes use UTC without timezone drift:
- Writer helper: `datetime.now(UTC).replace(tzinfo=None).isoformat()` (avoids deprecated `datetime.utcnow()`, stays compatible with existing naive-UTC callers and SQLite string sorting).
- Parser helper `_parse_utc(timestamp: str) -> datetime`:
  - Accepts trailing `"Z"` (`fromisoformat` in Python 3.11+ handles `"Z"`).
  - If `dt.tzinfo is not None`: convert via `dt.astimezone(UTC).replace(tzinfo=None)`.
  - If `dt.tzinfo is None`: treat as UTC directly.
  - Computes `max(0.0, (now_utc - dt).total_seconds() / 86400.0)` so minor clock skew never produces negative age.

### 4. RFC-008 Blended Retrieval Score Formula (`zettelforge.blended_retriever`)

For every eligible note (tier multiplier > `0.0`):

```text
salience_boost = (salience_score - 0.5) * salience_weight
final_score    = base_score * (1.0 + salience_boost) * tier_multiplier * spacing_strength
```

Where `spacing_strength` defaults to `1.0` when `spacing_strengths` is `None` (preserving backward compatibility) and equals `memory_strength(note, spacing_cfg)` when supplied by `MemoryManager.recall()`.

---

## Phase 2 (Planned)

### TLP Ordering Hierarchy

```text
"" (unmarked) = 0
WHITE / CLEAR = 1
GREEN         = 2
AMBER         = 3
AMBER+STRICT  = 4
RED           = 5
```

- `max_tlp` filter allows notes where `tlp_rank(note.metadata.tlp) <= tlp_rank(max_tlp)`.
- Synthesis `metadata.tlp` equals the maximum TLP marking among all notes passed into the synthesis context.
- Cloud egress (`litellm`) blocks notes with `tlp_rank >= 4` (`AMBER+STRICT`, `RED`) by default.

---

## Phase 3 (Planned)

### SQLite FTS5 Virtual Table (`notes_fts`)

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    note_id UNINDEXED,
    raw_content,
    context,
    entities,
    tokenize='unicode61 tokenchars ''-._:/\\'''
);
```

Custom `tokenchars` preserve CVEs (`CVE-2024-3094`), ATT&CK IDs (`T1059.001`), IPs, domains, file paths, and registry keys as intact searchable tokens.
