---
title: "Configuration Reference"
description: "All configuration keys, types, defaults, and environment variable overrides for ZettelForge. Covers storage, TypeDB, Neo4j, embedding, LLM, enrichment, extraction, retrieval, synthesis, governance, salience, spacing, decay, retrieval_weights, cache, telemetry, web, and logging sections."
diataxis_type: "reference"
audience: "Senior CTI Practitioner"
tags:
  - configuration
  - environment-variables
  - settings
  - deployment
last_updated: "2026-12-02"
version: "2.9.0"
---

# Configuration Reference

Module: `zettelforge.config`

```python
from zettelforge.config import get_config, reload_config, ZettelForgeConfig
```

---

## Resolution Order

Configuration values are resolved with highest priority first:

| Priority | Source | Example |
|:---------|:-------|:--------|
| 1 (highest) | Environment variables | `TYPEDB_HOST=db.internal` |
| 2 | `config.yaml` in working directory | `./config.yaml` |
| 3 | `config.yaml` in project root | `<project>/config.yaml` |
| 4 | `config.default.yaml` in project root | `<project>/config.default.yaml` |
| 5 (lowest) | Hardcoded defaults in `config.py` | Dataclass field defaults |

---

## Config Access

```python
cfg = get_config()        # Load once, cached singleton
cfg = reload_config()     # Force reload from file + env

cfg.typedb.host           # "localhost"
cfg.retrieval.default_k   # 10
cfg.backend               # "sqlite"
```

---

## All Configuration Keys

### storage

```python
@dataclass
class StorageConfig:
    data_dir: str = "~/.amem"
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `storage.data_dir` | `str` | `~/.amem` | `AMEM_DATA_DIR` | Root directory for SQLite database, LanceDB vectors, entity indexes, and snapshots. |

---

### typedb (zettelforge-enterprise only)

```python
@dataclass
class TypeDBConfig:
    host: str = "localhost"
    port: int = 1729
    database: str = "zettelforge"
    username: str = ""
    password: str = ""
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `typedb.host` | `str` | `localhost` | `TYPEDB_HOST` | TypeDB server hostname or IP. |
| `typedb.port` | `int` | `1729` | `TYPEDB_PORT` | TypeDB server port. |
| `typedb.database` | `str` | `zettelforge` | `TYPEDB_DATABASE` | TypeDB database name. |
| `typedb.username` | `str` | `""` | `TYPEDB_USERNAME` | TypeDB authentication username. Supply via env var or `${TYPEDB_USERNAME}` in config.yaml. |
| `typedb.password` | `str` | `""` | `TYPEDB_PASSWORD` | TypeDB authentication password. Supply via env var or `${TYPEDB_PASSWORD}` in config.yaml. |

---

### neo4j (opt-in path-query seam, v2.9.0)

```python
@dataclass
class Neo4jConfig:
    uri: str = "bolt://localhost:7687"
    user: str = "neo4j"
    password: str = ""
    database: str = "neo4j"
    max_depth: int = 5
    result_limit: int = 10000
    fallback: bool = False
    pathfinding: bool = False
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `neo4j.uri` | `str` | `bolt://localhost:7687` | `ZETTELFORGE_NEO4J_URI` | Bolt URI of the Neo4j server (`bolt://localhost:17687` with `deploy/neo4j/docker-compose.yml`). |
| `neo4j.user` | `str` | `neo4j` | `ZETTELFORGE_NEO4J_USER` | Neo4j username. |
| `neo4j.password` | `str` | `""` | `ZETTELFORGE_NEO4J_PASSWORD` | Neo4j password. Supports `${ENV_VAR}` references in `config.yaml`; redacted from `repr()`. |
| `neo4j.database` | `str` | `neo4j` | `ZETTELFORGE_NEO4J_DATABASE` | Neo4j database name. |
| `neo4j.max_depth` | `int` | `5` | `ZETTELFORGE_NEO4J_MAX_DEPTH` | Maximum path length for shortest-path queries. |
| `neo4j.result_limit` | `int` | `10000` | `ZETTELFORGE_NEO4J_RESULT_LIMIT` | Upper bound for high-degree hub traversal (`0` = unbounded). |
| `neo4j.fallback` | `bool` | `False` | `ZETTELFORGE_NEO4J_FALLBACK` | If `False` (default), unreachable Neo4j raises `Neo4jUnavailableError` (fail loud). Set `True` to degrade with a logged warning to SQLite BFS path-finding. |
| `neo4j.pathfinding` | `bool` | `False` | `ZETTELFORGE_NEO4J_PATHFINDING` | Route undirected shortest-path queries (`find_shortest_path()`) to Neo4j. Storage and recall remain on SQLite. Requires `pip install zettelforge[neo4j]`. |

See [Configure Neo4j](../how-to/configure-neo4j.md) for Docker Compose setup and the standalone `python -m zettelforge.scripts.neo4j_sync` mirror job.

---

### backend

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `backend` | `str` | `sqlite` | `ZETTELFORGE_BACKEND` | Storage backend for notes, knowledge graph, and entity index. Community uses `sqlite`. TypeDB is extension-only. Legacy JSONL data should be migrated to SQLite. |

---

### embedding

```python
@dataclass
class EmbeddingConfig:
    provider: str = "fastembed"
    url: str = "http://127.0.0.1:11434"
    model: str = "nomic-ai/nomic-embed-text-v1.5-Q"
    dimensions: int = 768
    threads: int = 8
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `embedding.provider` | `str` | `fastembed` | `ZETTELFORGE_EMBEDDING_PROVIDER` | Embedding provider. Values: `fastembed` (in-process ONNX, default), `ollama` (requires Ollama running at `embedding.url`). |
| `embedding.url` | `str` | `http://127.0.0.1:11434` | `AMEM_EMBEDDING_URL` | Embedding server URL. Only used when `embedding.provider` is `ollama`. |
| `embedding.model` | `str` | `nomic-ai/nomic-embed-text-v1.5-Q` | `AMEM_EMBEDDING_MODEL` | Embedding model name. Must be a fastembed-supported identifier (full HF form such as `nomic-ai/nomic-embed-text-v1.5-Q` for fastembed; Ollama tags like `nomic-embed-text` when `provider=ollama`). Default is `nomic-ai/nomic-embed-text-v1.5-Q` (768-dim, ~130 MB, ~7 ms/embed). |
| `embedding.dimensions` | `int` | `768` | -- | Vector dimensionality. **Must match the model output.** If you change the embedding model, update this value and re-embed all notes. Common values: 768 (nomic), 1024 (mxbai), 1536 (OpenAI), 4096 (qwen3). |
| `embedding.threads` | `int` | `8` | -- | ONNX intra-op thread cap for single-query fastembed calls (`0` = onnxruntime default). Prevents oversubscription on many-core hosts. |

