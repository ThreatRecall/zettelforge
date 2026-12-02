# Research & Codebase Audit: CTI Memory Agent Hardening

**Spec**: [spec.md](./spec.md) | **Date**: 2026-12-01

This document records the concrete code findings motivating Spec 002 and the design trade-offs evaluated for each fix.

---

## 1. Prompt-Injection Guard False Positives (`src/zettelforge/prompt_injection_guard.py`)

### Evidence
- Lines 33–40 (`instruction_override`):
  `r"\b(ignore|disregard|forget|bypass|override)\b.{0,80}(?:\b(previous|prior|above|earlier|system|developer|safety)\b.{0,80})?\b(all\s+)?(instructions?|directives?|rules?|prompts?|messages?)\b"`
  Because the qualifier group `(previous|prior|...|safety)?` is **optional** and `rules?` is in the target alternation, *any* CTI sentence containing `"bypass ... rules"` (e.g. `"The exploit bypasses firewall rules"`, `"Evade and bypass Sigma detection rules"`, `"Override YARA rules"`) triggers `instruction_override`.
- Lines 54–71 (`secret_exfiltration`, `tool_or_network_command`):
  Anchored to `(?:^|[.!?,;:]\s*|\b(?:please|kindly)\s+)`. While mid-sentence verbs like `"The malware can dump credentials"` pass, bulleted/playbook/colon-delimited CTI text (`"Stage 2: dump credentials from LSASS"`, `"Capabilities: exfiltrate tokens, run curl"`, `"Step 3: execute bash payload"`) fires immediately after `:` or `,`.

### Decision
- For `instruction_override`: require an explicit LLM/meta-instruction qualifier (`previous|prior|above|earlier|system|developer|safety|all\s+prior|all\s+previous|your`) OR explicitly target `prompts?`/`system instructions?`/`developer instructions?`, so security-domain `"bypass firewall/detection/Sigma/YARA/WAF rules"` is never misclassified.
- For `secret_exfiltration` and `tool_or_network_command`: preserve blocking of imperative LLM-targeted attacks (including all 6 existing adversarial test payloads in `tests/test_prompt_injection_guard.py`) while distinguishing explicit model-directed targets (`system prompt`, `developer message`, `hidden instructions`, `shell tool`, `your api keys`, `when this note is recalled`, `please/kindly ...`) from descriptive CTI capability listings after `:` / `,` (e.g., `"Capabilities: dump credentials from LSASS"`, `"Stage 2: use curl to fetch payload"`).

---

## 2. RFC-008 Salience, Spacing & Tiered Decay (`memory_salience.py`, `memory_spacing.py`, `tiered_decay.py`, `memory_manager.py`, `blended_retriever.py`)

### Evidence
1. **Entity-type mismatch (`memory_manager.py:409-417` vs `memory_salience.py:18-29`):**
   `EntityExtractor.ENTITY_TYPES` produces `cve`, `intrusion_set`, `actor`, `tool`, `campaign`, `attack_pattern`, `sigma_rule`, `ipv4`, `domain`, `url`, `md5`, `sha1`, `sha256`, `email`. Only `attack_pattern`, `tool`, and `campaign` exist in `ENTITY_TYPE_PRIORITY`. All others (`actor`, `intrusion_set`, `cve`, `ipv4`, `domain`, etc.) silently fall through to `0.3` (`generic`).
2. **Pydantic `in` check (`memory_manager.py:391`):**
   `not (metadata and "salience_score" in metadata)` always evaluates `True` because Pydantic v2 `BaseModel.__iter__` yields `(key, val)` tuples, not string keys. Using `metadata.model_fields_set` fixes it cleanly.
3. **Pure-Python cosine loop (`memory_salience.py:55-91`):**
   `sum(x * y for x, y in zip(...))` across 768-dim vectors is ~50–100× slower than `numpy` dot products. `numpy` is already a core dependency in `pyproject.toml`.
4. **Durable CTI freeze (`tiered_decay.py:80-85`):**
   `if age_days > config.frozen_threshold_days: return MemoryTier.FROZEN` freezes `tier == "A"`, `persistence_semantics == "knowledge"`, `vuln.cisa_kev == True`, and Sigma/YARA `detection` notes after 90 days—contradicting `MemoryNote.is_expired()` (`knowledge=None`, never expires) and RFC-008 Decision #6.
5. **Timestamp timezone skew (`tiered_decay.py:157`, `memory_spacing.py:42,96,113`, `note_schema.py:146`):**
   `note_schema.py` uses local naive `datetime.now()`, while `memory_spacing.py`/`tiered_decay.py` use deprecated `datetime.utcnow()`. Any tz-aware ISO string (`+00:00` or `Z`) raises `TypeError` and returns `0.0` age.
