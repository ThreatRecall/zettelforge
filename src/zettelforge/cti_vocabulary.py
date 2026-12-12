"""Offline names from Enterprise ATT&CK 20.1, under data/MITRE-ATTACK-LICENSE.txt.

The data file records the source URL and digest. It projects non-revoked,
non-deprecated STIX attack patterns to external ID and name, and intrusion
sets, tools and malware to type, name and sorted aliases (including
x_mitre_aliases). No descriptions, procedures or relationships are included.
"""

import json
import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

_DATA = json.loads((Path(__file__).parent / "data" / "enterprise_names.json").read_bytes())
_TECHNIQUES: dict[str, str] = _DATA["techniques"]
_TITLES = frozenset(" ".join(v.casefold().split()) for v in _TECHNIQUES.values())


def technique_name(identifier: str) -> str | None:
    """Return the active technique title only for an exact identifier."""
    return _TECHNIQUES.get(identifier.strip().upper())


def is_technique_name(query: str) -> bool:
    """Test a complete title, case-insensitively, without partial-name matching."""
    return " ".join(query.casefold().split()) in _TITLES


# Exclude ordinary words, personal names, generic programs and common abbreviations
# from the additional automatic mentions. Existing operator aliases take priority.
_AMBIGUOUS = frozenset(
    [
        "agenda",
        "anchor",
        "apostle",
        "armageddon",
        "aurora",
        "avenger",
        "axiom",
        "blackfly",
        "bumblebee",
        "cannon",
        "carbon",
        "chaos",
        "chimera",
        "cleaver",
        "confucius",
        "crimson",
        "crutch",
        "cuba",
        "denis",
        "donut",
        "dragonfly",
        "elfin",
        "epic",
        "equation",
        "expand",
        "explosive",
        "ferocious",
        "flame",
        "flamer",
        "gadolinium",
        "gazer",
        "goopy",
        "havoc",
        "helminth",
        "hildegard",
        "httpclient",
        "inception",
        "james",
        "karma",
        "kevin",
        "leafminer",
        "leviathan",
        "lucifer",
        "lurid",
        "mango",
        "mantis",
        "maze",
        "meek",
        "meteor",
        "milan",
        "mirage",
        "mosquito",
        "mythic",
        "newscaster",
        "ninja",
        "octopus",
        "page",
        "pandora",
        "patchwork",
        "peppy",
        "phosphorus",
        "ping",
        "play",
        "pony",
        "prestige",
        "proton",
        "raindrop",
        "rancor",
        "reaper",
        "regin",
        "responder",
        "route",
        "rover",
        "royal",
        "ruler",
        "samurai",
        "scorpion",
        "shark",
        "silence",
        "skid",
        "snake",
        "solar",
        "soldier",
        "spark",
        "strider",
        "tick",
        "trinity",
        "warzone",
        "waterbear",
        "whitefly",
        "wiper",
        "zlib",
    ]
)
_WORD = re.compile(r"\w+")
_SEPARATOR = re.compile(r"[\s-]+")


def _names() -> dict[str, tuple[str, str]]:
    # Ambiguous labels may denote a group and a software family, or multiple
    # products. Do not make an arbitrary choice based on source order.
    options = defaultdict(set)
    for kind, name, *aliases in _DATA["entities"]:
        bucket = "actor" if kind == "intrusion-set" else "tool"
        for term in (name, *aliases):
            key = _SEPARATOR.sub(" ", term.casefold().strip())
            if len(key) >= 4 and key not in _AMBIGUOUS and _WORD.match(key):
                options[key].add((bucket, name.lower()))
    return {k: next(iter(v)) for k, v in options.items() if len(v) == 1}


_NAMES = _names()


def alias_target(bucket: str, term: str) -> str | None:
    """Look up a single unambiguous alias within the requested entity family."""
    entry = _NAMES.get(_SEPARATOR.sub(" ", term.casefold().strip()))
    return entry[1] if entry and entry[0] == bucket else None


def _patterns() -> dict[str, re.Pattern[str]]:
    # Index by the first word to avoid a thousand-way alternation per token.
    groups = defaultdict(list)
    for name in _NAMES:
        first = _WORD.match(name)
        if first:
            groups[first.group()].append(r"[\s-]+".join(map(re.escape, name.split())))
    return {
        key: re.compile(
            "(?:" + "|".join(sorted(values, key=len, reverse=True)) + r")(?!\w)", re.IGNORECASE
        )
        for key, values in groups.items()
    }


_PATTERNS = _patterns()


def mentions(text: str) -> Iterator[tuple[str, re.Match[str]]]:
    """Yield longest non-overlapping vocabulary matches, preserving spelling."""
    end = 0
    for word in _WORD.finditer(text):
        if word.start() < end:
            continue
        pattern = _PATTERNS.get(word.group().casefold())
        if pattern and (match := pattern.match(text, word.start())):
            entry = _NAMES.get(_SEPARATOR.sub(" ", match.group().casefold()))
            if entry:
                end = match.end()
                yield entry[0], match