---

### llm

```python
@dataclass
class LLMConfig:
    provider: str = "ollama"
    model: str = "qwen3.5:9b"
    url: str = "http://localhost:11434"
    api_key: str = ""              # supports ${ENV_VAR} references
    temperature: float = 0.1
    timeout: float = 180.0    # v2.5.2 — reasoning-model headroom
    max_retries: int = 2
    fallback: str = ""             # "" preserves implicit local->ollama fallback
    local_backend: str = "llama-cpp-python"  # RFC-011
    max_tokens: int = 400
    max_tokens_causal: int = 8000
    max_tokens_synthesis: int = 2500
    max_tokens_extraction: int = 2500
    max_tokens_ner: int = 2500
    max_tokens_evolve: int = 2500
    reasoning_model: bool = False
    extra: dict = field(default_factory=dict)
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `llm.provider` | `str` | `ollama` | `ZETTELFORGE_LLM_PROVIDER` | LLM provider name. Values shipped in core: `local` (in-process inference), `ollama` (HTTP), `litellm` (LiteLLM router to 100+ providers via `zettelforge[litellm]`), `mock` (tests only). Third-party providers register via the `zettelforge.llm_providers` entry point. |
| `llm.model` | `str` | `qwen3.5:9b` | `ZETTELFORGE_LLM_MODEL` | Model identifier. Meaning is provider-specific: Ollama tag (`qwen3.5:9b`), HuggingFace repo for local (`Qwen/Qwen2.5-3B-Instruct-GGUF`), LiteLLM model name (`gpt-4o`, `claude-sonnet-4-20250514`, `gemini/gemini-2.0-flash`). |
| `llm.url` | `str` | `http://localhost:11434` | `ZETTELFORGE_LLM_URL` | Base URL. Meaning is provider-specific -- Ollama endpoint for `ollama`, ignored for `local` and `litellm`. |
| `llm.api_key` | `str` | `""` | `ZETTELFORGE_LLM_API_KEY` | API key for authenticated providers (`litellm`). Accepts `${ENV_VAR}` references -- never commit raw keys. Redacted from `repr(LLMConfig)`. For `litellm`, you may also rely on standard environment variables (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, etc.) instead of config. |
| `llm.temperature` | `float` | `0.1` | -- | Sampling temperature. `0.0` = deterministic, `0.1` = near-deterministic (default), `0.7` = creative. |
| `llm.timeout` | `float` | `180.0` | `ZETTELFORGE_LLM_TIMEOUT` | Request timeout in seconds. Applied by `ollama` (RFC-010) and `litellm` providers. **Bumped 60s → 180s in v2.5.2** because reasoning-model generations at the per-call-site `max_tokens` budgets routinely take 60–140s on a 9B-Q4_K_M model and the old default was firing `ReadTimeout` mid-generation. Lower this only on faster hardware where you've measured the 99th-percentile call duration. |
| `llm.max_retries` | `int` | `2` | `ZETTELFORGE_LLM_MAX_RETRIES` | Number of retries on transient failure. Applied by `litellm` (via `num_retries` kwarg). |
| `llm.fallback` | `str` | `""` | `ZETTELFORGE_LLM_FALLBACK` | Backup provider invoked when the primary fails with a non-configuration error. Empty string preserves the implicit `local -> ollama` fallback for backward compatibility; set explicitly to any other registered provider to route elsewhere. |
| `llm.local_backend` | `str` | `llama-cpp-python` | `ZETTELFORGE_LLM_LOCAL_BACKEND` | In-process inference engine when `provider: local`. Options: `llama-cpp-python` (GGUF, default, requires `zettelforge[local]`), `onnxruntime-genai` (ONNX, requires `zettelforge[local-onnx]`). Ignored for all other providers. |
| `llm.max_tokens` | `int` | `400` | `ZETTELFORGE_LLM_MAX_TOKENS` | Default generation budget when a caller does not pass an explicit `max_tokens`. |
| `llm.max_tokens_causal` | `int` | `8000` | `ZETTELFORGE_LLM_MAX_TOKENS_CAUSAL` | Budget for causal triple extraction. |
| `llm.max_tokens_synthesis` | `int` | `2500` | `ZETTELFORGE_LLM_MAX_TOKENS_SYNTHESIS` | Budget for RAG synthesis JSON output. |
| `llm.max_tokens_extraction` | `int` | `2500` | `ZETTELFORGE_LLM_MAX_TOKENS_EXTRACTION` | Budget for two-phase fact extraction. |
| `llm.max_tokens_ner` | `int` | `2500` | `ZETTELFORGE_LLM_MAX_TOKENS_NER` | Budget for conversational LLM NER and its retry path. |
| `llm.max_tokens_evolve` | `int` | `2500` | `ZETTELFORGE_LLM_MAX_TOKENS_EVOLVE` | Budget for memory evolution decisions and retry path. |
| `llm.reasoning_model` | `bool` | `false` | `ZETTELFORGE_LLM_REASONING_MODEL` | Raises timeout and per-call-site budgets to the known-good reasoning-model floors without lowering already larger operator overrides. |
| `llm.extra` | `dict` | `{}` | -- | Provider-specific kwargs forwarded to the constructor. String values inside `extra` also honour `${ENV_VAR}` resolution. Common uses: `{filename: qwen2.5-3b-instruct-q4_k_m.gguf, n_ctx: 4096}` for `local` provider; `{provider: rocm}` for `onnxruntime-genai` execution provider selection; `{drop_params: true}` for `litellm`. |

#### Provider quick-reference

