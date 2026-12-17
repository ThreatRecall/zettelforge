# ruff: noqa: S101
"""Keep published discovery files aligned with the site and both MCP profiles."""

import json
import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from scripts import build_llms
from zettelforge.mcp import TOOLS
from zettelforge.mcp.decisions import _TOOLS as DECISION_TOOLS

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/zettelforge/SKILL.md"


def test_documentation_index_matches_site_and_package() -> None:
    index = (ROOT / "docs/llms.txt").read_text(encoding="utf-8")
    assert index == build_llms.render(), "Run python scripts/build_llms.py"
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert f"zettelforge=={project['version']}" in index
    links = re.findall(r"\]\(([^)]+)\)", index)
    assert len(links) == len(set(links))
    for link in links:
        parts = urlsplit(link)
        assert parts.scheme == "https" and parts.netloc == "docs.threatrecall.ai"
        assert parts.path.endswith("/") and ".md" not in parts.path
        directory = ROOT / "docs" / parts.path.strip("/")
        assert (
            directory.with_name(directory.name + ".md").is_file()
            or (directory / "README.md").is_file()
        ), link
    assert {
        "https://docs.threatrecall.ai/adr/",
        "https://docs.threatrecall.ai/how-to/review-a-hunt/",
        "https://docs.threatrecall.ai/how-to/replay-a-decision/",
        "https://docs.threatrecall.ai/how-to/review-decisions-over-mcp/",
        "https://docs.threatrecall.ai/reference/decision-memory/",
    } <= set(links)


def test_installable_skill_matches_both_profiles() -> None:
    assert list((ROOT / "skills").rglob("SKILL.md")) == [SKILL]
    assert not list((ROOT / "docs").rglob("SKILL.md"))
    header, frontmatter, body = SKILL.read_text(encoding="utf-8").split("---", 2)
    assert header == ""
    metadata = yaml.safe_load(frontmatter)
    assert metadata["name"] == SKILL.parent.name
    assert 0 < len(metadata["description"]) <= 1024
    reader, ordinary = body.split("## Find the source of a note")
    for section, tools in ((reader, DECISION_TOOLS), (ordinary, TOOLS)):
        assert set(re.findall(r"`(zettelforge_\w+)`", section)) == {t["name"] for t in tools}


def test_context7_only_reads_current_guides() -> None:
    config = json.loads((ROOT / "context7.json").read_bytes())
    assert set(config["folders"]) == {"docs/tutorials", "docs/how-to", "docs/reference"}
    assert all((ROOT / folder).is_dir() for folder in config["folders"])