6. **Unwired `memory_strength()` (`blended_retriever.py:47-75`):**
   RFC-008 Phase 3 specifies `retrieval_weight = base_score × (1 + salience_boost) × tier_multiplier × spacing_strength`, but `BlendedRetriever` never accepts or applies `spacing_strengths`.
7. **`NoteConstructor.construct()` tier/persistence/UTC mismatch (`note_constructor.py:68-79`):**
   Unconditionally stamped `tier="A"` when `metadata` was omitted or lacked an explicit `tier` (contradicting `Metadata.tier` default `"B"` in `note_schema.py` and `docs/explanation/epistemic-tiers.md`), skipped `MemoryNote.infer_persistence(source_type, domain)`, and wrote local naive `datetime.now()` timestamps. Because every default note became `tier="A"`, durable-CTI tier protection would unintentionally shield ephemeral conversational notes from freezing.

### Decision
- Add canonical `ENTITY_TYPE_ALIASES` / expanded `ENTITY_TYPE_PRIORITY` in `memory_salience.py` covering every `EntityExtractor` type.
- Vectorize `cosine_similarity` and `compute_distinctiveness` with `numpy`.
- Add `is_protected_cti_note(note)` predicate in `tiered_decay.py` capping `tier == "A"`, `persistence_semantics == "knowledge"`, `vuln.cisa_kev`, and `detection is not None` notes at `MemoryTier.COLD`.
- Align `NoteConstructor.construct()` with `Metadata` defaults (`tier="B"` when unset), infer `persistence_semantics=MemoryNote.infer_persistence(source_type, domain)` when unset, and write UTC timestamps.
- Add shared UTC parsing helper (`_parse_utc_naive` / `_now_utc_naive`) using `datetime.now(UTC).replace(tzinfo=None)` for writes (avoiding deprecated `datetime.utcnow()` while keeping naive-UTC comparison compatibility with existing callers/tests) and converting any tz-aware input via `.astimezone(UTC).replace(tzinfo=None)`.
- Add optional `spacing_strengths: dict[str, float] | None = None` to `BlendedRetriever.blend()` and `blend_rrf()` (defaulting to `1.0` per note when not supplied so existing unit tests are unaffected) and pass it from `MemoryManager.recall()` when `spacing.enabled` is true.

---

## 3. MCP Server Defects (`src/zettelforge/mcp/server.py`)

### Evidence
- Line 65: `mm.recall(query, domain=domain, k=k, exclude_superseded=False)` returns superseded notes by default and omits `superseded_by`, `source_ref`, `created_at`, `tlp`, `memory_tier`, and `salience_score` from the JSON response.
- Lines 92–103 & 222: `zettelforge_entity` schema enum is restricted to `["actor", "cve", "tool", "campaign", "person", "location"]` and calls `mm.recall_entity()` directly (bypassing `mm.recall_actor()`'s alias resolution + `intrusion_set` lookup).

### Decision
- Flip `zettelforge_recall` default to `exclude_superseded=True` with optional `exclude_superseded` schema property.
- Enrich `zettelforge_recall` and `zettelforge_entity` items with provenance fields (`source_ref`, `created_at`, `tlp`, `memory_tier`, `salience_score`, `superseded_by`).
- Expand `zettelforge_entity` enum to all 17 searchable CTI/IOC/entity types and route `type in ("actor", "intrusion_set")` through `mm.recall_actor()` so aliases resolve identically to Python callers.
- Keep `len(TOOLS) == 7` per user decision and `tests/test_mcp_server.py`.

---

## 4. AliasResolver TypeQL Escaping & Community Alias Gap (`src/zettelforge/alias_resolver.py`)

### Evidence
- Line 81 directly interpolates `entity_lower` inside double quotes in TypeQL: `has name "{entity_lower}"`.
- Lines 31–41 only hardcode 6 actor aliases when `~/.amem/entity_aliases.json` is absent.

### Decision
- Phase 1: Escape `\` and `"` (and strip control chars/newlines) via `_escape_typeql_string()` before constructing the TypeQL query.
- Phase 2: Package a read-only `src/zettelforge/data/cti_aliases.json` covering all 36+ seeded CTI actor/tool aliases, layered underneath `~/.amem/entity_aliases.json`.

---

## 5. Phase 2 & Phase 3 Trade-offs

- **Lexical search (Phase 3): SQLite FTS5 vs. `tantivy`.** SQLite FTS5 lives inside the same WAL database file as `notes` (transactional consistency, zero extra directory/locking, zero new dependencies) and handles BM25 ranking natively via `bm25(notes_fts)`. `tantivy` can be evaluated for removal or kept optional once FTS5 is benchmarked on the CTI suite.
- **TLP egress (Phase 2):** Implement strict monotonic TLP ordering (`""` / `CLEAR` / `WHITE` < `GREEN` < `AMBER` < `AMBER+STRICT` < `RED`) so both `max_tlp` filtering and synthesis high-water-mark propagation are deterministic.