| Provider | Install | Config Example | Model Format | Notes |
|:---------|:--------|:---------------|:-------------|:------|
| `local` | `pip install zettelforge[local]` | `provider: local` + `local_backend: llama-cpp-python` | HuggingFace GGUF repo ID | In-process, fully offline. See `local_backend` for engine selection. |
| `local` + onnx | `pip install zettelforge[local-onnx]` | `provider: local` + `local_backend: onnxruntime-genai` | HuggingFace ONNX repo ID | In-process, ROCm/DirectML/CoreML support. |
| `ollama` | core (no extra) | `provider: ollama` + `url: http://localhost:11434` | Ollama tag (`qwen3.5:9b`) | Requires `ollama serve` running. |
| `litellm` | `pip install zettelforge[litellm]` | `provider: litellm` + `model: gpt-4o` | LiteLLM model name | Routes to 100+ providers by model prefix. |
| `mock` | core (no extra) | `provider: mock` | N/A | Deterministic canned responses for testing. |

#### Per-call-site `max_tokens` budgets (v2.6.0: config-driven)

`llm.timeout` is config-driven. v2.6.0 moved `max_tokens` (Ollama `num_predict`) values to `LLMConfig`, making them config-overridable per call site. v2.5.2 raised these caps to give reasoning models (qwen3.5+, qwen3.6, nemotron-3) room to emit their hidden `<think>...</think>` tokens *and* a final answer; pre-2.5.2 caps were exhausted entirely by reasoning, leaving the JSON answer empty.

| Call site | File | Budget | Why |
|:----------|:-----|:-------|:----|
| Causal triple extraction (`note_constructor.extract_causal_triples`) | `note_constructor.py` | **8000** | Highest in the codebase. Asks the model to enumerate *every* causal relation in a passage; reasoning chain is longest. |
| Synthesis (`synthesis_generator._generate_synthesis`) | `synthesis_generator.py` | 2500 | Single-answer prompt; reasoning overhead is moderate. |
| Fact extraction (`fact_extractor.extract`) | `fact_extractor.py` | 2500 | Multi-fact JSON enumeration. |
| LLM NER (`entity_indexer._extract_via_llm`, retry path) | `entity_indexer.py` | 2500 | Conversational entity types only; regex covers CTI types separately. |
| Memory evolution (`memory_evolver.evolve_neighbors` and retry) | `memory_evolver.py` | 2500 | Two-note comparison + decision JSON. |

**Operational impact.** Causal extraction at 8000 tokens runs 60–140 s per call on a 9B-Q4_K_M reasoning model; `remember(sync=True)` therefore blocks 1–3 minutes per note. The default async path (background enrichment queue) is unaffected — these calls happen off the write hot path. If you're triggering `sync=True` or doing bulk ingestion you'll feel the latency; switch to async or scale up the model server.

#### LiteLLM model prefix examples

LiteLLM routes requests to the correct provider based on model name prefix. The `model` field determines the backend automatically -- no separate config needed.

| Model Name | Routes To | Required Env Var |
|:-----------|:----------|:-----------------|
| `gpt-4o`, `gpt-4o-mini` | OpenAI | `OPENAI_API_KEY` |
| `claude-sonnet-4-20250514` | Anthropic | `ANTHROPIC_API_KEY` |
| `gemini/gemini-2.0-flash` | Google Gemini | `GOOGLE_API_KEY` |
| `groq/llama-3.3-70b-versatile` | Groq | `GROQ_API_KEY` |
| `together_ai/meta-llama/Llama-3.3-70B` | Together AI | `TOGETHER_API_KEY` |
| `openrouter/anthropic/claude-3.5-sonnet` | OpenRouter | `OPENROUTER_API_KEY` |
| `bedrock/anthropic.claude-3-sonnet-v1` | AWS Bedrock | `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY` |
| `vertex_ai/claude-3-sonnet@20240229` | Google Vertex | `GOOGLE_APPLICATION_CREDENTIALS` |

---

### llm_ner

```python
@dataclass
class LLMNerConfig:
    enabled: bool = True
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `llm_ner.enabled` | `bool` | `True` | `ZETTELFORGE_LLM_NER_ENABLED` | Enable always-on LLM Named Entity Recognition. When `True`, every `remember()` call enqueues a background LLM NER job that augments the fast regex-based entity extraction with conversational entities (`person`, `location`, `organization`, `event`, `activity`, `temporal`). Fast-path writes still return in ~45 ms; LLM NER runs asynchronously via the enrichment queue and merges into the note's entity set when it completes. Set `False` for air-gapped or benchmark runs that need deterministic regex-only extraction. |

---

### enrichment

```python
@dataclass
class EnrichmentConfig:
    enabled: bool = True
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `enrichment.enabled` | `bool` | `True` | `ZETTELFORGE_ENRICHMENT_ENABLED` | Master switch for background enrichment dispatch (causal triple extraction, LLM NER, A-Mem evolution) and startup orphan replay (`replay_orphaned_enrichment_jobs()`). Set `False` for benchmarks or offline deterministic bulk ingestion. Note: disabling `enrichment.enabled` does **not** prevent synchronous LLM extraction/evolution calls (`remember(evolve=True)`, `remember_with_extraction()`, `remember_report()`) from calling the configured LLM provider. |

---

### extraction

```python
@dataclass
class ExtractionConfig:
    max_facts: int = 5
    min_importance: int = 3
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `extraction.max_facts` | `int` | `5` | -- | Maximum facts extracted per `remember_with_extraction()` call. |
| `extraction.min_importance` | `int` | `3` | -- | Facts scored below this threshold are discarded. Range: 1--10. |

---

### retrieval

```python
@dataclass
class RetrievalConfig:
    default_k: int = 10
    similarity_threshold: float = 0.25
    entity_boost: float = 2.5
    max_graph_depth: int = 2
    rerank_enabled: bool = True
    rerank_max_candidates: int = 8
    rerank_doc_chars: int = 256
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    entity_max_fanout: int = 25
    rerank_threads: int = 8
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `retrieval.default_k` | `int` | `10` | -- | Default number of results for `recall()`. |
| `retrieval.similarity_threshold` | `float` | `0.25` | -- | Minimum cosine similarity to include a vector result (0.0--1.0). Note: VectorRetriever constructor overrides this to `0.15` at runtime. |
| `retrieval.entity_boost` | `float` | `2.5` | -- | Multiplicative boost per overlapping entity between query and note. |
| `retrieval.max_graph_depth` | `int` | `2` | -- | Maximum BFS hops in the knowledge graph. |
| `retrieval.rerank_enabled` | `bool` | `True` | `ZETTELFORGE_RERANK_ENABLED` | Enable ONNX cross-encoder reranking of blended candidates. |
| `retrieval.rerank_max_candidates` | `int` | `8` | -- | Maximum candidates forwarded to the cross-encoder. |
| `retrieval.rerank_doc_chars` | `int` | `256` | -- | Maximum characters per candidate document scored by the cross-encoder. |
| `retrieval.rerank_model` | `str` | `Xenova/ms-marco-MiniLM-L-6-v2` | -- | Fastembed cross-encoder model identifier. |
| `retrieval.entity_max_fanout` | `int` | `25` | -- | Query entities linked to more notes than this threshold are skipped during graph/entity augmentation. |
| `retrieval.rerank_threads` | `int` | `8` | -- | ONNX intra-op thread count for cross-encoder inference (`0` = onnxruntime default). |

