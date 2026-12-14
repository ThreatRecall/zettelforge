"""Offline tests for the ATHF Markdown import example."""

import runpy
from pathlib import Path

import pytest

import zettelforge
from zettelforge.config import reload_config

bridge = runpy.run_path(str(Path(__file__).parents[1] / "examples" / "athf_bridge.py"))

HUNT = """---
hunt_id: H-0042
title: Example exercise
techniques: [T1001]
platform: Linux
tlp: TLP:AMBER
---
## LEARN
Background: 192.0.2.10
## OBSERVE
Exercise notes.
## CHECK: exercise
192.0.2.11 and 192.0.2.11
## KEEP
CVE-2025-12345 and example.com
## References
192.0.2.12
"""


@pytest.mark.parametrize("header", ["[hunt_id]", "hunt_id: [", "title: only", "hunt_id: ''"])
def test_skips_invalid_frontmatter(tmp_path, header):
    path = tmp_path / "invalid.md"
    path.write_text(f"---\n{header}\n---\n", encoding="utf-8")
    assert bridge["parse_hunt"](path) is None


@pytest.mark.parametrize("fence", ["```", "~~~~"])
def test_fenced_headings_do_not_split_sections(tmp_path, fence):
    path = tmp_path / "fenced.md"
    path.write_text(
        f"""---
hunt_id: H-0042
---
## CHECK
{fence}text
## Notes
beacon.ops.example.net
{fence}
api.test.example.org.
## References
ignored.example.org
""",
        encoding="utf-8",
    )
    hunt = bridge["parse_hunt"](path)
    assert bridge["_hunt_iocs"](hunt["sections"]) == [
        {"type": "domain", "value": "beacon.ops.example.net"},
        {"type": "domain", "value": "api.test.example.org"},
    ]


def test_dry_run_is_parse_only(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(zettelforge, "get_memory_manager", lambda: pytest.fail("opened storage"))
    (tmp_path / "README.md").write_text(HUNT, encoding="utf-8")
    (tmp_path / "invalid.md").write_text("Not a hunt", encoding="utf-8")
    child = tmp_path / "nested"
    child.mkdir()
    (child / "H-0042.md").write_text(HUNT, encoding="utf-8")

    assert bridge["main"](["--dry-run", "-v", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert "Parsed 1 valid hunt" in output
    assert "Skipped invalid.md" in output
    assert "H-0042: Example exercise" in output
    assert "techniques=['T1001']  iocs=2" in output


@pytest.fixture
def manager(tmp_path, monkeypatch):
    try:
        with monkeypatch.context() as mp:
            mp.setenv("AMEM_DATA_DIR", str(tmp_path))
            mp.setenv("ZETTELFORGE_BACKEND", "sqlite")
            mp.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
            mp.setenv("ZETTELFORGE_LLM_PROVIDER", "mock")
            mp.setenv("ZETTELFORGE_ENRICHMENT_ENABLED", "false")
            reload_config()
            mm = zettelforge.MemoryManager(
                jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "vectors")
            )
            try:
                yield mm
            finally:
                mm.store.close()
    finally:
        reload_config()


def test_import_uses_stored_note_and_scoped_graph(tmp_path, manager):
    path = tmp_path / "H-0042.md"
    path.write_text(HUNT, encoding="utf-8")
    mm = manager
    note_id = bridge["ingest_hunt"](mm, bridge["parse_hunt"](path))
    note = mm.store.get_note_by_id(note_id)
    assert note.content.source_ref == "H-0042"
    assert note.metadata.domain == "cti"
    assert "**Platform:** Linux" in note.content.raw
    assert "## LEARN" in note.content.raw
    node = mm.store.get_kg_node("note", note_id)
    edges = mm.store.get_kg_edges_from(node["node_id"])
    indicators = [edge for edge in edges if edge["relationship"] == "INDICATES"]
    assert {
        mm.store.get_kg_node_by_id(edge["to_node_id"])["entity_value"] for edge in indicators
    } == {"192.0.2.11", "CVE-2025-12345"}
    assert all(edge["note_id"] == note_id for edge in indicators)
    assert all(edge["properties"]["tlp"] == "TLP:AMBER" for edge in indicators)
    technique = next(n for n in mm.store.get_all_kg_nodes() if n["entity_type"] == "attack_pattern")
    assert technique["entity_value"].upper() == "T1001"
    assert any(
        edge["relationship"] == "MENTIONED_IN" and edge["to_node_id"] == node["node_id"]
        for edge in mm.store.get_kg_edges_from(technique["node_id"])
    )
