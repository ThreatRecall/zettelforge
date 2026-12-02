# Implementation Plan: CTI Memory Agent Hardening & Operational Reliability

**Branch**: `002-cti-memory-agent-hardening` | **Date**: 2026-12-01 | **Spec**: [spec.md](./spec.md)

**Input**: Multi-phase specification from `specs/002-cti-memory-agent-hardening/spec.md`.

---

## Summary

Deliver CTI memory agent hardening in three focused, independently verified PRs:

1. **Phase 1 (PR 1 — active branch `002-cti-memory-agent-hardening`):** Fix concrete reliability and security bugs in prompt-injection filtering, RFC-008 salience/spacing/tiered-decay, MCP recall/entity handling, and TypeQL escaping—with zero new dependencies and zero DB migrations.
2. **Phase 2 (PR 2 — follow-up branch):** Implement end-to-end TLP enforcement (read filtering, synthesis high-water-mark, cloud-LLM egress guard), bundled MITRE/MISP CTI aliases for SQLite, IOC refanging + IPv6/CIDR/ASN/YARA extraction, and temporal edge validity.
3. **Phase 3 (PR 3 — follow-up branch):** Add SQLite FTS5 BM25 hybrid retrieval, RFC-018 enrichment job startup replay and health stats, and strict citation verification in `SynthesisValidator`.

---

## Technical Context

- **Language/Version**: Python 3.11+ (tested on 3.11, 3.12, 3.13 per `pyproject.toml`)
- **Primary Dependencies**: Existing core dependencies only (`pydantic`, `numpy`, `sqlite3`, `structlog`). Zero new mandatory or optional dependencies across all 3 phases.
- **Storage**: SQLite WAL + LanceDB (default). Phase 1 requires no schema changes. Phase 3 adds a synchronized SQLite FTS5 virtual table (`notes_fts`).
- **Testing**: `pytest` (unit + integration + regression tests), `ruff check`, `ruff format --check`, `mypy`, `tests/test_governance_spec_drift.py`.
- **Target Platform**: Linux / macOS / Windows self-hosted Python library + stdio MCP server.
- **Constraints**: Preserve backward compatibility for all public Python and MCP interfaces; keep `len(TOOLS) == 7` in Phase 1; preserve all existing adversarial guard tests and RFC-008 unit contracts.

---

## Constitution & Governance Check

| Principle / Control | Assessment |
|:--------------------|:-----------|
| **Dual-Hemisphere Doctrine (`GOVERNANCE.md`)** | PASS. Left hemisphere (entity extraction, TypeQL-safe aliases, durable CTI tier protection, TLP) and right hemisphere (salience/spacing/BM25 blended retrieval, grounded synthesis) stay cleanly separated. |
| **Simplicity First** | PASS. All Phase 1 fixes are surgical edits inside existing modules—no new frameworks, no speculative abstractions. |
| **Surgical Changes** | PASS. Split into 3 single-purpose PRs; Phase 1 touches only the 7 modules with verified defects plus tests and spec docs. |
| **Fail Closed / Fail Loud** | PASS. Prompt-injection attacks still fail closed; TypeQL literals are escaped; Phase 2 TLP egress fails closed on restricted markings. |
| **Two-Product / Extension Boundary** | PASS. Every capability runs on zero-config SQLite + LanceDB; enterprise TypeDB/OpenCTI paths are untouched (and TypeQL escaping hardens the enterprise bridge too). |
| **GOV-003 (Python Standards)** | PASS. All modified functions carry full type annotations and pass `ruff` (`{E,F,I,W,N,T20,B,UP,SIM,RUF,S}`) and `mypy`. |
| **GOV-007 (Testing Standards)** | PASS. Every bugfix ships with dedicated unit/integration regression tests keeping coverage well above the 67% CI gate (toward 80% target). |
| **AGE-127 (Prompt-Injection Guard)** | PASS. All existing adversarial test cases remain blocked; guard wiring across all boundaries is preserved. |

---

## Phased Architecture & File Map

### Phase 1 (PR 1 — Active)