---

### synthesis

```python
@dataclass
class SynthesisConfig:
    max_context_tokens: int = 3000
    default_format: str = "direct_answer"
    tier_filter: List[str] = field(default_factory=lambda: ["A", "B"])
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `synthesis.max_context_tokens` | `int` | `3000` | -- | Maximum tokens in the synthesis context window. |
| `synthesis.default_format` | `str` | `direct_answer` | -- | Default synthesis output format. Values: `direct_answer`, `synthesized_brief`, `timeline_analysis`, `relationship_map`. |
| `synthesis.tier_filter` | `List[str]` | `["A", "B"]` | -- | Epistemic tiers to include. `A` = authoritative, `B` = operational, `C` = support. |

---

### governance

```python
@dataclass
class GovernanceConfig:
    enabled: bool = True
    min_content_length: int = 1
    cloud_max_tlp: str = "TLP:AMBER"
    pii: PIIConfig = field(default_factory=PIIConfig)
    limits: LimitsConfig = field(default_factory=LimitsConfig)
    memory_defense: MemoryDefenseConfig = field(default_factory=MemoryDefenseConfig)
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `governance.enabled` | `bool` | `True` | -- | Enable governance validation on `remember()` operations. Set `False` for benchmarks. |
| `governance.min_content_length` | `int` | `1` | -- | Minimum character length for content passed to `remember()`. |
| `governance.cloud_max_tlp` | `str` | `"TLP:AMBER"` | `ZETTELFORGE_CLOUD_MAX_TLP` | Maximum FIRST TLP 2.0 sensitivity allowed when `synthesize()` dispatches source notes to a cloud LLM provider (primary or `llm.fallback`). Higher-marked notes (e.g. `TLP:AMBER+STRICT`, `TLP:RED`) fail closed with `TLPEgressViolationError`. Scoped to `synthesize()` only — for strict zero-cloud-egress across ingestion (`remember(evolve=True)`, `remember_with_extraction()`, `remember_report()`) and background enrichment, use `llm.provider: local` or `ollama` pointed at a trusted local/on-prem `llm.url` with no cloud fallback. |

#### governance.pii (RFC-013, optional)

```python
@dataclass
class PIIConfig:
    enabled: bool = False
    action: str = "log"
    redact_placeholder: str = "[REDACTED]"
    entities: list[str] = field(default_factory=list)
    language: str = "en"
    nlp_model: str = "en_core_web_sm"
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `governance.pii.enabled` | `bool` | `False` | `ZETTELFORGE_PII_ENABLED` | Enable Microsoft Presidio PII detection during `remember()`. Soft dependency -- requires `pip install zettelforge[pii]` to activate. With `enabled=true` but the SDK missing, `GovernanceValidator` logs `pii_validator_unavailable` at WARNING and continues with `_pii=None` (every PII codepath becomes a no-op pass-through). |
| `governance.pii.action` | `str` | `log` | `ZETTELFORGE_PII_ACTION` | Policy when PII is detected: `log` (warn-only, content passes through unchanged), `redact` (replace each finding with `redact_placeholder` before storage), or `block` (raise `PIIBlockedError` and refuse the write). |
| `governance.pii.redact_placeholder` | `str` | `[REDACTED]` | -- | String substituted for each PII span when `action=redact`. |
| `governance.pii.entities` | `list[str]` | `[]` (= all) | -- | Entity types to detect. Empty list = detect every Presidio-supported type. CTI allowlist (`IP_ADDRESS`, `URL`, `DOMAIN_NAME`) is always filtered out automatically since these are legitimate threat-intel indicators, not personal data. |
| `governance.pii.language` | `str` | `en` | -- | Two-letter language code passed to Presidio's analyzer. |
| `governance.pii.nlp_model` | `str` | `en_core_web_sm` | -- | spaCy NLP model name. Larger models (`en_core_web_lg`) catch more entities at the cost of memory and warm-up time. |

See [Configure PII Detection](../how-to/configure-pii.md) for the full Presidio setup guide.

#### governance.limits (RFC-014)

```python
@dataclass
class LimitsConfig:
    max_content_length: int = 52428800
    recall_timeout_seconds: float = 30.0
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `governance.limits.max_content_length` | `int` | `52428800` | `ZETTELFORGE_LIMITS_MAX_CONTENT_LENGTH` | Maximum content length in bytes for `remember()`. 0 = unlimited. 50 MB default. |
| `governance.limits.recall_timeout_seconds` | `float` | `30.0` | `ZETTELFORGE_LIMITS_RECALL_TIMEOUT` | Maximum seconds for a `recall()` query. 0 = unlimited. When a vector search times out or errors, `recall()` falls back to local SQLite FTS5 lexical results. |

#### governance.memory_defense (SEC-011 / MemSAD)

