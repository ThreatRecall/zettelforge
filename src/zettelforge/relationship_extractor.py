"""Local, unreviewed directed relationship candidates from affirmative CTI prose.

Only match a whole clause with one typed subject and explicit objects. A candidate
is a reading of the source text, never a verified fact. No corpus labels, model
calls, cross-sentence joins, validity intervals or pronoun resolution.
"""

import re
from dataclasses import dataclass

from .cti_vocabulary import alias_target, is_technique_name
from .entity_indexer import _CLAUSE_BREAK, _UNCERTAIN, mention_type

_MAX_SCAN = 65_536
_MAX_SENTENCE = 1_024
_MAX_CANDIDATES = 32


@dataclass(frozen=True, slots=True)
class RelationshipCandidate:
    """Mention surfaces use index spelling, before operator alias resolution."""

    from_type: str
    from_value: str
    relationship: str
    to_type: str
    to_value: str
    start: int
    end: int


# Reject uncertainty anywhere, including the text following the second mention.
# Retaining the full sentence avoids turning a qualified quote into a shorter claim.
_REJECT = re.compile(
    r"\b(?:or|nor|either|neither|except|but|however|instead|rather than|"
    r"along with|as well as|whether|can|cannot|will|unlikely|suspect\w*|"
    r"alleg\w*|rumou?red|potential|possible|perhaps|uncertain|unverified|"
    r"disprov\w*|den(?:y|ies|ial)|false|example\w*|hypothes\w*|simulat\w*|"
    r"test(?:ed|ing)?|claim\w*|doubt\w*|appear\w*|seem\w*|plan(?:s|ned)?|"
    r"attempt(?:s|ed)?|fail(?:s|ed)?|mistakenly|incorrectly|hypothetically|"
    r"wrongly|untrue|refut\w*|retract\w*|debunk\w*|supposed\w*|believ\w*)\b|[?;|&/]",
    re.I,
)
# Keep auxiliaries adjacent to their verb. In particular, "X was used ..."
# must never fall through to the active rule if 'by Y' is absent.
_PREDICATE = re.compile(
    r" (?:also )?(?:(?P<aux>is|was|has been|had been|has|had|is being|was being) )?"
    r"(?:(?P<observed>observed|seen|found|known)(?P<infinitive> to)? )?"
    r"(?:(?:actively|also|currently|previously|recently|frequently|widely|primarily|first|initially|specifically) )?"
    r"(?:(?P<USES>use|uses|used|using|deploys|deployed|deploying|"
    r"utilizes|utilized|utilizing|employs|employed|employing|leverages|leveraged|leveraging)"
    r"|(?P<TARGETS>target|targets|targeted|targeting)"
    r"|(?P<EXPLOITS>exploit|exploits|exploited|exploiting)"
    r"|(?P<ATTRIBUTED_TO>attributed to)) ",
    re.I,
)
_LEAD = re.compile(
    r"^(?:(?:in|during|since) (?:[a-z]+ )?(?:19|20)[0-9]{2},? |"
    r"(?:recently|previously|meanwhile|additionally|more recently),? |"
    r"(?:we|researchers|analysts) (?:have )?(?:found|observed|confirmed|discovered) that )",
    re.I,
)
_OBSERVED = re.compile(r"^(?:we|researchers|analysts) (?:have )?(?:observed|saw|detected) ", re.I)
_TRAILING = re.compile(
    r" (?:to|for|during|against|since|(?<!known )as|in|on|via|through|with|from|at|which|that|by) "
    r"|, (?:a|an|which|where|according to|including|specifically|primarily|similar|often) ",
    re.I,
)
# A type noun next to a name supplies evidence of its role without relying on
# a static dictionary of groups, software or victims.
_ROLES = {
    "actor": "actor|group|gang|apt group|threat actor|threat group|hacking group|ransomware gang",
    "tool": "malware|tool|backdoor|trojan|rat|ransomware|botnet|loader|implant|framework|utility|spyware|adware|downloader|surveillanceware|web shell|payload|dropper|rootkit|stealer|infostealer|wiper|worm|virus|uploader|dll|app",
    "campaign": "campaign|operation",
    "cve": "vulnerability|flaw",
}
_ROLE = "|".join(f"(?P<{kind}>{pattern})" for kind, pattern in _ROLES.items())
_PREFIX = re.compile(rf"^(?:{_ROLE}) (?:(?:dubbed|named|called|known as|tracked as) )?", re.I)
_SUFFIX = re.compile(rf" (?:{_ROLE})$", re.I)
_PROPER = re.compile(r"[A-Z][\w.-]{1,48}(?: [A-Z][\w.-]{0,48}){0,4}")
_PRONOUN = re.compile(
    r"(?:it|he|she|they|we|you|their|these|those|this|that|them|some|many|both|all|one|what|who|which)(?: |$)",
    re.I,
)
# Accept direct definitions and closed appositives, never text across a second
# predicate. A passive relative clause still points from the agent to the tool.
_DEFINITION = re.compile(
    r"(?P<name>.{2,96}?)(?:(?: is | was )(?P<definition>.{1,180})|, (?P<apposition>.{1,180}),)",
    re.I,
)
_HEAD_NOUN = re.compile(rf"\b(?:{_ROLE})\b", re.I)
_ELISION = re.compile(
    r"\b(?:and|or|but|by|of|for|on|with|uses?|used|using|targeted|exploited|who|whose|that|which|to|has|is|was)\b",
    re.I,
)
_LOCATIVE = re.compile(
    r"^(?:[\w,-]+ ){0,14}(?:users|targets|individuals|victims|institutions|industries|agencies|"
    r"organi[sz]ations|entities|companies|officials|businesses|people|sectors|networks|devices)"
    r" (?:located |based )?(?:in|across) (.+)$",
    re.I,
)
_LIST = re.compile(r", (?:and )?| and ", re.I)

