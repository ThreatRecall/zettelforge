"""
Memory Note Schema - A-MEM Zettelkasten-inspired
Roland Fleet Agentic Memory Architecture V1.0
"""

from dataclasses import field as dataclass_field
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from pydantic.dataclasses import dataclass as pydantic_dataclass


class Content(BaseModel):
    """Raw content and source metadata"""

    raw: str
    source_type: str  # conversation | task_output | ingestion | observation
    source_ref: str  # subagent:task_id or conversation:session_id
    previous_raw: str | None = None  # Original content before evolution (for rollback)


class Semantic(BaseModel):
    """LLM-generated semantic enrichment"""

    context: str  # One-sentence contextual summary
    keywords: list[str] = Field(default_factory=list, max_length=7)
    tags: list[str] = Field(default_factory=list, max_length=5)
    entities: list[str] = Field(default_factory=list)


class Embedding(BaseModel):
    """Embedding vector and metadata"""

    model: str = "nomic-ai/nomic-embed-text-v1.5-Q"
    vector: list[float] = Field(default_factory=list)
    dimensions: int = 768
    input_hash: str = ""  # SHA256 of concatenated text fields


class Links(BaseModel):
    """Conceptual links to other notes"""

    related: list[str] = Field(default_factory=list)
    superseded_by: str | None = None
    supersedes: list[str] = Field(default_factory=list)  # Notes this note supersedes
    causal_chain: list[str] = Field(default_factory=list)


class VulnerabilityMeta(BaseModel):
    """Structured CVE scoring fields — populated during OpenCTI sync, not text extraction.

    Mirrors the subset of OpenCTI's 32 CVSS fields that ZettelForge needs for
    prioritisation workflows: base score, vector string, EPSS exploitation
    probability, and CISA KEV membership.
    """

    cvss_v3_score: float | None = None  # 0.0–10.0; None if not yet scored
    cvss_v3_vector: str | None = None  # e.g. "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"
    epss_score: float | None = None  # 0.0–1.0, daily exploitation probability
    epss_percentile: float | None = None  # 0.0–1.0, relative to all scored CVEs
    cisa_kev: bool = False  # True if in CISA Known Exploited Vulnerabilities catalog


@pydantic_dataclass
class DetectionMeta:
    """Structured detection-rule metadata for Sigma/YARA ingest."""

    cccs_tier: str | None = None
    source_path: str | None = None
    mitre_att: list[str] = dataclass_field(default_factory=list)
    category: str | None = None
    technique: str | None = None
    author: str | None = None
    fingerprint: str | None = None
    hash_of_sample: list[str] = dataclass_field(default_factory=list)
    logsource: dict[str, str] = dataclass_field(default_factory=dict)
    rule_level: str | None = None
    rule_status: str | None = None
    references: list[str] = dataclass_field(default_factory=list)
    falsepositives: list[str] = dataclass_field(default_factory=list)
    fields: list[str] = dataclass_field(default_factory=list)


class Tier(str):
    HOT = "hot"
    WARM = "warm"
    COLD = "cold"
    FROZEN = "frozen"


class Metadata(BaseModel):
    """Note lifecycle and access metadata"""

    access_count: int = 0
    last_accessed: str | None = None
    evolution_count: int = 0
    confidence: float = 1.0  # Decays for inferred/evolved content
    ttl: int | None = None  # Time-to-live in days
    domain: str = "general"  # security_ops | project | personal | research
    persistence_semantics: str = "memory"  # knowledge, memory, wisdom, intelligence
    ttl_anchor: str | None = None  # ISO timestamp for TTL calculation (set on backfill)
    tier: str = "B"  # Epistemic tier: A (authoritative) | B (operational) | C (support)
    importance: int = 5  # 1-10 scale, used by extraction phase for prioritization
    tlp: str = ""  # TLP marking: WHITE, GREEN, AMBER, RED, or empty (unclassified)
    stix_confidence: int = -1  # STIX confidence 0-100, -1 = unset
    vuln: VulnerabilityMeta | None = None  # Populated for CVE notes during OpenCTI sync
    detection: DetectionMeta | None = None  # Structured detection-rule metadata

    # ── RFC-008: Memory Salience & Spacing Effect ──────────────────────────
    # Salience (Von Restorff): how distinctive and high-signal this note is
    salience_score: float = 0.5  # 0.0–1.0, default neutral
    salience_breakdown: dict = Field(
        default_factory=dict
    )  # {distinctiveness, signal_weight, isolation}
    last_salience_update: str | None = None  # ISO 8601, recomputed on entity update + weekly batch

    # Spacing (Reinforcement): confirmed retrievals strengthen memory
    reinforcement_counter: int = 0  # Times analyst confirmed retrieval was useful
    memory_tier: str = Tier.WARM  # hot | warm | cold | frozen; drives retrieval priority