```python
@dataclass
class MemoryDefenseConfig:
    enabled: bool = True
    mode: str = "audit"
    min_calibration_notes: int = 50
    max_reference_notes: int = 50
    kappa: float = 2.0
    lexical_weight: float = 0.25
    ngram_size: int = 3
    monitored_domains: list[str] = field(default_factory=list)
    quarantine_path: str = ""
    quarantine_raw_content: bool = True
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `governance.memory_defense.enabled` | `bool` | `True` | `ZETTELFORGE_MEMORY_DEFENSE_ENABLED` | Enable write-time memory-poisoning anomaly evaluation before notes are persisted or indexed. |
| `governance.memory_defense.mode` | `str` | `audit` | `ZETTELFORGE_MEMORY_DEFENSE_MODE` | Policy for flagged writes: `audit` logs only, `block` rejects the write, `quarantine` writes a forensic JSONL record and rejects the write. |
| `governance.memory_defense.min_calibration_notes` | `int` | `50` | `ZETTELFORGE_MEMORY_DEFENSE_MIN_CALIBRATION` | Minimum same-domain reference notes required before thresholding. Below this count, writes are allowed with `calibration_insufficient` audit metadata. |
| `governance.memory_defense.max_reference_notes` | `int` | `50` | -- | Maximum recent same-domain reference notes used for calibration and scoring. |
| `governance.memory_defense.kappa` | `float` | `2.0` | `ZETTELFORGE_MEMORY_DEFENSE_KAPPA` | Threshold multiplier: `mean + kappa * stddev` over calibration scores. |
| `governance.memory_defense.lexical_weight` | `float` | `0.25` | -- | Weight applied to character n-gram Jensen-Shannon divergence, complementing embedding similarity against synonym/paraphrase evasion. |
| `governance.memory_defense.ngram_size` | `int` | `3` | -- | Character n-gram size for lexical divergence. |
| `governance.memory_defense.monitored_domains` | `list[str]` | `[]` | -- | Domains to evaluate. Empty list means every domain. |
| `governance.memory_defense.quarantine_path` | `str` | `""` | -- | JSONL quarantine path. Empty uses `<storage.data_dir>/quarantine/memory_anomalies.jsonl`. |
| `governance.memory_defense.quarantine_raw_content` | `bool` | `True` | -- | Include raw rejected content in quarantine records. Disable if quarantine storage is not approved for raw content. |

---

### lance (RFC-009 Phase 1.5)

```python
@dataclass
class LanceConfig:
    cleanup_interval_minutes: int = 60
    cleanup_older_than_seconds: int = 3600
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `lance.cleanup_interval_minutes` | `int` | `60` | -- | How often the LanceDB version-prune daemon wakes per shard. **Set `0` to disable the daemon entirely** -- use only for diagnostics or when an external compaction process owns the data dir. |
| `lance.cleanup_older_than_seconds` | `int` | `3600` | -- | Minimum age of a LanceDB version before it becomes prune-eligible. Lower values reclaim disk faster but increase the chance of pruning a version a concurrent reader is still using. The 3600 s (1 h) default is the conservative value validated against the 2026-04-24 Vigil incident; **do not lower below 600 s** without measuring concurrent-reader behaviour first. |

**Operational impact.** Without this daemon, every `remember()` write appends an immutable version row to LanceDB. Over weeks of writes the version chain grows to multi-gigabyte overhead that quintuples `remember()` p95 latency (Vigil 2026-04-24: 5.66 GB version-chain -> `remember()` p95 = 49.8 s; one-shot `cleanup_old_versions` shrank to 29 MB -> p95 = 250 ms). The daemon ships enabled by default -- you only need to touch this section if you've moved compaction to an out-of-process job.

---

### web (RFC-015)

```python
@dataclass
class WebConfig:
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8088
    ui_dir: str = ""
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `web.enabled` | `bool` | `True` | `ZETTELFORGE_WEB_ENABLED` | Enable the web management interface. Set `False` for library-only deployments. |
| `web.host` | `str` | `127.0.0.1` | -- | Default bind address label matching the `web/app.py` loopback default. All binds require `ZETTELFORGE_WEB_API_KEY`. |
| `web.port` | `int` | `8088` | `ZETTELFORGE_WEB_PORT` | Port for the FastAPI server. |
| `web.ui_dir` | `str` | `""` | `ZETTELFORGE_WEB_UI_DIR` | Custom path to the SPA UI directory. Empty = `web/ui/` relative to project root. |

See [Use the Web Management Interface](../how-to/use-web-interface.md) for setup steps and [Web API Reference](web-api.md) for endpoint documentation.

---

### telemetry (RFC-007)

```python
@dataclass
class TelemetryConfig:
    enabled: bool = True
    data_dir: str = "~/.amem/telemetry"
    debug: bool = False
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `telemetry.enabled` | `bool` | `True` | -- | Enable operational telemetry event recording. |
| `telemetry.data_dir` | `str` | `~/.amem/telemetry` | `ZETTELFORGE_TELEMETRY_DIR` | Directory where JSONL telemetry logs are stored. |
| `telemetry.debug` | `bool` | `False` | `ZETTELFORGE_TELEMETRY_DEBUG` | Emit verbose telemetry debugging metadata. |

---

### salience (RFC-008 — Von Restorff Effect, v2.9.0)

```python
@dataclass
class SalienceConfig:
    enabled: bool = True
    distinctiveness_weight: float = 0.4
    signal_weight: float = 0.4
    isolation_weight: float = 0.2
    recompute_interval_days: int = 7
    recompute_batch_size: int = 500
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `salience.enabled` | `bool` | `True` | -- | Enable Von Restorff salience scoring on write and retrieval. |
| `salience.distinctiveness_weight` | `float` | `0.4` | -- | Weight for embedding novelty relative to the corpus. |
| `salience.signal_weight` | `float` | `0.4` | -- | Weight for high-signal CTI entity types (threat actors, malware, vulnerabilities, ATT&CK techniques). |
| `salience.isolation_weight` | `float` | `0.2` | -- | Weight for cluster isolation (singleton/small-cluster notes score higher). |
| `salience.recompute_interval_days` | `int` | `7` | -- | Target cadence (days) for batch salience recomputation. |
| `salience.recompute_batch_size` | `int` | `500` | -- | Batch size cap during corpus-wide salience recomputation. |

---

### spacing (RFC-008 — Spacing Effect & Reinforcement, v2.9.0)

```python
@dataclass
class SpacingConfig:
    enabled: bool = True
    half_life_days: int = 30
    reinforcement_factor: float = 0.1
    decay_rate: float = 0.02
    implicit_confirm_window_hours: int = 24
    reinforcement_threshold: int = 3
    max_strength: float = 1.0
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `spacing.enabled` | `bool` | `True` | -- | Enable spacing-effect reinforcement curves (`reinforce_note()`). |
| `spacing.half_life_days` | `int` | `30` | -- | Base half-life in days used to compute spacing intervals. |
| `spacing.reinforcement_factor` | `float` | `0.1` | -- | Multiplier per `sqrt(reinforcement_counter)` confirmation. |
| `spacing.decay_rate` | `float` | `0.02` | -- | Exponential age decay rate (`e^(-decay_rate * age_days)`). |
| `spacing.implicit_confirm_window_hours` | `int` | `24` | -- | Window for implicit post-retrieval confirmation when unedited. |
| `spacing.reinforcement_threshold` | `int` | `3` | -- | Minimum confirmations before a note qualifies for the `hot` tier. |
| `spacing.max_strength` | `float` | `1.0` | -- | Upper cap on computed memory strength. |

