"""Validated inputs for reviewed facts, analyst decisions and current read restrictions."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from zettelforge.governance_validator import normalize_tlp, source_tlp, tlp_allowed, tlp_rank


def as_utc(dt: datetime) -> datetime:
    """Require an explicit time zone so local machine settings never affect replay."""
    if not isinstance(dt, datetime) or dt.utcoffset() is None:
        raise ValueError("A timezone-aware datetime is required")
    try:
        return dt.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("Timestamp outside the UTC datetime range") from exc


def _identifier(value: str) -> str:
    # Reject ambiguous keys instead of silently trimming and merging identities.
    if value != value.strip() or not value.isprintable():
        raise ValueError("Expected a printable identifier without surrounding whitespace")
    return value


def _text(value: str) -> str:
    if not value.strip() or "\x00" in value:
        raise ValueError("Expected nonblank text without NUL characters")
    return value


def _marking(value: str) -> str:
    # Legacy note handling accepts unmarked text and applies fallbacks for unknown
    # markings. Neither is a valid input for a reviewed record or read ceiling.
    if tlp_rank(value, unknown_rank=-1) < 0 or not (canonical := normalize_tlp(value)):
        raise ValueError("Expected an explicit, recognized TLP marking")
    return canonical


_Id = Annotated[str, Field(min_length=1, max_length=256), AfterValidator(_identifier)]
_Endpoint = Annotated[str, Field(min_length=1, max_length=2048), AfterValidator(_identifier)]
_Text = Annotated[str, Field(max_length=16384), AfterValidator(_text)]
_TLP = Annotated[str, Field(max_length=32), AfterValidator(_marking)]
_Instant = Annotated[datetime, AfterValidator(as_utc)]


class _Record(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        revalidate_instances="always",
        hide_input_in_errors=True,
    )

    domain: _Id


class Scope(_Record):
    """Current authorization. An empty set denies every source, None allows all in scope."""

    max_tlp: _TLP
    source_ids: frozenset[_Id] | None = None


class _Revision(_Record):
    revision_id: _Id
    prior_revision_id: _Id | None = None
    tlp: _TLP

    @model_validator(mode="after")
    def _no_self_reference(self) -> Self:
        if self.prior_revision_id == self.revision_id:
            raise ValueError("A revision cannot supersede itself")
        return self


class Fact(_Revision):
    """One reviewed, directed assertion with half-open time and character ranges."""

    fact_id: _Id
    source_id: _Id
    subject_type: _Id
    subject: _Endpoint
    predicate: _Id
    object_type: _Id
    object_value: _Endpoint
    valid_from: _Instant
    valid_until: _Instant | None = None
    reviewer: _Id
    quote_start: int = Field(ge=0)
    quote_end: int = Field(gt=0)
    kind: Literal["observation", "inference"] = "observation"
    retracted: bool = False

    @model_validator(mode="after")
    def _check_fact(self) -> Self:
        if self.quote_end <= self.quote_start:
            raise ValueError("Quote offsets must describe a nonempty span")
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            raise ValueError("The validity interval must be positive")
        if self.retracted and self.prior_revision_id is None:
            raise ValueError("A retraction requires a prior revision")
        return self


class Decision(_Revision):
    """One analyst verdict and the exact fact revisions used to reach it."""

    case_id: _Id
    disposition: _Id
    rationale: _Text
    analyst: _Id
    policy_revision: _Id
    decided_at: _Instant
    evidence: tuple[_Id, ...] = Field(min_length=1, max_length=128)
    exception_revision_id: _Id | None = None
    outcome: _Text | None = None
    reversed: bool = False

    @model_validator(mode="after")
    def _check_decision(self) -> Self:
        ids = set(self.evidence)
        if len(ids) != len(self.evidence):
            raise ValueError("Each evidence revision must be distinct")
        if self.revision_id in ids or self.prior_revision_id in ids:
            raise ValueError("A decision revision cannot serve as its own evidence")
        if self.exception_revision_id is not None and self.exception_revision_id not in ids:
            raise ValueError("The exception must be an evidence revision")
        if self.reversed and self.prior_revision_id is None:
            raise ValueError("A reversal requires a prior revision")
        # Normalize line boundaries for header detection only. Preserve the
        # analyst's original formatting in the immutable record.
        content = "\n".join((self.disposition, self.rationale, self.outcome or ""))
        if not tlp_allowed(source_tlp("\n".join(content.splitlines())), self.tlp):
            raise ValueError("The decision marking is below a text header")
        return self


class SourceStatus(_Record):
    """A source owner's current access restrictions and reconciliation watermark."""

    source_id: _Id
    owner: _Id
    reconciled_at: _Instant
    refresh_seconds: int = Field(gt=0, le=2**31 - 1)
    tlp: _TLP
    blocked: bool = False
    conflicting: bool = False
