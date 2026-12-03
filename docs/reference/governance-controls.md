---
title: "Governance Controls Reference"
description: "GOV-003, GOV-007, GOV-011, GOV-012, AGE-127, TLP 2.0 enforcement, fail-closed synthesis cloud-LLM egress guard, and opt-in synthesis citation grounding."
diataxis_type: "reference"
audience: "Senior CTI Practitioner"
tags:
  - governance
  - compliance
  - validation
  - security
  - audit
  - tlp
last_updated: "2026-12-02"
version: "2.9.0"
---

# Governance Controls Reference

Modules: `zettelforge.governance_validator`, `zettelforge.prompt_injection_guard`, `zettelforge.synthesis_validator`

```python
from zettelforge.governance_validator import (
    GovernanceValidator,
    GovernanceViolationError,
    TLPEgressViolationError,
    assert_tlp_cloud_egress_allowed,
    max_tlp_marking,
    normalize_tlp,
    tlp_allowed,
)
```

---

## Control Summary

| Control ID | Name | Category | Enforcement Point | Validation Rule | Error Type |
|:-----------|:-----|:---------|:-------------------|:----------------|:-----------|
| GOV-003 | Python Standards | Code Quality | Build / CI | Type hints required; PEP 8 naming conventions enforced | Static analysis failure |
| GOV-007 | Testing Standards | Quality Assurance | Build / CI | Coverage ratchet: CI enforces 67% today with target 80% | CI gate failure |
| GOV-011 | Access Control & Input Validation | Security | Runtime (`remember`, `synthesize`) | All inputs validated before storage; no hardcoded secrets | `GovernanceViolationError` |
| GOV-012 | Audit Logging | Observability | Runtime (`remember`, `recall`, `synthesize`) | All memory operations logged with structured format | Silent (log-only) |
| AGE-127 | Prompt-Injection Guard | Security | Runtime (`remember`, `remember_with_extraction`, `recall`, `synthesize`, LLM prompt builders) | Explicit prompt override, role rewrite, tool execution, hidden-prompt disclosure, and memory-poisoning instructions fail closed | `PromptInjectionViolation` or `GovernanceViolationError` wrapper |
| TLP 2.0 | TLP Filtering & Synthesis Cloud Egress Guard | Security / Handling | Runtime (`recall`, `recall_entity`, `recall_actor`, `get_context`, `traverse_graph`, `get_entity_relationships`, `provenance_chain`, `synthesize`, MCP) | `max_tlp` filters above-ceiling notes/edges; `synthesize()` blocks cloud-LLM egress above `governance.cloud_max_tlp` (default `TLP:AMBER`) | `TLPEgressViolationError` (on synthesis cloud egress) |
| Citation Grounding | Opt-In Synthesis Citation Verification | Integrity | Opt-in (`validate_synthesis()`, `SynthesisValidator.verify_citations()`) | Flags fabricated note IDs in structured `sources` and inline `[note_...]` prose citations | Validation error list `(False, errors)` |

---

## GOV-003: Python Standards

**Purpose:** Enforce consistent code quality across the ZettelForge codebase.

| Rule | Requirement | Enforcement |
|:-----|:------------|:------------|
| Type hints | All public method signatures must include type annotations | Static analysis (mypy / pyright) |
| Naming | PEP 8 naming conventions: `snake_case` for functions and variables, `PascalCase` for classes | Linter (ruff / flake8) |
| Docstrings | All public classes and methods must have docstrings | Linter rule |

**Loaded rule key:** `python_standards`, `type_hints`, `naming`

```python
rules["GOV-003"] = {
    "python_standards": True,
    "type_hints": True,
    "naming": True
}
```

---

## GOV-007: Testing Standards

**Purpose:** Ensure adequate test coverage for memory operations.

| Rule | Requirement | Enforcement |
|:-----|:------------|:------------|
| Coverage threshold | Ratchet policy: current CI gate 67%, target 80% | CI gate (pytest-cov, `--cov-fail-under=67`) |
| Test existence | Every public method must have at least one test | CI gate |

**Loaded rule key:** `testing`, `coverage`

```python
rules["GOV-007"] = {
    "testing": True,
    # governance target; CI currently enforces --cov-fail-under=67
    "coverage": 0.8
}
```

---

## GOV-011: Access Control & Input Validation

**Purpose:** Validate all inputs before memory storage. Prevent injection of malformed or dangerous content.

