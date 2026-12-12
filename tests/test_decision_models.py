"""Spec 006 input contracts for the decision graph."""

# ruff: noqa: S101

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from zettelforge.decision_models import Decision, Fact, Scope, SourceStatus, as_utc

WHEN = datetime(2026, 12, 9, 9, 0, tzinfo=timezone(timedelta(hours=-6)))
UTC_WHEN = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
FACT = dict(
    domain="cti",
    fact_id="exception",
    revision_id="f1",
    source_id="memo",
    subject_type="team",
    subject="Response",
    predicate="covered_by",
    object_type="policy",
    object_value="Policy 42",
    reviewer="Pat",
    valid_from=WHEN,
    valid_until=WHEN + timedelta(days=1),
    quote_start=0,
    quote_end=9,
    tlp="AMBER_STRICT",
)
DECISION = dict(
    domain="cti",
    case_id="case",
    revision_id="d1",
    disposition="closed",
    rationale="TLP:GREEN\nReviewed the exception.",
    analyst="Sam",
    policy_revision="p1",
    decided_at=WHEN,
    evidence=("f1",),
    exception_revision_id="f1",
    tlp="tlp:amber+strict",
)
SOURCE = dict(
    domain="cti",
    source_id="memo",
    owner="Ops",
    reconciled_at=WHEN,
    refresh_seconds=3600,
    tlp="white",
)


@pytest.mark.parametrize(
    ("model", "data", "timestamp"),
    [
        (Fact, FACT, "valid_from"),
        (Decision, DECISION, "decided_at"),
        (SourceStatus, SOURCE, "reconciled_at"),
    ],
)
def test_replay_contracts(model, data, timestamp):
    record = model(**data)
    assert getattr(record, timestamp) == UTC_WHEN
    assert getattr(record, timestamp).tzinfo is UTC
    assert record.tlp == ("TLP:CLEAR" if model is SourceStatus else "TLP:AMBER+STRICT")
    assert model.model_validate_json(record.model_dump_json()) == record
    with pytest.raises(ValidationError):
        record.domain = "changed"
    with pytest.raises(ValidationError):
        model(**data, recorded_at=WHEN)
    with pytest.raises(ValidationError):
        model(**(data | {timestamp: WHEN.replace(tzinfo=None)}))
    with pytest.raises(ValidationError):
        model(**(data | {timestamp: WHEN.isoformat()}))
    with pytest.raises(ValidationError):
        model(**{k: v for k, v in data.items() if k != "tlp"})
    with pytest.raises(ValidationError):
        model.model_validate(record.model_copy(update={"tlp": "UNRECOGNIZED"}))


def test_utc_range_and_timezone():
    assert as_utc(WHEN) == UTC_WHEN
    with pytest.raises(ValueError, match="timezone-aware"):
        as_utc(datetime.min)
    with pytest.raises(ValueError, match="UTC datetime range"):
        as_utc(datetime.min.replace(tzinfo=timezone(timedelta(hours=1))))


def test_access_scope_keeps_deny_all_distinct_from_no_allowlist():
    assert Scope(domain="cti", max_tlp="GREEN").source_ids is None
    denied = Scope(domain="cti", max_tlp="green", source_ids=frozenset())
    assert denied.max_tlp == "TLP:GREEN"
    assert Scope.model_validate_json(denied.model_dump_json()).source_ids == frozenset()
    with pytest.raises(ValidationError):
        Scope(domain="cti", max_tlp="GREEN", source_ids={"memo"})


@pytest.mark.parametrize("invalid", ["", " ", "TLP: ", "TLP:unknown", "TLP:TLP:RED", None])
def test_no_implicit_handling_fallback(invalid):
    with pytest.raises(ValidationError):
        Scope(domain="cti", max_tlp=invalid)
    with pytest.raises(ValidationError):
        Fact(**(FACT | {"tlp": invalid}))


@pytest.mark.parametrize(
    "fields",
    [
        {"fact_id": " "},
        {"subject": "team\nhidden"},
        {"domain": " cti"},
        {"source_id": "x" * 257},
        {"quote_start": -1},
        {"quote_start": True},
        {"quote_start": 9},
        {"quote_end": 0},
        {"valid_until": UTC_WHEN},
        {"valid_until": WHEN - timedelta(days=1)},
        {"prior_revision_id": "f1"},
        {"retracted": True},
        {"kind": "proposed"},
    ],
)
def test_invalid_fact(fields):
    with pytest.raises(ValidationError):
        Fact(**(FACT | fields))


@pytest.mark.parametrize(
    "fields",
    [
        {"evidence": ()},
        {"evidence": ("f1", "f1")},
        {"evidence": ("f1", "d1")},
        {"evidence": ("f1", "d0"), "prior_revision_id": "d0"},
        {"evidence": tuple(f"f{i}" for i in range(129))},
        {"evidence": ("f1", "")},
        {"evidence": ["f1"]},
        {"exception_revision_id": "f2"},
        {"prior_revision_id": "d1"},
        {"reversed": True},
        {"rationale": "  \n\t "},
        {"rationale": "Justification\n\ufeffTLP:RED"},
        {"rationale": "Case notes\rTLP:RED\rSensitive details"},
        {"outcome": "Updated\u2028TLP:RED"},
        {"outcome": "  tlp : red\nreviewed"},
        {"outcome": "TLP:unknown"},
        {"outcome": "hidden\x00"},
        {"disposition": "TLP:RED"},
    ],
)
def test_invalid_decision(fields):
    with pytest.raises(ValidationError):
        Decision(**(DECISION | fields))


def test_prior_revisions_and_restricted_outcomes():
    fact = Fact(**FACT, retracted=True, prior_revision_id="f0")
    assert fact.retracted
    verdict = Decision(
        **(DECISION | {"tlp": "RED"}),
        prior_revision_id="d0",
        reversed=True,
        outcome="TLP:RED\nReopened",
    )
    assert verdict.reversed
    assert verdict.evidence == ("f1",)
    assert verdict.tlp == "TLP:RED"


@pytest.mark.parametrize(
    "fields",
    [
        {"owner": ""},
        {"refresh_seconds": 0},
        {"refresh_seconds": True},
        {"refresh_seconds": 2**31},
        {"blocked": "false"},
        {"conflicting": 1},
    ],
)
def test_invalid_source_status(fields):
    with pytest.raises(ValidationError):
        SourceStatus(**(SOURCE | fields))