```text
specs/002-cti-memory-agent-hardening/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── tasks.md
├── contracts/
│   └── mcp-and-guard-contracts.md
└── checklists/
    └── requirements.md

src/zettelforge/
├── prompt_injection_guard.py   # EDIT: tighten rules so CTI prose/bullets don't FP while blocking all injections
├── memory_salience.py          # EDIT: add EntityExtractor alias mapping + numpy vectorization + UTC helper
├── memory_spacing.py           # EDIT: UTC-normalized timestamp parsing (naive + tz-aware, no utcnow())
├── tiered_decay.py             # EDIT: protect durable CTI notes (cap at COLD) + UTC timestamp helper
├── note_schema.py              # EDIT: use UTC consistently in increment_access() / increment_evolution() / is_expired()
├── note_constructor.py         # EDIT: align default tier ("B"), infer persistence_semantics, write UTC timestamps
├── blended_retriever.py        # EDIT: support optional spacing_strengths multiplier in blend() / blend_rrf()
├── memory_manager.py           # EDIT: fix model_fields_set check, pass mapped entity type, pass spacing_strengths to recall()
├── mcp/server.py               # EDIT: exclude_superseded=True default + param, provenance fields, full CTI/IOC entity enum + alias-aware actor lookup
└── alias_resolver.py           # EDIT: escape TypeQL string literals in _try_typedb_resolve()

tests/
├── test_prompt_injection_guard.py      # EDIT: add CTI false-positive regression corpus
├── test_rfc008_salience_spacing.py     # EDIT: add CTI entity priority, model_fields_set, durable-CTI COLD cap, tz-aware UTC, spacing_strengths tests
├── test_mcp_server.py                  # EDIT: add recall exclude_superseded, provenance fields, expanded entity enum & actor alias tests
└── test_alias_resolver.py              # NEW: unit tests for TypeQL escaping + local alias lookup
```

### Phase 2 (PR 2 — Planned)

```text
src/zettelforge/
├── data/cti_aliases.json       # NEW: bundled MITRE ATT&CK / MISP threat-actor & tool aliases (36+ mappings)
├── alias_resolver.py           # EDIT: load packaged aliases beneath user overrides
├── entity_indexer.py           # EDIT: IOC refanging pass, IPv6/CIDR/ASN/YARA patterns, RFC1918 noise filter
├── governance_validator.py     # EDIT: TLP hierarchy helpers + cloud-LLM egress policy check
├── memory_manager.py           # EDIT: max_tlp filtering on recall/synthesize/get_context; edge valid_from/valid_until checks
├── synthesis_generator.py      # EDIT: high-water-mark TLP propagation + cloud egress guard
└── mcp/server.py               # EDIT: optional max_tlp parameter on read tools
```

### Phase 3 (PR 3 — Planned)

```text
src/zettelforge/
├── sqlite_backend.py           # EDIT: notes_fts FTS5 virtual table + BM25 search + sync triggers/helpers
├── blended_retriever.py        # EDIT: 3-way fusion (vector + graph + lexical BM25)
├── memory_manager.py           # EDIT: startup replay of queued/running enrichment_jobs + ledger stats in get_stats()
└── synthesis_validator.py      # EDIT: verify cited source note IDs against retrieved context set
```

---

## Verification Plan (Phase 1)

1. Run focused suites:
   - `pytest tests/test_prompt_injection_guard.py tests/test_rfc008_salience_spacing.py tests/test_mcp_server.py tests/test_alias_resolver.py -v`
2. Run full regression suite & governance drift check:
   - `pytest tests/ -q`
3. Run static analysis & lint gates (GOV-003):
   - `ruff check src/zettelforge/`
   - `ruff format --check src/zettelforge/`
   - `mypy src/zettelforge/prompt_injection_guard.py src/zettelforge/memory_salience.py src/zettelforge/memory_spacing.py src/zettelforge/tiered_decay.py src/zettelforge/note_schema.py src/zettelforge/blended_retriever.py`
4. Update docs where Phase 1 changes user-visible behavior (`docs/reference/mcp-protocol.md`, `docs/reference/retrieval-policies.md`, `CHANGELOG.md`).