class MemoryNote(BaseModel):
    """Complete memory note schema"""

    id: str  # note_YYYYMMDD_HHMMSS_<uuid hex> or legacy ID
    version: int = 1
    created_at: str  # ISO 8601 timestamp
    updated_at: str  # ISO 8601 timestamp
    evolved_from: str | None = None
    evolved_by: list[str] = Field(default_factory=list)

    content: Content
    semantic: Semantic
    embedding: Embedding
    links: Links = Field(default_factory=Links)
    metadata: Metadata = Field(default_factory=Metadata)

    def increment_access(self) -> None:
        """Track note access for maintenance decisions."""
        self.metadata.access_count += 1
        self.metadata.last_accessed = datetime.now(UTC).replace(tzinfo=None).isoformat()

    def increment_evolution(self, evolved_by_note_id: str | None = None) -> None:
        """Record evolution event."""
        self.metadata.evolution_count += 1
        if evolved_by_note_id:
            self.evolved_by.append(evolved_by_note_id)
        self.updated_at = datetime.now(UTC).replace(tzinfo=None).isoformat()
        # Confidence decay: evolved notes lose confidence
        self.metadata.confidence = min(self.metadata.confidence, 0.95)

    def should_flag_for_review(self) -> bool:
        """Check if note should be flagged for human review."""
        return self.metadata.confidence < 0.5 or self.metadata.evolution_count > 5

    def is_expired(self, ttl_days: dict[str, int] | None = None) -> bool:
        """Check if this note has expired based on its persistence semantics.

        Args:
            ttl_days: Override TTL per type. Defaults:
                knowledge=None (never), memory=30, wisdom=90, intelligence=7
        """
        return is_note_expired(
            self.metadata.persistence_semantics,
            self.metadata.ttl_anchor,
            self.created_at,
            self.updated_at,
            ttl_days,
        )

    def eligible(
        self,
        *,
        domain: str | None = None,
        max_tlp: str | None = None,
        include_expired: bool = False,
        exclude_superseded: bool = True,
    ) -> bool:
        """Use the current note's domain, marking and lifecycle before ranking."""
        from zettelforge.governance_validator import tlp_allowed

        return (
            (not domain or self.metadata.domain == domain)
            and (not exclude_superseded or not self.links.superseded_by)
            and tlp_allowed(self.metadata.tlp, max_tlp)
            and (include_expired or not self.is_expired())
        )

    @staticmethod
    def infer_persistence(source_type: str, domain: str = "") -> str:
        """Infer persistence semantics from source type and domain."""
        if source_type in ("ingestion", "report") and domain == "cti":
            return "knowledge"
        if source_type == "synthesis":
            return "wisdom"
        if source_type == "task_output" and domain != "cti":
            return "intelligence"
        return "memory"  # default for conversation, mcp, unknown


def is_note_expired(
    persistence_semantics: str,
    ttl_anchor: str | None,
    created_at: str,
    updated_at: str,
    ttl_days: dict[str, int] | None = None,
    *,
    at_time: datetime | str | None = None,
) -> bool:
    """Shared lifecycle computation for materialized notes and SQLite queries."""
    defaults: dict[str, int | None] = {
        "knowledge": None,
        "memory": 30,
        "wisdom": 90,
        "intelligence": 7,
    }
    ttls: dict[str, int | None] = {**defaults, **(ttl_days or {})}

    ttl = ttls.get(persistence_semantics)
    if ttl is None:
        return False  # knowledge never expires

    anchor = ttl_anchor or created_at
    if not anchor:
        return False

    def _to_utc_naive(ts: str | datetime) -> datetime:
        dt = ts if isinstance(ts, datetime) else datetime.fromisoformat(ts)
        if dt.tzinfo is not None:
            return dt.astimezone(UTC).replace(tzinfo=None)
        return dt

    cutoff = (
        _to_utc_naive(at_time) if at_time is not None else datetime.now(UTC).replace(tzinfo=None)
    )
    try:
        anchor_dt = _to_utc_naive(anchor)
        # Later backfills or accesses cannot retroactively renew a source.
        if at_time is not None and anchor_dt > cutoff:
            anchor_dt = _to_utc_naive(created_at)
        if updated_at:
            last_access = _to_utc_naive(updated_at)
            if at_time is None or last_access <= cutoff:
                anchor_dt = max(anchor_dt, last_access)
        return (cutoff - anchor_dt).days > ttl
    except (ValueError, TypeError):
        return False