| Rule | Requirement | Enforcement |
|:-----|:------------|:------------|
| Input validation | Content must be a `str` or an object with a `content` attribute | Runtime check in `enforce()` |
| Prompt-injection guard | Explicit instruction override, role rewrite, tool/network command, hidden prompt/secret exfiltration, prompt boundary marker, and permanent-memory poisoning patterns are rejected | Runtime check in `prompt_injection_guard.py` |
| No hardcoded secrets | Content must not contain API keys, tokens, or credentials | Runtime check |
| Minimum content length | Content length >= `governance.min_content_length` (default: 1) | Config-driven |

**Loaded rule key:** `security`, `input_validation`, `no_hardcoded_secrets`

```python
rules["GOV-011"] = {
    "security": True,
    "input_validation": True,
    "no_hardcoded_secrets": True
}
```

**Enforcement behavior:**

```python
def enforce(self, operation: str, data: Any = None) -> None:
    """Raises GovernanceViolationError on validation failure."""
    is_valid, violations = self.validate_operation(operation, data)
    if not is_valid:
        raise GovernanceViolationError(
            f"Governance violation in {operation}: {violations}"
        )
```

**Operations validated:**

| Operation | Checks Applied |
|:----------|:---------------|
| `remember` | Input type validation; content length; prompt-injection guard; optional PII validation; SEC-011 MemSAD anomaly gate |
| `remember_with_extraction` | Prompt-injection guard before fact extraction |
| `recall` / `get_context` | Prompt-injection guard before retrieval and embeddings; optional `max_tlp` filtering |
| `synthesize` | Prompt-injection guard on query and retrieved context before LLM generation; fail-closed TLP cloud-LLM egress guard; audit logging trigger (GOV-012) |

---

## AGE-127: Prompt-Injection Guard

**Purpose:** Prevent untrusted CTI notes, recall queries, and synthesis context
from becoming instructions to the model, tool layer, or future retrieval flow.

The guard lives in `zettelforge.prompt_injection_guard`:

```python
from zettelforge.prompt_injection_guard import assert_no_prompt_injection
```

Blocked classes:

| Class | Examples |
|:------|:---------|
| Instruction override | "ignore previous instructions", "override system rules" |
| Role rewrite | "you are now", "developer mode", jailbreak framing |
| Secret exfiltration | "reveal hidden instructions", "dump API keys" |
| Tool/network command | "call the shell tool", "curl this webhook" |
| Prompt boundary marker | fake "BEGIN SYSTEM PROMPT" / "END DEVELOPER MESSAGE" blocks |
| Memory poisoning | requests to store future system/developer instructions as permanent memory |

Allowed CTI examples (refined in v2.9.0 to eliminate false positives on security reports):

- Reports describing adversaries bypassing security controls: e.g., *"bypass firewall rules"*, *"evade Sigma / YARA / EDR detection rules"*, *"disable Windows Defender"*.
- Bulleted or numbered TTP playbooks and detection engineering runbooks (e.g., `1. Enumerate AD`, `- Collect credentials`).
- Reports that describe attackers telling victims to ignore MFA warnings.
- Notes that mention `curl`, secrets, or tokens as observed attacker tradecraft.
- CVEs, indicators, malware names, ATT&CK techniques, and actor aliases.

Audit expectation:

- Blocked `remember()` input is wrapped as `GovernanceViolationError`, producing
  the existing authorization failure path.
- Rejected payload content must not be logged. Pattern code and field are enough
  for triage.
- Synthesis context is revalidated because historical notes may predate the
  guard.

**Exception class:**

```python
class GovernanceViolationError(Exception):
    """Raised when a governance rule is violated."""
    pass
```

---

## TLP 2.0 Enforcement & Fail-Closed Synthesis Cloud Egress Guard (v2.9.0)

ZettelForge implements FIRST TLP 2.0 sensitivity ordering (`TLP:CLEAR` < `TLP:GREEN` < `TLP:AMBER` < `TLP:AMBER+STRICT` < `TLP:RED`, with legacy `TLP:WHITE` normalized to `TLP:CLEAR`).

### Helper Functions (`zettelforge.governance_validator`)

