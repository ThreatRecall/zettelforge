# ZettelForge Roadmap

Last updated 2026-12-14

This document communicates what the maintainer is building, what is on hold, and what is out of scope. It is updated when priorities shift.

---

## Current release · v2.13.1

The [upgrade from v2.10.0](docs/how-to/upgrade.md) includes evidence and
retrieval fixes, an optional decision journal, read-only case review over
MCP and relationship suggestions with source spans. The tagged source
includes the [web workspace](docs/how-to/use-web-interface.md), which requires
a web API key as of v2.13.1.
See the [qualification report](docs/reference/qualification.md) for the
remaining gaps.

### Shipped in v2.10.0

[Spec 003](specs/003-cti-memory-integrity/spec.md) covers evidence retention, TLP propagation, graph attribution, citation checks, provider recovery and [index benchmarks](benchmarks/cti-2.10.md).

See [CHANGELOG.md](CHANGELOG.md) for the complete release history.

### Shipped in v2.7.0 – v2.9.0

- **CTI Memory Agent Hardening & Operational Reliability (Spec 002 Phases 1–3)** (#227, #228, #229) — CTI-calibrated prompt-injection guard precision, RFC-008 spacing/durable-CTI COLD cap & UTC normalization, MCP `exclude_superseded=True` + provenance fields + 21 entity types, end-to-end TLP 2.0 filtering & fail-closed synthesis cloud-LLM egress guard, 106 bundled MITRE ATT&CK/MISP aliases, non-mutating IOC refanging + IPv6/CIDR/ASN/YARA extractors + non-routable IP/CIDR hub suppression, temporal edge validity (`valid_from`/`valid_until`/`revoked`), CTI-friendly SQLite FTS5 BM25 3-way hybrid retrieval with automatic fallback, crash-safe enrichment startup replay with durable worker ownership, and opt-in synthesis citation grounding.
- **Memory Salience, Spacing Effects & Tiered Decay (RFC-008 Phases 1–5, 7)** (#225) — Von Restorff salience scoring, reinforcement counter, HOT/WARM/COLD/FROZEN lifecycle tiers, and `BlendedRetriever` ranking integration.
- **Opt-in Neo4j path-query backend & standalone sync job** (AGE-117, AGE-121, #224) — `zettelforge[neo4j]` extra and `python -m zettelforge.scripts.neo4j_sync` for ~20x faster undirected shortest-path queries while keeping SQLite as the system of record.
- **npm MCP server wrapper (`npx zettelforge`)** (#223) — zero-config MCP launch via npm/uvx plus automated npm publishing and MCP registry `server.json` entry.
- **Security & dependency hardening (v2.9.0)** (#218, #192) — Python 3.11+ baseline, patched dependency floors, SHA-pinned CI actions, CodeQL fixes, and temporary Maigret disablement pending upstream SoupSieve 4.0 support.
- **Prompt-injection guardrails & MemSAD write-time memory defense** (AGE-127 #166, SEC-011 / RFC-017) — deterministic prompt-injection guard across pipeline boundaries and write-time anomaly scoring (`audit` / `block` / `quarantine`).
- **RFC-016 OSINT layer & live enrichers** (#163, #167, #183) — passive OSINT executor, ontology extensions, and opt-in `[osint]` collectors (DNS, WHOIS, crt.sh, BGP, HIBP, blockchain wallets, Sherlock).
- **Detection rules & extraction enhancements** (#182, #185, #153) — typed `DetectionMeta` on `MemoryNote`, Sigma rule ID extraction (`sigma_rule`), configurable reasoning-model `max_tokens` budgets (#125), CCCS metadata hardening (#73), and `MemoryManager.flush()` bulk-ingest drain (#72).
- **CrewAI integration, ADRs, and governance tracking** (#40, #184, #186, #190) — `pip install zettelforge[crewai]`, ADRs 0001–0004, RFC-018 durable enrichment ledger (#178, #229), and GOV-007 coverage ratchet tracking (67% enforced, 80% target).

---

## Next targets after v2.13.1

### Active priorities

- [ ] **[Spec 008](specs/008-entity-resolution-precision/spec.md)** Improve entity recognition and endpoint resolution, then measure relationship precision with independent reviewers.

- [ ] **RFC-008 Phase 6: Web UI salience/spacing/decay settings panel.** Expose preset controls (`Cognitive Science Purist`, `Conservative`, `Minimal`, `Off`) and HOT/WARM/COLD/FROZEN health stats in `/config`.
- [ ] **RFC-018 Phases 1+:** Continue enrichment durability, parser safety, metadata policy, and operator health improvements building on the SQLite job ledger and startup replay.
- [ ] **RFC-019 Threat Analyst Engine Primitives:** Implement typed engine primitives documented in [`docs/rfcs/RFC-019-threat-analyst-engine-primitives.md`](docs/rfcs/RFC-019-threat-analyst-engine-primitives.md).
- [ ] **GOV-007 coverage ratchet:** Incrementally raise CI test coverage enforcement from 67% toward the 80% target.
- [ ] **Re-enable Maigret collector:** Restore `maigret_collector` once upstream supports `soupsieve>=4.0` (CVE-2026-126190) and passes a clean `pip-audit` run.

### Community items (open for contribution)

See the [good first issue](https://github.com/ThreatRecall/zettelforge/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) label for pre-scoped issues with acceptance criteria, including:

- [#43](https://github.com/ThreatRecall/zettelforge/issues/43) — Add example: Slack bot for CTI queries

*(Previously listed items #39 Chinese APT aliases, #46 YARA rule extraction, and #47 IPv6 extraction shipped in v2.9.0 via #228.)*

---

## Backlog / on hold

These are tracked but not actively scheduled:

- **Enterprise packaging split.** Further boundary refinement between the MIT community package and `zettelforge-enterprise` extensions (TypeDB STIX backend, OpenCTI bi-directional sync, multi-tenant auth).
- **TypeDB read-path hardening.** Depth routing (RFC-003) and schema versioning for the optional TypeDB backend.
- **Interactive conversational entity refinement.** Analyst-in-the-loop entity disambiguation in the web UI.
- **Pydantic v3 upgrade prep.** Tracking upstream Pydantic changes with no breaking pressure yet.

---

## Out of scope (not building)

These have been proposed or discussed and explicitly decided against:

- **UI framework migration** (React, Vue, Svelte, etc.). The web GUI is a vanilla JS SPA using the ZettelForge Design System. No npm build step for the UI, no JS framework. This keeps `pip install zettelforge[web]` self-contained and maintainable.
- **Cloud-hosted memory backend in the open-source core.** ZettelForge is designed for local-first, air-gapped, and on-prem deployments. Hosted SaaS lives separately at [ThreatRecall](https://threatrecall.ai).
- **Mandatory external database servers.** SQLite + LanceDB remain the zero-config default; Neo4j (path-finding) and TypeDB (enterprise STIX ontology) stay strictly opt-in.

---

## Release cadence

- **Minor releases (v2.x.0)**: roughly every 2–4 weeks, bundling feature work and hardening.
- **Patch releases (v2.x.y)**: as needed for P0 bugs, security fixes, and regressions. No pre-scheduled date.
- **Major releases (v3.0.0+)**: not yet planned. Any major version bump will come with a public deprecation notice and migration guide.

## Commitment

This roadmap is a best-effort forecast, not a contract. Priorities shift based on user feedback, security findings, and maintainer availability (solo maintainer, GOV-006 declared).

---

[Back to README](README.md)