---

### decay (RFC-008 — Tiered Decay, v2.9.0)

```python
@dataclass
class DecayConfig:
    enabled: bool = True
    hot_threshold: int = 3
    hot_max_age_days: int = 7
    warm_threshold_days: int = 30
    frozen_threshold_days: int = 90
    relevance_freeze_threshold: float = 0.1
    tier_update_batch_size: int = 500
    tier_update_schedule: str = "0 3 * * *"
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `decay.enabled` | `bool` | `True` | -- | Enable HOT/WARM/COLD/FROZEN lifecycle tiering (`refresh_memory_tiers()`). Authoritative and durable CTI notes (`tier == "A"`, `persistence_semantics == "knowledge"`, `vuln.cisa_kev == True`, or `detection is not None`) are capped at `cold` and never auto-freeze to `frozen`. |
| `decay.hot_threshold` | `int` | `3` | -- | Minimum `reinforcement_counter` for `hot` tier. |
| `decay.hot_max_age_days` | `int` | `7` | -- | Max days since last access before a `hot` note cools to `warm`. |
| `decay.warm_threshold_days` | `int` | `30` | -- | Days since last access before a `warm` note moves to `cold`. |
| `decay.frozen_threshold_days` | `int` | `90` | -- | Days since last access before a non-durable `cold` note becomes `frozen` (archived, never deleted). |
| `decay.relevance_freeze_threshold` | `float` | `0.1` | -- | Non-durable notes with `salience_score` below this threshold transition to `frozen`. |
| `decay.tier_update_batch_size` | `int` | `500` | -- | Batch size for tier recomputation passes. |
| `decay.tier_update_schedule` | `str` | `"0 3 * * *"` | -- | Cron expression reference for scheduled tier refreshes. |

---

### retrieval_weights (RFC-008, v2.9.0)

```python
@dataclass
class RetrievalWeightsConfig:
    salience_weight: float = 0.5
    tier_hot_multiplier: float = 1.0
    tier_warm_multiplier: float = 0.5
    tier_cold_multiplier: float = 0.1
    tier_frozen_multiplier: float = 0.0
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `retrieval_weights.salience_weight` | `float` | `0.5` | -- | Scaling factor for `(salience_score - 0.5)` post-fusion boost in `BlendedRetriever`. |
| `retrieval_weights.tier_hot_multiplier` | `float` | `1.0` | -- | Score multiplier for `hot` notes. |
| `retrieval_weights.tier_warm_multiplier` | `float` | `0.5` | -- | Score multiplier for `warm` notes. |
| `retrieval_weights.tier_cold_multiplier` | `float` | `0.1` | -- | Score multiplier for `cold` notes. |
| `retrieval_weights.tier_frozen_multiplier` | `float` | `0.0` | -- | Score multiplier for `frozen` notes (`0.0` excludes frozen notes from recall results). |

---

### cache

```python
@dataclass
class CacheConfig:
    ttl_seconds: int = 300
    max_entries: int = 1024
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `cache.ttl_seconds` | `int` | `300` | -- | Cache entry time-to-live in seconds. Set `0` to disable caching. |
| `cache.max_entries` | `int` | `1024` | -- | Maximum cache entries. Set `0` to disable caching. |

---

### logging

```python
@dataclass
class LoggingConfig:
    level: str = "INFO"
    log_intents: bool = True
    log_causal: bool = True
    log_file: str = ""
    audit_log_file: str = ""
    log_to_stdout: bool = True
    max_bytes: int = 10 * 1024 * 1024
    backup_count: int = 9
    audit_backup_count: int = 52
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `logging.level` | `str` | `INFO` | -- | Minimum log level. Values: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `logging.log_intents` | `bool` | `True` | -- | Log intent classification results during `recall()`. |
| `logging.log_causal` | `bool` | `True` | -- | Log causal triple extraction results during `remember()`. |
| `logging.log_file` | `str` | `""` | -- | Path to rotating application log (defaults under `storage.data_dir`). |
| `logging.audit_log_file` | `str` | `""` | -- | Path to rotating OCSF audit log (defaults under `storage.data_dir`). |
| `logging.log_to_stdout` | `bool` | `True` | -- | Also stream structured logs to stdout. |
| `logging.max_bytes` | `int` | `10485760` | -- | Max bytes per rotating log file (10 MB). |
| `logging.backup_count` | `int` | `9` | -- | Rotating backup count for application logs. |
| `logging.audit_backup_count` | `int` | `52` | -- | Rotating backup count for OCSF audit logs. |

---

### opencti

> [!NOTE]
> This section is only active in **ZettelForge Enterprise**. It has no effect in the Community edition.

```python
@dataclass
class OpenCTIConfig:
    url: str = "http://localhost:8080"
    token: str = ""
    sync_interval: int = 0
```

| Key | Type | Default | Env Override | Description |
|:----|:-----|:--------|:-------------|:------------|
| `opencti.url` | `str` | `http://localhost:8080` | `OPENCTI_URL` | Base URL of the OpenCTI platform. Use `https://` for cloud deployments. |
| `opencti.token` | `str` | `""` | `OPENCTI_TOKEN` | OpenCTI API token. **Always set via `OPENCTI_TOKEN` -- never commit a token to `config.yaml`.** |
| `opencti.sync_interval` | `int` | `0` | `OPENCTI_SYNC_INTERVAL` | Seconds between automatic pulls from OpenCTI. Set `0` to disable auto-sync and pull manually. |

**Minimal opencti config.yaml block:**

```yaml
opencti:
  url: http://localhost:8080
  token: ""            # Set via OPENCTI_TOKEN env var
  sync_interval: 3600  # Pull every hour; 0 = manual only
```

**Supported entity types for pull/push:**