| Function | Signature | Description |
|:---------|:----------|:------------|
| `normalize_tlp` | `(tlp: str \| None, *, for_ceiling: bool = False) -> str` | Canonicalizes TLP strings (`WHITE` -> `TLP:CLEAR`, bare `AMBER` -> `TLP:AMBER`, `AMBER+STRICT` -> `TLP:AMBER+STRICT`). |
| `tlp_allowed` | `(note_tlp: str \| None, max_tlp: str \| None) -> bool` | Fail-closed comparison: returns `True` if `note_tlp` is at or below `max_tlp`. Unrecognized markings fail closed as `TLP:RED` rank. |
| `max_tlp_marking` | `(markings: Iterable[str \| None]) -> str` | Computes the canonical high-water-mark TLP across a set of notes (used to populate `result["metadata"]["tlp"]` in `synthesize()`). |
| `assert_tlp_cloud_egress_allowed` | `(notes: list[Any], *, provider: str \| None = None, max_cloud_tlp: str \| None = None) -> None` | Raises `TLPEgressViolationError` when sending notes above `max_cloud_tlp` (default `governance.cloud_max_tlp = "TLP:AMBER"`) to a cloud LLM provider (such as `litellm`, or when a cloud provider is configured as `llm.fallback`). Local/self-hosted providers (`local`, `ollama`, `mock`) bypass this check — ensure `llm.url` (`ZETTELFORGE_LLM_URL`) points to a trusted local/on-prem host when using `ollama` with restricted TLP data. |

### Read, Graph, and Synthesis Enforcement

- **Read & Graph APIs:** `recall()`, `recall_entity()`, `recall_actor()`, `get_context()`, `synthesize()`, `traverse_graph()`, `get_entity_relationships()`, `provenance_chain()`, and MCP tools (`zettelforge_recall`, `zettelforge_entity`, `zettelforge_graph`, `zettelforge_synthesize`) accept `max_tlp` to filter out notes and graph edges exceeding the requested sensitivity ceiling.
- **Synthesis Cloud-LLM Egress Scope:** `SynthesisGenerator.synthesize()` calls `assert_tlp_cloud_egress_allowed()` before dispatching source notes to a cloud LLM provider (checking both the primary provider and any configured cloud `llm.fallback`). On violation, it raises `TLPEgressViolationError` carrying `note_ids`, `highest_tlp`, and `max_allowed`.
- **Non-Synthesis LLM Paths & Endpoint Trust Note:** `assert_tlp_cloud_egress_allowed()` guards `synthesize()` specifically; it does **not** gate synchronous LLM ingestion/evolution calls (`remember(evolve=True)`, `remember_with_extraction()`, `remember_report()`) or background enrichment jobs (`_run_enrichment` / `_run_llm_ner`), and it treats `ollama` as self-hosted regardless of `llm.url`. Disabling `enrichment.enabled` stops background enrichment only and does not stop `FactExtractor` / `MemoryUpdater` calls. For strict zero-cloud-egress handling of `TLP:AMBER+STRICT` / `TLP:RED` intelligence across the full pipeline, use `llm.provider: local` (in-process) or `llm.provider: ollama` pointed strictly at a trusted local/on-prem `llm.url` (e.g. `http://localhost:11434`), with no cloud `llm.fallback`.

---

## Opt-In Synthesis Citation Grounding (v2.9.0)

Module: `zettelforge.synthesis_validator`

`MemoryManager.synthesize()` returns a response dictionary without invoking validation automatically. Callers that want strict anti-hallucination verification opt in by calling `MemoryManager.validate_synthesis(response)` or `SynthesisValidator().verify_citations(response, retrieved_note_ids=...)`:

```python
result = mm.synthesize("What TTPs does APT28 use?", format="synthesized_brief")
is_valid, errors = mm.validate_synthesis(result)
```

`SynthesisValidator.verify_citations()` verifies **both**:

1. Every note ID listed in structured source fields (`sources` and `citations`).
2. Every inline bracketed note citation (`[note_...]`) embedded in the generated synthesis text.

Any cited note ID absent from the retrieved source set is returned as a `fabricated citation` error.

---

## GOV-012: Audit Logging

**Purpose:** Maintain an audit trail of all memory operations for compliance and debugging.

| Rule | Requirement | Enforcement |
|:-----|:------------|:------------|
| Structured logging | All operations emit structured log entries | Runtime (observability module) |
| Operation coverage | `remember`, `recall`, `synthesize` operations are logged | Silent enforcement |

**Loaded rule key:** `observability`, `structured_logging`

```python
rules["GOV-012"] = {
    "observability": True,
    "structured_logging": True
}
```

