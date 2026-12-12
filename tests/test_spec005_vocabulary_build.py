# ruff: noqa: S101
"""Check the standalone vocabulary build without a network or full STIX bundle."""

import json
from pathlib import Path

import pytest

from scripts.build_cti_vocabulary import SHA256, SOURCE, VERSION, build, project


def test_projection_keeps_only_active_names_and_ids() -> None:
    rows = [
        {
            "type": "tool",
            "name": "Example",
            "aliases": ["Other", "Example"],
            "x_mitre_aliases": ["Other", "Another"],
            "description": "discard",
        },
        {"type": "malware", "name": "Sample"},
        {"type": "intrusion-set", "name": "Team"},
        {"type": "tool", "name": "Retired", "revoked": True},
        {"type": "malware", "name": "Old", "x_mitre_deprecated": True},
        {"type": "relationship", "description": "discard"},
        {
            "type": "attack-pattern",
            "name": "Technique",
            "external_references": [
                {"source_name": "other", "external_id": "discard"},
                {"source_name": "mitre-attack", "external_id": "T0000"},
            ],
        },
    ]
    result = project(rows)
    assert result == project(rows[::-1])
    assert b"\r" not in result and result.endswith(b"\n")
    assert json.loads(result) == {
        "version": VERSION,
        "source": SOURCE,
        "sha256": SHA256,
        "license": "MITRE-ATTACK-LICENSE.txt",
        "entities": [
            ["intrusion-set", "Team"],
            ["malware", "Sample"],
            ["tool", "Example", "Another", "Other"],
        ],
        "techniques": {"T0000": "Technique"},
    }


def test_reject_unpinned_input_before_parsing(tmp_path: Path) -> None:
    source = tmp_path / "bundle.json"
    output = tmp_path / "names.json"
    source.write_bytes(b"not json")
    with pytest.raises(ValueError, match=SHA256):
        build(source, output)
    assert not output.exists()
