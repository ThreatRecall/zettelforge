#!/usr/bin/env python3
"""Ingest completed ATHF hunts into ZettelForge.

Read LOCK-pattern markdown, link MITRE techniques and record indicators
from CHECK and KEEP in the same graph as the stored memory note.

Usage:
    python examples/athf_bridge.py /path/to/hunts/
    python examples/athf_bridge.py /path/to/hunts/H-0042.md
    python examples/athf_bridge.py --dry-run /path/to/hunts/
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from zettelforge import MemoryManager

_FRONTMATTER_RE = re.compile(r"^---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", re.DOTALL)
_SECTION_RE = re.compile(r"^ {0,3}##[ \t]+([^:\s]*)")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_IOC_PATTERNS = {
    "ipv4": re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    "domain": re.compile(
        r"(?<![\w.-])(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+"
        r"[a-zA-Z]{2,63}(?![\w-]|\.\w)"
    ),
    "md5": re.compile(r"\b[a-fA-F0-9]{32}\b"),
    "sha256": re.compile(r"\b[a-fA-F0-9]{64}\b"),
    "cve": re.compile(r"\bCVE-\d{4}-\d{4,}\b", re.IGNORECASE),
}

_DOMAIN_EXCLUDE = {
    "github.com",
    "example.com",
    "microsoft.com",
    "apple.com",
    "google.com",
    "splunk.com",
    "crowdstrike.com",
    "mitre.org",
}


def _sections(body: str) -> dict[str, str]:
    """Keep fenced evidence intact and stop at the next Markdown heading."""
    sections: dict[str, list[str]] = {"learn": [], "observe": [], "check": [], "keep": []}
    current = ""
    fence = ""
    for line in body.splitlines():
        if marker := _FENCE_RE.match(line):
            delimiter, tail = marker.groups()
            if not fence:
                fence = delimiter
            elif delimiter.startswith(fence) and not tail.strip():
                fence = ""
        elif not fence and (heading := _SECTION_RE.match(line)):
            current = heading.group(1).lower()
        if current in sections:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items()}


def parse_hunt(path: Path) -> dict | None:
    """Return a parsed hunt, skipping missing or malformed frontmatter."""
    text = path.read_text(encoding="utf-8-sig")
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return None

    try:
        fm = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return None
    if (
        not isinstance(fm, dict)
        or not isinstance(fm.get("hunt_id"), str)
        or not fm["hunt_id"].strip()
    ):
        return None

    for key in ("techniques", "tactics", "platform", "tags"):
        values = fm.get(key) or []
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            return None
        fm[key] = values

    body = text[match.end() :]
    return {"path": str(path), "frontmatter": fm, "body": body, "sections": _sections(body)}


def extract_iocs(text: str) -> list[dict[str, str]]:
    """Pull distinct indicators from text, excluding common benign domains."""
    iocs = []
    seen: set[str] = set()
    for ioc_type, pattern in _IOC_PATTERNS.items():
        for match in pattern.finditer(text):
            value = match.group(0)
            if ioc_type == "domain" and value.lower() in _DOMAIN_EXCLUDE:
                continue
            if value not in seen:
                seen.add(value)
                iocs.append({"type": ioc_type, "value": value})
    return iocs


def _hunt_iocs(sections: dict[str, str]) -> list[dict[str, str]]:
    return extract_iocs(sections["check"] + "\n" + sections["keep"])


def ingest_hunt(mm: MemoryManager, hunt: dict, *, verbose: bool = False) -> str:
    """Store a hunt and link indicators to the persisted note with provenance."""
    fm = hunt["frontmatter"]
    hunt_id = fm["hunt_id"]
    header = (
        f"# {hunt_id}: {fm.get('title', hunt_id)}\n\n"
        f"**Status:** {fm.get('status', 'unknown')} | **Date:** {fm.get('date', '')}\n"
        f"**Tactics:** {', '.join(fm['tactics'])} | "
        f"**Techniques:** {', '.join(fm['techniques'])}\n"
        f"**Platform:** {', '.join(fm['platform'])} | **Tags:** {', '.join(fm['tags'])}\n"
    )
    # remember() indexes technique IDs as attack_pattern -> MENTIONED_IN -> note.
    note, _ = mm.remember(
        header + "\n" + hunt["body"],
        source_type="ingestion",
        source_ref=hunt_id,
        domain="cti",
        tlp=fm.get("tlp"),
    )
    note_id: str = note.id
    # Respect any redactions that the manager applied to the note.
    iocs = _hunt_iocs(_sections(note.content.raw))
    for ioc in iocs:
        mm.store.add_kg_edge(
            "note",
            note_id,
            "indicator",
            ioc["value"],
            "INDICATES",
            note_id=note_id,
            properties={"tlp": note.metadata.tlp},
        )
    if verbose:
        print(f"  {hunt_id} -> {note_id} ({len(iocs)} indicators)")
    return note_id


def find_hunts(root: Path) -> list[Path]:
    """Find candidate Markdown files, excluding ATHF documentation."""
    skip = {
        "README.md",
        "FORMAT_GUIDELINES.md",
        "INDEX.md",
        "AGENTS.md",
        "WEEKLY_SUMMARY_TEMPLATE.md",
    }
    return sorted(
        p for p in root.rglob("*.md") if p.name not in skip and p.is_file() and not p.is_symlink()
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest ATHF hunt files into ZettelForge memory.")
    parser.add_argument("path", type=Path, help="Hunt file or directory of hunts")
    parser.add_argument("--dry-run", action="store_true", help="Parse only, don't ingest")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    if args.path.is_file():
        paths = [args.path]
    elif args.path.is_dir():
        paths = find_hunts(args.path)
    else:
        print(f"Error: {args.path} not found", file=sys.stderr)
        return 1

    parsed = []
    failed = False
    for path in paths:
        try:
            hunt = parse_hunt(path)
        except (OSError, UnicodeError) as exc:
            print(f"Cannot read {path}: {exc}", file=sys.stderr)
            failed = True
            continue
        if hunt:
            parsed.append(hunt)
        elif args.verbose:
            print(f"  Skipped {path.name} (invalid hunt frontmatter)")

    print(f"Parsed {len(parsed)} valid hunt(s)")
    if args.dry_run or not parsed:
        for hunt in parsed:
            fm = hunt["frontmatter"]
            print(f"  {fm['hunt_id']}: {fm.get('title', '?')}")
            print(
                f"    techniques={fm['techniques']}  iocs={len(_hunt_iocs(hunt['sections']))}  status={fm.get('status')}"
            )
        return int(failed)

    from zettelforge import get_memory_manager

    mm = get_memory_manager()
    ingested = 0
    for hunt in parsed:
        try:
            ingest_hunt(mm, hunt, verbose=args.verbose)
            ingested += 1
        except Exception as exc:
            print(f"Failed {hunt['frontmatter']['hunt_id']}: {exc}", file=sys.stderr)
            failed = True

    print(f"Ingested {ingested}/{len(parsed)} hunts into ZettelForge")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