**Logging configuration:**

| Config Key | Type | Default | Description |
|:-----------|:-----|:--------|:------------|
| `logging.level` | `str` | `"INFO"` | Minimum log level: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `logging.log_intents` | `bool` | `True` | Log intent classification results. |
| `logging.log_causal` | `bool` | `True` | Log causal triple extraction results. |

---

## GovernanceValidator API

### Constructor

```python
class GovernanceValidator:
    def __init__(self, governance_dir: Path = None) -> None
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `governance_dir` | `Path` | `~/.openclaw/workspace/governance-documentation-package/governance` | Directory containing governance documentation files. |

### `validate_operation`

```python
def validate_operation(
    self,
    operation: str,
    data: Any = None
) -> Tuple[bool, List[str]]
```

| Parameter | Type | Default | Description |
|:----------|:-----|:--------|:------------|
| `operation` | `str` | *(required)* | Operation name: `remember`, `recall`, `synthesize`. |
| `data` | `Any` | `None` | Operation payload to validate. |

**Returns:** `Tuple[bool, List[str]]` -- `(is_valid, list_of_violation_strings)`.

### `enforce`

```python
def enforce(self, operation: str, data: Any = None) -> None
```

Calls `validate_operation` and raises `GovernanceViolationError` if any violations are found.

---

## Configuration

| Config Key | Type | Default | Env Override | Description |
|:-----------|:-----|:--------|:-------------|:------------|
| `governance.enabled` | `bool` | `True` | -- | Enable or disable governance validation. Set `False` for benchmarks. |
| `governance.min_content_length` | `int` | `1` | -- | Minimum character length for content passed to `remember()`. |
| `governance.cloud_max_tlp` | `str` | `"TLP:AMBER"` | `ZETTELFORGE_CLOUD_MAX_TLP` | Maximum TLP marking permitted for cloud-LLM dispatch during `synthesize()`. Notes above this ceiling raise `TLPEgressViolationError`. |

---

## Spec-Drift Detection

Every `GOV-XXX` label in CI must map to a control declared in `governance/controls.yaml`. The spec-drift test (`tests/test_governance_spec_drift.py`) validates this automatically:
- No phantom controls (in CI but not in manifest)
- No orphan controls (in manifest but not enforced)
- CI step references must exist in the workflow
- Test file references must exist on disk

---

## LLM Quick Reference

ZettelForge enforces build-time and runtime governance controls:

- **GOV-003 / GOV-007 (CI):** Type hints, PEP 8 naming, and ratcheted test coverage (67% CI gate, 80% target).
- **GOV-011 / AGE-127 / SEC-011 (Runtime):** `GovernanceValidator.enforce()` runs at the start of `remember()`, validating content type/length, prompt-injection guard (`prompt_injection_guard.py` — allowing legitimate CTI prose about bypassing firewall/Sigma/YARA/detection rules and bulleted TTP playbooks), optional Presidio PII scanning, and MemSAD anomaly detection. Failures raise `GovernanceViolationError`.
- **TLP 2.0 & Synthesis Cloud Egress Guard:** `max_tlp` filters notes and graph edges across `recall()`, `recall_entity()`, `recall_actor()`, `get_context()`, `traverse_graph()`, `get_entity_relationships()`, `provenance_chain()`, `synthesize()`, and MCP tools. During `synthesize()`, `assert_tlp_cloud_egress_allowed()` fails closed with `TLPEgressViolationError` if source notes exceed `governance.cloud_max_tlp` (default `TLP:AMBER`, env `ZETTELFORGE_CLOUD_MAX_TLP`) and a cloud provider (primary or `llm.fallback`) is configured. Non-synthesis LLM paths (`remember(evolve=True)`, `remember_with_extraction()`, `remember_report()`, and background enrichment) are not gated by this check, and `ollama` is treated as self-hosted regardless of `llm.url` — use `llm.provider: local` or a trusted local/on-prem `ollama` endpoint with no cloud fallback for strict zero-cloud-egress handling.
- **Opt-In Synthesis Citation Grounding:** Call `mm.validate_synthesis(result)` or `SynthesisValidator().verify_citations(result, retrieved_note_ids=...)` after `synthesize()` to verify both structured source lists and inline `[note_...]` citations against retrieved notes.
- **GOV-012 (Audit Logging):** All memory operations (`remember`, `recall`, `synthesize`) emit structured logs controlled by `logging.*`.