_DISTINCTIVE = re.compile(r"[a-z][A-Z]|[a-zA-Z][0-9]|[0-9][a-zA-Z]|^[A-Z]{3,}$")
_UNSPECIFIC = re.compile(
    r"\b(?:groups?|actors?|teams?|organisations?|organizations?|users?|people|analysts?|researchers?|attackers?|victims?|operators?|unknown|unnamed|multiple|various|several|other|unidentified|both|plus|and)\b",
    re.I,
)
_EXECUTABLE = re.compile(r"[a-z0-9_-]{2,48}\.(?:exe|dll|bat|ps1|vbs|cmd)", re.I)
_NAMED_ALIAS = re.compile(
    r"^(.{2,80}?) \((?:(?:also )?(?:known as|aka|tracked as) )?([^()]{2,64})\)$", re.I
)

_ORG = re.compile(r" (?:university|bank|agency|corp|inc|ltd|department|ministry|council)$", re.I)
_ASSET = re.compile(r" (?:devices?|systems?|servers?|platforms?|networks?|machines?)$", re.I)
_SECTOR = re.compile(
    r"(?:financial|defen[sc]e|government|banking|energy|healthcare|technology|"
    r"military|telecommunications|education|transportation|manufacturing) "
    r"(?:institutions|organi[sz]ations|agencies|companies|industry|sector|infrastructure)",
    re.I,
)
_SOURCES = {"actor", "intrusion_set", "tool", "campaign", "entity"}
_TARGETS = {
    "USES": {"tool", "attack_pattern"},
    "EXPLOITS": {"cve"},
    "TARGETS": {"location", "organization", "asset", "target"},
    "ATTRIBUTED_TO": {"actor", "intrusion_set"},
}


def _named(value: str) -> bool:
    return bool(
        _PROPER.fullmatch(value) and not _PRONOUN.match(value) and not _UNSPECIFIC.search(value)
    )


def _definition(text: str) -> tuple[str, str] | None:
    """Recognize a named entity followed by its class, e.g. 'RedMist is a backdoor that'."""
    match = _DEFINITION.fullmatch(text)
    if not match:
        return None
    name = re.sub(r"^the ", "", match["name"], flags=re.I)
    description = (match["definition"] or match["apposition"]).rstrip(",")
    description = re.sub(r",? (?:that|which)$", "", description, flags=re.I)
    description = re.sub(
        r"(?:,? developed and|,? (?:compiled|written|developed) with [\w .+#]+)$",
        "",
        description,
        flags=re.I,
    )
    noun = _HEAD_NOUN.search(description)
    bucket = mention_type(name)
    if not noun or _ELISION.search(description) or not (_named(name) or bucket):
        return None
    if not noun.lastgroup or noun.lastgroup == "cve":
        return None
    if bucket and bucket != noun.lastgroup:
        return (
            (bucket, name.lower().replace(" ", "-"))
            if bucket == "intrusion_set" and noun.lastgroup == "actor"
            else None
        )
    return noun.lastgroup, name.lower().replace(" ", "-")


def _classify(value: str, relation: str, *, source: bool) -> tuple[str, str] | None:
    value = re.sub(r"^(?:the|a|an) ", "", value, flags=re.I)
    if not value or len(value) > 128:
        return None
    alias = _NAMED_ALIAS.match(value)
    if alias:
        # Parentheses alone cannot establish alias identity.
        if not any(
            alias_target(family, alias[1])
            and alias_target(family, alias[1]) == alias_target(family, alias[2])
            for family in ("actor", "tool")
        ):
            return None
        value = alias[1]
    bucket = mention_type(value)
    if not bucket and (hint := _PREFIX.search(value) or _SUFFIX.search(value)):
        value = value[: hint.start()] + value[hint.end() :]
        bucket = mention_type(value)
        if bucket:
            # Reject a contradictory label; don't reinterpret e.g. an actor as a tool.
            if bucket != hint.lastgroup and (bucket, hint.lastgroup) != ("intrusion_set", "actor"):
                return None
        elif hint.lastgroup != "cve" and _named(value):
            bucket = hint.lastgroup
        else:
            return None

    if not bucket and source and _named(value) and _DISTINCTIVE.search(value):
        bucket = "entity"
    if not bucket and not source:
        if relation == "USES":
            if is_technique_name(value):
                bucket = "attack_pattern"
            elif _EXECUTABLE.fullmatch(value) or (_named(value) and _DISTINCTIVE.search(value)):
                bucket = "tool"
        elif relation == "TARGETS":
            if _SECTOR.fullmatch(value):
                bucket = "target"
            elif _named(_ASSET.sub("", value)) and _ASSET.search(value):
                bucket = "asset"
            elif _named(value):
                bucket = "organization" if _ORG.search(value) else "target"
    if not bucket:
        return None
    return bucket, value.lower().replace(" ", "-")


