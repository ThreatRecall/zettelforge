# Tasks: CTI Memory Agent Hardening & Operational Reliability

**Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md) | **Date**: 2026-12-01

---

## Phase 1 (PR 1 — Branch `002-cti-memory-agent-hardening`) — Active

### Setup & Spec Artifacts
- [x] **T001**: Create feature branch `002-cti-memory-agent-hardening` and author Spec-Kit suite (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `contracts/mcp-and-guard-contracts.md`, `tasks.md`, `checklists/requirements.md`).

### Prompt-Injection Guard CTI False-Positive Fix (US1 / FR-001)
- [x] **T002**: Tighten `_PATTERNS` in `src/zettelforge/prompt_injection_guard.py` so descriptive CTI bypasses (`bypass firewall/Sigma/YARA/detection rules`) and bulleted/colon-prefixed TTP descriptions (`Stage 2: dump credentials from LSASS`, `Step 3: execute bash / use curl`) are allowed while all adversarial LLM-injection payloads remain fail-closed.
- [x] **T003**: Add regression tests in `tests/test_prompt_injection_guard.py` covering both adversarial payloads and realistic CTI playbooks/rules/bullets.

### RFC-008 Salience, Spacing, Tiered Decay & Retrieval Wiring (US2 / FR-002..FR-007)
- [x] **T004**: Update `src/zettelforge/memory_salience.py` to map all `EntityExtractor` CTI/IOC types (`actor`, `intrusion_set`, `cve`, `sigma_rule`, `ipv4`, `domain`, `url`, `md5`, `sha1`, `sha256`, `email`, etc.) into `ENTITY_TYPE_PRIORITY` via `resolve_entity_priority()`, vectorize `cosine_similarity()` / `compute_distinctiveness()` with `numpy`, and replace `datetime.utcnow()` with UTC helper.
- [x] **T005**: Update `src/zettelforge/memory_spacing.py`, `src/zettelforge/tiered_decay.py`, `src/zettelforge/note_schema.py`, and `src/zettelforge/note_constructor.py` to normalize naive and timezone-aware ISO 8601 timestamps to UTC cleanly (no `TypeError`, no deprecated `datetime.utcnow()`), align `NoteConstructor` default tier (`"B"`) and `persistence_semantics` inference, and add `is_protected_cti_note()` in `tiered_decay.py` capping `tier == "A"`, `persistence_semantics == "knowledge"`, `vuln.cisa_kev`, and `detection` notes at `MemoryTier.COLD`.
- [x] **T006**: Update `src/zettelforge/blended_retriever.py` (`blend()` and `blend_rrf()`) to accept optional `spacing_strengths: dict[str, float] | None = None` and multiply it into the post-fusion RFC-008 score (default `1.0`).
- [x] **T007**: Update `src/zettelforge/memory_manager.py` to fix `"salience_score" in metadata.model_fields_set` (replacing `"salience_score" in metadata`), use `resolve_entity_priority()` for best extracted entity type, and pass `spacing_strengths` from `memory_strength()` into `BlendedRetriever.blend()` when `spacing.enabled` is true.
- [x] **T008**: Add comprehensive unit & integration regression tests in `tests/test_rfc008_salience_spacing.py` (CTI entity mapping, caller `Metadata(salience_score=...)` preservation, durable CTI `COLD` cap for all 4 protection criteria, tz-aware `+00:00`/`Z`/`-08:00` timestamp handling, and `spacing_strengths` ranking effect).

### MCP Server Reliability & Provenance Fixes (US3 / FR-008..FR-010)
- [x] **T009**: Update `src/zettelforge/mcp/server.py` (keeping `len(TOOLS) == 7`): default `zettelforge_recall` to `exclude_superseded=True` with optional `exclude_superseded` input property; add provenance fields (`source_ref`, `created_at`, `tlp`, `memory_tier`, `salience_score`, `superseded_by`) to recall results; expand `zettelforge_entity` `type` enum to all CTI/IOC types, route `actor`/`intrusion_set` through `recall_actor()`, and include provenance fields.
- [x] **T010**: Add MCP tool-call regression tests in `tests/test_mcp_server.py` covering `exclude_superseded` default & override, provenance fields, expanded entity types, and alias-aware actor lookup.

### TypeQL Escaping Hardening (US4 / FR-011)
- [x] **T011**: Add `_escape_typeql_string()` in `src/zettelforge/alias_resolver.py` and apply it in `_try_typedb_resolve()`.
- [x] **T012**: Create `tests/test_alias_resolver.py` verifying TypeQL escaping against quotes, backslashes, and control characters, plus local alias fallback behavior.

### Docs & Verification (Phase 1 Gate)
- [x] **T013**: Update `docs/reference/mcp-protocol.md`, `docs/reference/retrieval-policies.md`, and `CHANGELOG.md` to reflect Phase 1 contract updates (`exclude_superseded` default, provenance fields, expanded entity enum, `spacing_strengths`, protected CTI decay).
- [x] **T014**: Run full `pytest`, `ruff check`, `ruff format --check`, and `mypy` verification; ensure coverage >= 67% and zero regressions.

---

## Phase 2 (PR 2 — Planned Follow-Up)

- [ ] **T201**: Implement TLP hierarchy helpers and `max_tlp` filtering across `MemoryManager.recall()`, `synthesize()`, `get_context()`, and MCP tools (FR-012).
- [ ] **T202**: Implement cloud-LLM TLP egress guard for `litellm` and high-water-mark TLP annotation on `synthesize()` output (FR-013, FR-014).
- [ ] **T203**: Ship bundled `src/zettelforge/data/cti_aliases.json` (36+ threat-actor/tool mappings) loaded beneath `~/.amem/entity_aliases.json` (FR-015).
- [ ] **T204**: Add IOC refanging (`hxxp`, `[.]`, `[@]`), `ipv6`/`cidr`/`asn`/`yara_rule` extraction, and RFC 1918/loopback hub suppression in `entity_indexer.py` (FR-016).
- [ ] **T205**: Enforce temporal validity (`valid_from`/`valid_until`/`revoked`) during graph traversal and retrieval (FR-017).

---

## Phase 3 (PR 3 — Planned Follow-Up)

- [ ] **T301**: Add SQLite FTS5 `notes_fts` virtual table with CTI-friendly tokenizer and BM25 query API in `sqlite_backend.py` (FR-018).
- [ ] **T302**: Wire 3-way fusion (vector + graph + FTS5 BM25) in `BlendedRetriever` and benchmark on CTI retrieval suite (FR-019).
- [ ] **T303**: Add startup replay for orphaned `queued`/`running` `enrichment_jobs` and ledger health stats in `MemoryManager.get_stats()` (FR-020).
- [ ] **T304**: Enforce strict retrieved-`note_id` citation verification in `SynthesisValidator` (FR-021).
