"""Regenerate docs/llms.txt from the published MkDocs navigation."""

from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import yaml

ROOT = Path(__file__).resolve().parents[1]

# Put scope and evidence ahead of the general API and historical design records.
TASKS = {
    "tutorials/01-quickstart.md": "Install the Python package and check your first local result.",
    "how-to/set-up-mcp-server.md": "Connect the seven ordinary CTI tools over stdio.",
    "how-to/resolve-aliases.md": "Trace an actor alias to the reporting behind it.",
    "how-to/review-a-hunt.md": "Compare a prior hunt with a later Sigma rule using ATT&CK technique IDs.",
    "how-to/replay-a-decision.md": "Record reviewed evidence and replay a decision after a correction.",
    "how-to/review-decisions-over-mcp.md": "Verify the four restricted reader tools and test denied access.",
    "reference/decision-memory.md": "Check revision history, source permissions and precedent eligibility.",
    "reference/mcp-protocol.md": "Inspect tool inputs, response fields and error handling.",
    "reference/qualification.md": "Check the measured version, experimental results and limits.",
}


def _entries(nav: list[dict]) -> Iterator[tuple[str, str]]:
    for entry in nav:
        for label, source in entry.items():
            if isinstance(source, list):
                yield from _entries(source)
            elif not source.startswith("brand/"):
                yield label, source


def _link(base: str, label: str, source: str) -> str:
    if not (ROOT / "docs" / source).is_file():
        raise FileNotFoundError(source)
    path = PurePosixPath(source)
    # MkDocs publishes a directory README at the directory root.
    slug = path.parent if path.name in {"index.md", "README.md"} else path.with_suffix("")
    url = base + "/" if slug == PurePosixPath(".") else f"{base}/{slug}/"
    link = f"- [{label}]({url})"
    if source in {"how-to/configure-opencti.md", "how-to/configure-typedb.md"}:
        link += " — Requires the Enterprise extension."
    return link


def render() -> str:
    config = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
    base = config["site_url"].rstrip("/")
    version = config["extra"]["version"]
    pages = {
        source: (group, _link(base, label, source))
        for section in config["nav"]
        for group, entries in section.items()
        if isinstance(entries, list)
        for label, source in _entries(entries)
    }

    lines = [
        "# ZettelForge",
        "",
        f"> Local, source-linked memory for cyber threat intelligence. Python 3.11+, MIT, v{version}.",
        "",
        (
            f"Install with `python -m pip install zettelforge=={version}`. "
            "For ordinary notes, run `python -m zettelforge.mcp`. This profile can write notes and "
            "recall can update access records. Check model downloads and provider settings before "
            "processing restricted material. The web dashboard requires `ZETTELFORGE_WEB_API_KEY`."
        ),
        "",
        (
            "For case review, use a separate host-configured decision reader. Verify the pinned "
            "server version and exact tool list before sharing a case ID. Keep the original "
            "evidence separate from later corrections. A precedent does not authorize an action."
        ),
        "",
        "## Start here",
        "",
    ]
    for source, summary in TASKS.items():
        _, link = pages.pop(source)
        lines.append(f"{link} — {summary}")

    last_group = None
    for group, link in pages.values():
        if group != last_group:
            lines.extend(["", f"## {group}", ""])
            last_group = group
        lines.append(link)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    (ROOT / "docs" / "llms.txt").write_text(render(), encoding="utf-8", newline="\n")