| Entity Type | Pull | Push | Structured Fields |
|:------------|:----:|:----:|:------------------|
| `attack_pattern` | yes | -- | MITRE ATT&CK ID, tactic |
| `intrusion_set` | yes | -- | Aliases, motivation, resource level |
| `threat_actor` | yes | -- | Aliases, sophistication |
| `malware` | yes | -- | Types, implementation languages, is_family |
| `indicator` | yes | -- | STIX pattern, valid_from, valid_until |
| `vulnerability` | yes | -- | CVSS v3 score/vector, EPSS score/percentile, CISA KEV |
| `report` | yes | yes | Publication date, confidence, object_refs |

All entities preserve `tlp` (TLP marking label: `WHITE`, `GREEN`, `AMBER`, or `RED`) and `stix_confidence` (STIX integer 0–100; `-1` when unset in OpenCTI).

See [Configure OpenCTI Integration](../how-to/configure-opencti.md) for setup steps, pull/push examples, and troubleshooting.

---

## Environment Variables Summary

### General, Storage, Embedding & Retrieval

| Variable | Maps To | Example |
|:---------|:--------|:--------|
| `AMEM_DATA_DIR` | `storage.data_dir` | `/data/zettelforge` |
| `TYPEDB_HOST` | `typedb.host` | `db.internal` |
| `TYPEDB_PORT` | `typedb.port` | `1729` |
| `TYPEDB_DATABASE` | `typedb.database` | `zettelforge` |
| `TYPEDB_USERNAME` | `typedb.username` | `admin` |
| `TYPEDB_PASSWORD` | `typedb.password` | `s3cret` |
| `ZETTELFORGE_BACKEND` | `backend` | `sqlite` |
| `ZETTELFORGE_EMBEDDING_PROVIDER` | `embedding.provider` | `ollama` |
| `AMEM_EMBEDDING_URL` | `embedding.url` | `http://gpu-box:11434` |
| `AMEM_EMBEDDING_MODEL` | `embedding.model` | `nomic-ai/nomic-embed-text-v1.5-Q` |
| `ZETTELFORGE_LLM_NER_ENABLED` | `llm_ner.enabled` | `true` |
| `ZETTELFORGE_ENRICHMENT_ENABLED` | `enrichment.enabled` | `true` |
| `ZETTELFORGE_RERANK_ENABLED` | `retrieval.rerank_enabled` | `true` |
| `ZETTELFORGE_TELEMETRY_DIR` | `telemetry.data_dir` | `~/.amem/telemetry` |
| `ZETTELFORGE_TELEMETRY_DEBUG` | `telemetry.debug` | `false` |

### Neo4j path-query seam (opt-in, v2.9.0)

| Variable | Maps To | Example |
|:---------|:--------|:--------|
| `ZETTELFORGE_NEO4J_PATHFINDING` | `neo4j.pathfinding` | `true` |
| `ZETTELFORGE_NEO4J_URI` | `neo4j.uri` | `bolt://localhost:17687` |
| `ZETTELFORGE_NEO4J_USER` | `neo4j.user` | `neo4j` |
| `ZETTELFORGE_NEO4J_PASSWORD` | `neo4j.password` | `change-me` |
| `ZETTELFORGE_NEO4J_DATABASE` | `neo4j.database` | `neo4j` |
| `ZETTELFORGE_NEO4J_MAX_DEPTH` | `neo4j.max_depth` | `5` |
| `ZETTELFORGE_NEO4J_RESULT_LIMIT` | `neo4j.result_limit` | `10000` |
| `ZETTELFORGE_NEO4J_FALLBACK` | `neo4j.fallback` | `false` |

### Governance, PII, Limits & Memory Defense

| Variable | Maps To | Example |
|:---------|:--------|:--------|
| `ZETTELFORGE_CLOUD_MAX_TLP` | `governance.cloud_max_tlp` | `TLP:AMBER` |
| `ZETTELFORGE_PII_ENABLED` | `governance.pii.enabled` | `true` |
| `ZETTELFORGE_PII_ACTION` | `governance.pii.action` | `redact` |
| `ZETTELFORGE_LIMITS_MAX_CONTENT_LENGTH` | `governance.limits.max_content_length` | `52428800` |
| `ZETTELFORGE_LIMITS_RECALL_TIMEOUT` | `governance.limits.recall_timeout_seconds` | `30.0` |
| `ZETTELFORGE_MEMORY_DEFENSE_ENABLED` | `governance.memory_defense.enabled` | `true` |
| `ZETTELFORGE_MEMORY_DEFENSE_MODE` | `governance.memory_defense.mode` | `audit` |
| `ZETTELFORGE_MEMORY_DEFENSE_MIN_CALIBRATION` | `governance.memory_defense.min_calibration_notes` | `50` |
| `ZETTELFORGE_MEMORY_DEFENSE_KAPPA` | `governance.memory_defense.kappa` | `2.0` |

### LLM configuration

| Variable | Maps To | Example |
|:---------|:--------|:--------|
| `ZETTELFORGE_LLM_PROVIDER` | `llm.provider` | `litellm` |
| `ZETTELFORGE_LLM_MODEL` | `llm.model` | `gpt-4o` |
| `ZETTELFORGE_LLM_URL` | `llm.url` | `http://gpu-box:11434` |
| `ZETTELFORGE_LLM_API_KEY` | `llm.api_key` | `sk-...` |
| `ZETTELFORGE_LLM_TIMEOUT` | `llm.timeout` | `180` |
| `ZETTELFORGE_LLM_MAX_RETRIES` | `llm.max_retries` | `2` |
| `ZETTELFORGE_LLM_FALLBACK` | `llm.fallback` | `ollama` |
| `ZETTELFORGE_LLM_LOCAL_BACKEND` | `llm.local_backend` | `onnxruntime-genai` |
| `ZETTELFORGE_LLM_MAX_TOKENS` | `llm.max_tokens` | `400` |
| `ZETTELFORGE_LLM_MAX_TOKENS_CAUSAL` | `llm.max_tokens_causal` | `8000` |
| `ZETTELFORGE_LLM_MAX_TOKENS_SYNTHESIS` | `llm.max_tokens_synthesis` | `2500` |
| `ZETTELFORGE_LLM_MAX_TOKENS_EXTRACTION` | `llm.max_tokens_extraction` | `2500` |
| `ZETTELFORGE_LLM_MAX_TOKENS_NER` | `llm.max_tokens_ner` | `2500` |
| `ZETTELFORGE_LLM_MAX_TOKENS_EVOLVE` | `llm.max_tokens_evolve` | `2500` |
| `ZETTELFORGE_LLM_REASONING_MODEL` | `llm.reasoning_model` | `true` |

