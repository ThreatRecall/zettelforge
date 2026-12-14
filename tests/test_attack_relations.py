# ruff: noqa: S101
"""No real relationship descriptions or labels are needed by the test suite."""

import json
from pathlib import Path

import pytest

from benchmarks.qualification import attack_relations as attack
from benchmarks.qualification import common

DESCRIPTION = (
    "[North Group](https://example.com/sensitive) uses "
    "[Mint Tool](https://example.com/private).(Citation: reference)"
)


def sample():
    return [
        {"id": "a", "type": "intrusion-set", "name": "North Group", "aliases": ["Example"]},
        {"id": "b", "type": "tool", "name": "Mint Tool", "x_mitre_aliases": ["Paint"]},
        {"id": "c", "type": "malware", "name": "Other"},
        {
            "id": "r",
            "type": "relationship",
            "relationship_type": "uses",
            "source_ref": "a",
            "target_ref": "b",
            "description": DESCRIPTION,
        },
    ]


def test_matching_requires_description_direction_and_predicate():
    rows = sample()
    rows.append(dict(rows[-1], id="other", target_ref="c", description="Separate text"))
    calls = []

    def predict(text):
        calls.append(text)
        if text == "Separate text":
            yield "North Group", "USES", "Mint Tool", "asserted"
        else:
            yield "Mint Tool", "USES", "North Group", "candidate"
            yield "North Group", "TARGETS", "Mint Tool", "candidate"
            yield "North Group", "USES", "Other", "candidate"

    report = attack.evaluate(rows, predict)
    assert calls == ["North Group uses Mint Tool.", "Separate text"]
    assert report["counts"]["gold"] == 2
    assert report["metrics"]["matched"] == report["metrics"]["recall"] == 0
    assert report["metrics"]["other_or_unjudged_uses"] == 3
    assert "precision" not in report["metrics"]
    assert "North Group" not in json.dumps(report)


def test_aliases_and_shared_description_cannot_double_count():
    rows = sample()
    rows.append(dict(rows[-1], id="other", target_ref="c"))
    rows.append(dict(rows[-1], id="repeat"))

    def predict(text):
        yield "Example", "USES", "Paint", "candidate"
        yield "north-group", "USES", "MINT  TOOL", "asserted"
        yield "Example", "USES", "Other", "candidate"

    report = attack.evaluate(rows, predict)
    assert report["counts"]["descriptions"] == 1 and report["counts"]["gold"] == 2
    assert report["metrics"] == {
        "uses_predictions": 2,
        "matched": 2,
        "matched_by_origin": {"asserted": 1, "candidate": 1},
        "matched_without_alias_expansion": 1,
        "other_or_unjudged_uses": 0,
        "recall": 1,
    }
    rows.append({"id": "d", "type": "intrusion-set", "name": "Example"})
    assert attack.evaluate(rows, predict)["metrics"]["matched"] == 1


def test_active_scope_and_exclusions():
    rows = sample()
    rel = rows[-1]
    rows.extend(
        [
            dict(rel, id="empty", description=" "),
            dict(rel, id="citation", description=" (Citation: unseen)  (Citation: second)"),
            dict(rel, id="spanish", lang="es"),
            dict(rel, id="old", revoked=True),
            dict(rel, id="deprecated", x_mitre_deprecated=True),
            dict(rel, id="wrong", relationship_type="targets"),
            dict(rel, id="removed", target_ref="gone"),
            {"id": "gone", "type": "tool", "revoked": True},
        ]
    )
    assert attack.prepare(rows)[-1] == {
        "active_uses": 4,
        "missing": 1,
        "citation_only": 1,
        "non_english": 1,
        "descriptions": 1,
        "gold": 1,
    }
    with pytest.raises(ValueError, match="Ambiguous"):
        attack.prepare([*rows, rel])
    with pytest.raises(ValueError, match="No group"):
        attack.prepare(rows[:3])


def test_pin_matches_bundled_vocabulary_and_rejects_tampered_cache(tmp_path):
    root = Path(__file__).resolve().parents[1]
    pin = json.loads((root / "src/zettelforge/data/enterprise_names.json").read_bytes())
    assert (
        pin["version"],
        pin["source"],
        pin["sha256"],
    ) == (attack.VERSION, attack.SOURCE, attack.SHA256)
    (tmp_path / attack.SOURCE.rsplit("/", 1)[-1]).write_bytes(b"altered")
    with pytest.raises(ValueError, match="Hash mismatch"):
        attack.measure(tmp_path, common.CANDIDATE)


def test_product_component_uses_local_names_and_assertion_priority(tmp_path):
    predict = attack.extractor(common.CANDIDATE, tmp_path)
    results = list(predict("APT28 uses Mimikatz."))
    assert ("apt28", "USES", "mimikatz", "asserted") in results
    assert not list(tmp_path.iterdir())