def _objects(text: str, relation: str) -> list[tuple[str, str]]:
    """Allow only complete, role-compatible enumerations under a single predicate."""
    where = _LOCATIVE.fullmatch(text) if relation == "TARGETS" else None
    text = _TRAILING.split(where[1] if where else text, 1)[0]
    items = _LIST.split(text)
    if len(items) > 12 or (len(items) > 1 and " and " not in text.lower()):
        return []
    result = []
    for item in items:
        if where:
            place = re.sub(r"^the ", "", item, flags=re.I)
            if not _named(place) or mention_type(place) not in {None, "location"}:
                return []
            result.append(("location", place.lower().replace(" ", "-")))
        else:
            obj = _classify(item, relation, source=False)
            if not obj or obj[0] not in _TARGETS[relation]:
                return []
            result.append(obj)
    return result


def _parse(sentence: str, start: int, end: int) -> list[RelationshipCandidate]:
    text = " ".join(sentence.split())
    verb = _PREDICATE.search(text)
    if not verb or not verb.lastgroup:
        return []
    # Distinguish the month from modal "may" only when tied to a year.
    if _UNCERTAIN.search(re.sub(r"\bMay (?:19|20)\d\d\b", "", text)) or _REJECT.search(text):
        return []

    relation = verb.lastgroup
    left = _LEAD.sub("", text[: verb.start()])
    right = text[verb.end() :]
    auxiliary = (verb["aux"] or "").lower()
    be = auxiliary in {"is", "was", "has been", "had been", "is being", "was being"}
    form = verb[relation].lower()
    description = _definition(left)
    reverse = False
    if relation == "ATTRIBUTED_TO":
        if not be or verb["observed"]:
            return []
    elif form in {"use", "target", "exploit"}:
        if not be or not verb["infinitive"]:
            return []
    elif form.endswith("ing"):
        if verb["observed"]:
            if not be or verb["infinitive"] or verb["observed"].lower() == "known":
                return []
        elif not be and not description:
            if auxiliary or not _OBSERVED.match(left):
                return []
            left = _OBSERVED.sub("", left)
    elif verb["observed"] or (auxiliary and not form.endswith("ed")):
        return []
    elif be or (form.endswith("ed") and right.lower().startswith("by ")):
        if right.lower().startswith("by "):
            reverse = True
        elif relation == "USES" and right.lower().startswith("to target "):
            relation, right = "TARGETS", right[10:]
        else:
            return []

    if reverse:
        agent = _TRAILING.split(right[3:], 1)[0]
        if _LIST.search(agent):
            return []
        src = _classify(agent, relation, source=True)
        if (
            not src
            and description
            and _named(agent)
            and not _PREFIX.search(agent)
            and not _SUFFIX.search(agent)
        ):
            src = "entity", agent.lower().replace(" ", "-")
        obj = description or _classify(left, relation, source=False)
        if not obj or obj[0] not in _TARGETS[relation]:
            return []
        objects = [obj]
    else:
        src = description or _classify(left, relation, source=True)
        objects = _objects(right, relation)
    if not src or src[0] not in _SOURCES:
        return []
    if (
        src[0] == "entity"
        and not reverse
        and not any(mention_type(value.replace("-", " ")) for _, value in objects)
    ):
        return []
    if relation == "ATTRIBUTED_TO" and src[0] not in {"campaign", "tool"}:
        return []
    return [
        RelationshipCandidate(*src, relation, *dst, start, end)
        for dst in objects
        if src[1] != dst[1]
    ]


def extract_relationships(text: str) -> list[RelationshipCandidate]:
    """Return at most 32 distinct candidates with half-open source character offsets.

    Inspect up to 64 Ki characters. Ignore incomplete trailing sentences at the
    scan limit and sentences over 1,024 characters instead of extracting fragments.
    """
    output = []
    seen = set()
    start = 0
    for boundary in _CLAUSE_BREAK.finditer(text, 0, _MAX_SCAN):
        if boundary.lastgroup == "abbreviation":
            continue
        end = boundary.start()
        if boundary.end() == _MAX_SCAN and len(text) > _MAX_SCAN:
            break
        raw = text[start:end]
        start = boundary.end()
        if boundary.group() == "?" or len(raw) > _MAX_SENTENCE:
            continue
        sentence = raw.strip()
        offset = end - len(raw.lstrip())
        for candidate in _parse(sentence, offset, offset + len(sentence)):
            key = (
                candidate.from_type,
                candidate.from_value,
                candidate.relationship,
                candidate.to_type,
                candidate.to_value,
            )
            if key not in seen:
                output.append(candidate)
                seen.add(key)
                if len(output) == _MAX_CANDIDATES:
                    return output
    return output