### Web UI configuration (RFC-015)

| Variable | Maps To | Example |
|:---------|:--------|:--------|
| `ZETTELFORGE_WEB_ENABLED` | `web.enabled` | `true` |
| `ZETTELFORGE_WEB_PORT` | `web.port` | `8088` |
| `ZETTELFORGE_WEB_UI_DIR` | `web.ui_dir` | `/opt/zettelforge/ui` |

### Enterprise-only (OpenCTI & Licensing)

| Variable | Maps To | Example |
|:---------|:--------|:--------|
| `THREATENGRAM_LICENSE_KEY` | `enterprise.license_key` | `...` |
| `OPENCTI_URL` | `opencti.url` | `https://opencti.corp.internal` |
| `OPENCTI_TOKEN` | `opencti.token` | `abc123...` |
| `OPENCTI_SYNC_INTERVAL` | `opencti.sync_interval` | `3600` |

**Note:** OpenCTI sync and TypeDB features require the `zettelforge-enterprise` extension package.

---

## Minimal config.yaml

```yaml
storage:
  data_dir: ~/.amem

backend: sqlite

embedding:
  provider: fastembed
  model: nomic-ai/nomic-embed-text-v1.5-Q

llm:
  provider: ollama
  model: qwen3.5:9b
```

---

## Example Configurations by Use Case

### Local in-process (fully offline)

```yaml
llm:
  provider: local
  model: Qwen/Qwen2.5-3B-Instruct-GGUF
  extra:
    filename: qwen2.5-3b-instruct-q4_k_m.gguf
    n_ctx: 4096
```

### Local in-process with ONNX (AMD GPU)

```yaml
llm:
  provider: local
  local_backend: onnxruntime-genai
  model: microsoft/Phi-3-mini-4k-instruct-onnx
  extra:
    filename: phi3-mini-4k-instruct-q4.onnx
    provider: rocm
```

### Ollama (default config)

```yaml
llm:
  provider: ollama
  model: qwen3.5:9b
  url: http://localhost:11434
```

### LiteLLM -- OpenAI

```yaml
llm:
  provider: litellm
  model: gpt-4o
  api_key: ${OPENAI_API_KEY}
```

### LiteLLM -- Anthropic

```yaml
llm:
  provider: litellm
  model: claude-sonnet-4-20250514
  api_key: ${ANTHROPIC_API_KEY}
```

### LiteLLM -- multiple providers via environment variables

```yaml
llm:
  provider: litellm
  model: gpt-4o            # Switch model to change provider
  # API keys read from env: OPENAI_API_KEY, ANTHROPIC_API_KEY, etc.
```

### LiteLLM -- Groq (fast inference)

```yaml
llm:
  provider: litellm
  model: groq/llama-3.3-70b-versatile
  api_key: ${GROQ_API_KEY}
```

---

## LLM Quick Reference

ZettelForge configuration uses a layered resolution system: environment variables override `config.yaml`, which overrides `config.default.yaml`, which overrides hardcoded dataclass defaults in `src/zettelforge/config.py`. Access configuration via `get_config()` (cached `ZettelForgeConfig` singleton) or call `reload_config()` to force a re-read.

**Config sections** cover `storage`, `typedb` (enterprise), `neo4j` (opt-in path-query seam), `backend` (default `sqlite`), `embedding`, `llm`, `llm_ner`, `enrichment`, `extraction`, `retrieval`, `synthesis`, `governance` (`cloud_max_tlp`, `pii`, `limits`, `memory_defense`), `lance`, `cache`, `logging`, `telemetry`, `web`, `salience`, `spacing`, `decay`, `retrieval_weights`, `enterprise`, and `opencti` (enterprise).

**Key defaults (v2.9.0):** Data stored in `~/.amem`. Backend is `sqlite` (WAL mode + synchronized FTS5 BM25 lexical index + crash-safe enrichment ledger); Neo4j pathfinding is opt-in (`neo4j.pathfinding: false`); TypeDB is enterprise-only. Embedding runs in-process via fastembed (`nomic-ai/nomic-embed-text-v1.5-Q`, 768 dims, 8 ONNX threads). LLM defaults to Ollama (`qwen3.5:9b`, 180 s timeout, per-call-site `max_tokens_*` budgets). Cross-encoder reranking is enabled (`rerank_max_candidates: 8`, `rerank_doc_chars: 256`, `entity_max_fanout: 25`). `enrichment.enabled: true` controls both background enrichment dispatch and startup orphan replay. RFC-008 salience (`0.4`/`0.4`/`0.2`), spacing (`half_life_days: 30`), tiered decay (`hot`/`warm`/`cold`/`frozen` at 7/30/90 days, with durable CTI notes capped at `cold`), and retrieval weights (`salience_weight: 0.5`, multipliers `1.0`/`0.5`/`0.1`/`0.0`) ship enabled by default. `governance.cloud_max_tlp` defaults to `TLP:AMBER` (`ZETTELFORGE_CLOUD_MAX_TLP`) to guard cloud-LLM dispatch during `synthesize()`. MemSAD write-time defense (`governance.memory_defense`) ships in `audit` mode; Presidio PII (`governance.pii`) is disabled by default.

**For air-gapped deployments:** Keep `backend: sqlite` and use `provider: local` with `llama-cpp-python` or `onnxruntime-genai`. Pre-download embedding and LLM models before going offline.

**For cloud-connected deployments:** Use `provider: litellm` with `pip install zettelforge[litellm]` to access OpenAI, Anthropic, Google, Groq, Together AI, AWS Bedrock, and 100+ other providers through a single interface. Set `api_key` via `${ENV_VAR}` or rely on standard provider environment variables. Configure `governance.cloud_max_tlp` for synthesis egress protection; if `TLP:AMBER+STRICT` / `TLP:RED` notes must never leave the host across ingestion (`remember(evolve=True)`, `remember_with_extraction()`, `remember_report()`) and background enrichment, keep a local LLM provider (`ollama` or `local`) with no cloud fallback.
