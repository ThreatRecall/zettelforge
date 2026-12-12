"""Local, unreviewed directed relationship candidates from affirmative CTI prose.

Only match a whole clause with one typed subject and explicit objects. A candidate
is a reading of the source text, never a verified fact. No corpus labels, model
calls, cross-sentence joins, validity intervals or pronoun resolution.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from ._relation_context import mask_fences, nested_clause, plain_clause
from ._report_clauses import action_lists
from ._report_clauses import procedure as parse_procedure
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
    method: str = "directed_text"


# Reject uncertainty anywhere, including the text following the second mention.
# Retaining the full sentence avoids turning a qualified quote into a shorter claim.
_REJECT = re.compile(
    r"\b(?:or|nor|either|neither|except|but|however|instead|rather than|"
    r"along with|as well as|whether|can|cannot|will|unlikely|suspect\w*|"
    r"alleg\w*|rumou?red|potential|possible|perhaps|uncertain|unverified|"
    r"disprov\w*|den(?:y|ies|ial)|rul(?:e|es|ed|ing) out|insufficient|unsubstantiated|"
    r"lack(?:s|ed|ing)? (?:of )?evidence|false|example\w*|hypothes\w*|simulat\w*|"
    r"test(?:ed|ing)?|claim\w*|doubt\w*|appear\w*|seem\w*|plan(?:s|ned)?|"
    r"attempt(?:s|ed)?|fail(?:s|ed)?|mistakenly|incorrectly|hypothetically|"
    r"dismiss\w*|contradict\w*|reject\w*|incorrect|wrongly|untrue|refut\w*|retract\w*|debunk\w*|supposed\w*|believ\w*)\b|[?;|&/]",
    re.I,
)
# Keep auxiliaries adjacent to their verb. In particular, "X was used ..."
# must never fall through to the active rule if 'by Y' is absent.
_PREDICATE = re.compile(
    r" (?:(?:then|also|further|subsequently|later|still) )?(?:(?P<aux>is|was|has been|had been|has|had|is being|was being) )?"
    r"(?:(?:also|recently|previously) )?(?:(?P<observed>observed|seen|found|known)(?P<infinitive> to)? )?"
    r"(?:(?:actively|also|currently|previously|recently|frequently|widely|primarily|first|initially|specifically|consistently|regularly|successfully|extensively|often|commonly|mainly|repeatedly|notably) )?"
    r"(?:(?P<USES>use|uses|used|using|deploys|deployed|deploying|"
    r"utilizes|utilized|utilizing|employs|employed|employing|leverages|leveraged|leveraging)"
    r"|(?P<TARGETS>target|targets|targeted|targeting)"
    r"|(?P<EXPLOITS>exploit|exploits|exploited|exploiting)"
    r"|(?P<ATTRIBUTED_TO>attributed to)) ",
    re.I,
)
_LEAD = re.compile(
    r"^(?:(?:in|during|since) (?:[a-z]+ )?(?:19|20)[0-9]{2},? |"
    r"(?:recently|previously|meanwhile|additionally|more recently|most recently|later|next|finally|furthermore|subsequently),? |"
    r"(?:we|researchers|analysts) (?:have )?(?:found|observed|confirmed|discovered) that )",
    re.I,
)
_OBSERVED = re.compile(r"^(?:we|researchers|analysts) (?:have )?(?:observed|saw|detected) ", re.I)
_TRAILING = re.compile(
    r" (?:last|this|earlier this|late last|early last) (?:year|month|week)$|"
    r" (?:to|for|during|against|since|(?<!known )as|in|on|via|through|with|from|at|which|that|by|across|within|using|while|before|after|including|when|among|throughout|alongside|over|during) "
    r"|, (?:a|an|which|where|according to|including|specifically|primarily|similar|often|resulting|allowing|enabling|using|targeting|providing|making|giving) ",
    re.I,
)
# A type noun next to a name supplies evidence of its role without relying on
# a static dictionary of groups, software or victims.
_ROLES = {
    "actor": "actor|group|gang|apt group|threat actor|threat group|attacker group|hacking group|ransomware gang|ransomware group|cybercrime group|hacker group|ransomware operator",
    "tool": "malware|tool|backdoor|trojan|rat|ransomware|botnet|loader|implant|framework|utility|spyware|adware|downloader|surveillanceware|web shell|payload|dropper|rootkit|stealer|infostealer|wiper|worm|virus|uploader|dll|app|application|tunneler|tunneller|exploit kit|executable|software|malware family|red team tool|administration tool|remote access tool|script|program|client|module|plugin|bot",
    "campaign": "campaign|operation",
    "cve": "vulnerability|flaw",
}
_ROLE = "|".join(f"(?P<{kind}>{pattern})" for kind, pattern in _ROLES.items())
_PREFIX = re.compile(
    rf"^(?:{_ROLE}) (?:(?:dubbed|named|called|known as|tracked as|referred to as|identified as) )?",
    re.I,
)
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
_ASSET = re.compile(
    r" (?:devices?|systems?|servers?|platforms?|networks?|machines?|appliances?|computers?|endpoints?|users?)$",
    re.I,
)
_SECTOR = re.compile(
    r"(?:financial|defen[sc]e|government|banking|energy|healthcare|technology|"
    r"military|telecommunications|education|transportation|manufacturing) "
    r"(?:institutions|organi[sz]ations|agencies|companies|industry|sector|infrastructure)",
    re.I,
)
_SOURCES = {"actor", "intrusion_set", "tool", "campaign", "entity"}
_TARGETS = {
    "USES": {"tool", "attack_pattern", "mechanism"},
    "EXPLOITS": {"cve"},
    "TARGETS": {"location", "organization", "asset", "target"},
    "ATTRIBUTED_TO": {"actor", "intrusion_set"},
}


# Closed reporting frames and introductory phrases. Do not scan backwards
# for the nearest name, which would attach a list or an unrelated subject.
_INTRO = re.compile(
    r"^(?:(?:in|during|after|as of|according to|following|throughout|since|"
    r"earlier in|later in|on|to|over|as part of|based on) [^,:;]{1,150}, "
    r"|(?:[\w -]{1,55}): )",
    re.I,
)
_REPORTED = re.compile(
    r"^(?:[\w.-]+ ){1,9}(?:says?|said|(?<!^the )(?<!^a )reports?|reported|shows?|showed|reveals?|"
    r"revealed|confirms?|confirmed|found|discovered|noted|documented|indicates?|"
    r"observed|identified|detected|spotted|saw|determined|demonstrated)"
    r" (?P<that>that )?(?P<subject>.+)$",
    re.I,
)
_ASIDE = re.compile(
    r"^([^,()]{2,86}?)(?:, (?:an? |the |based in |active since |first seen )[^,]{1,118},"
    r"| \((?:an? |the |based in |active since |first seen )[^()]{1,118}\))$",
    re.I,
)
_MODIFIERS = re.compile(
    r"^(?:(?:(?-i:new)|known|custom(?:-built)?|malicious|legitimate|popular|"
    r"open-source|publicly available|commercial|sophisticated|previously unseen|"
    r"modified|newly discovered|widely used|advanced persistent threat \(APT\)) ){1,3}",
    re.I,
)
_CVE_DESCRIPTION = re.compile(
    r"^(?:an? |the )?(?:[\w-]+ ){0,9}(?:vulnerability|bug|flaw|issue) "
    r"(?:(?:tracked as|identified as|known as|assigned|in [\w. -]{1,54}) )?"
    r"(?:\((CVE-\d{4}-\d{4,})\)|(CVE-\d{4}-\d{4,}))(?=[ ,.\)]|$)",
    re.I,
)
_ACTION = re.compile(
    r",? and (?:then )?(?=(?:also )?(?:uses|used|deploys|deployed|leveraged|leverages|targets|targeted|exploits|exploited) )",
    re.I,
)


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
    # Some scraped reports repeat a section title immediately before the subject.
    halves = name.split()
    mid = len(halves) // 2
    if mid and halves[:mid] == halves[mid:]:
        name = " ".join(halves[:mid])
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
    value = _MODIFIERS.sub("", value)
    if value and value[0] in "'\"\u2018\u201c" and value[-1] in "'\"\u2019\u201d":
        value = value[1:-1].strip()
    if not value or len(value) > 128:
        return None
    if source:
        aside = _ASIDE.fullmatch(value)
        if (
            aside
            and mention_type(_PREFIX.sub("", aside[1]))
            and not _LIST.search(value[value.index(aside[1]) + len(aside[1]) + 2 :])
        ):
            value = aside[1]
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

    if not bucket and source and _EXECUTABLE.fullmatch(value):
        bucket = "tool"
    if not bucket and source and _named(value) and _DISTINCTIVE.search(value):
        bucket = "entity"
    if not bucket and not source:
        if relation == "USES":
            if is_technique_name(value):
                bucket = "attack_pattern"
            elif _EXECUTABLE.fullmatch(value) or (
                _named(value)
                and (_DISTINCTIVE.search(value) or value.endswith((" API", " SDK", " CLI", " IDE")))
            ):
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
    if relation == "EXPLOITS":
        described = _CVE_DESCRIPTION.match(text)
        if described and not _LIST.search(
            text[: described.start(1) if described[1] else described.start(2)]
        ):
            text = (described[1] or described[2]) + text[described.end() :]
    if relation == "USES":
        if described_object := _described_object(text):
            return [described_object]
        text = re.sub(
            r"^(?:a |the )?(?:range of |multiple |several )?(?:custom |legitimate |popular |open-source )?(?:tools?|malware families|utilities|backdoors|payloads|tools and techniques),? (?:including|such as|namely) ",
            "",
            text,
            flags=re.I,
        )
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


def _clause(text: str, start: int, end: int) -> list[RelationshipCandidate]:
    verb = _PREDICATE.search(text)
    if not verb or not verb.lastgroup:
        return []
    relation = verb.lastgroup
    left = _LEAD.sub("", text[: verb.start()])
    right = text[verb.end() :]
    auxiliary = (verb["aux"] or "").lower()
    be = auxiliary in {"is", "was", "has been", "had been", "is being", "was being"}
    form = verb[relation].lower()
    variants = _VARIANTS.fullmatch(left)
    if variants and form in {"use", "target", "exploit"} and not auxiliary and not verb["observed"]:
        left = variants[1]
        form += "s"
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
    if relation == "ATTRIBUTED_TO" and src[0] not in {"campaign", "tool"}:
        return []
    return [
        RelationshipCandidate(*src, relation, *dst, start, end)
        for dst in objects
        if src[1] != dst[1]
    ]


# Distinct names immediately adjacent to a finite verb can be recoverable
# even when an introductory phrase or a descriptive tail is unfamiliar.
# Never choose between multiple subjects or strip an unknown suffix from
# a name. A generic entity is deliberately not promoted to an actor.
_NAME = r"[A-Z][\w.-]{1,47}(?: [A-Z][\w.-]{0,47}){0,3}"
_LEFT_NAME = re.compile(rf"^(?:[Tt]he )?({_NAME})$")
_RIGHT_NAME = re.compile(
    rf"^(?:the |a |an )?({_NAME})(?=$|, | \(| (?:to|for|in|on|with|as|from|via|through|during|at|by|against|using|before|which|since|after|while|malware|ransomware|backdoor|utility|tool|trojan|campaign|vulnerability|exploit|servers?|devices?|users?|systems?|files?|scripts?)\b)"
)
_GENERIC_NAME = re.compile(
    r"\b(?:administrators?|attack|security|software|systems?|threat|malware|campaign|data|file|"
    r"shell|trojan|backdoor|server|ransomware|payloads?|commands?|script|application|methods?|"
    r"exploit|vulnerability|hackers?|criminals?|tools?|techniques?|january|february|march|april|"
    r"june|july|august|september|october|november|december|figure|table|section|analysis|"
    r"our|for|the|new|how|why|where|when|then|according|also|more|other|unknown|first)\b",
    re.I,
)


_VARIANTS = re.compile(
    r"^(?:(?:the|both|all) )?(?:(?:known|recent|latest|newer|older|earlier|new|observed|"
    r"analyzed|analysed|two|three|four|different|multiple|several) ){0,3}"
    r"(?:variants|versions|samples|builds|iterations) of (.+)$",
    re.I,
)
_MECHANISM = re.compile(
    rf"^(?:the |an? )?(?P<name>{_NAME}) "
    r"(?:(?:hashing|encryption|compression|encoding|authentication|network|communication) )?"
    r"(?:algorithms?|ciphers?|protocols?|functions?|APIs?|libraries|library|classes|class|"
    r"interfaces?|methods?|routines?|formats?|mechanisms?|encoding|encryption|hashing)\b"
)
_SOFTWARE_DESCRIPTION = re.compile(
    rf"^(?:the |an? )?({_NAME}), (?:an?|the) (?:[\w-]+ ){{0,5}}"
    r"(?:utility|tool|program|implant|backdoor|ransomware|malware|trojan|loader|framework)\b"
)


def _described_object(text: str) -> tuple[str, str] | None:
    """A typed noun following the name disambiguates an otherwise unknown object."""
    for pattern, role in ((_MECHANISM, "mechanism"), (_SOFTWARE_DESCRIPTION, "tool")):
        match = pattern.match(text)
        if match and _named(match[1]) and not _GENERIC_NAME.search(match[1]):
            value = match[1]
            if mention_type(value) in {None, "tool", "attack_pattern"}:
                return role, value.lower().replace(" ", "-")
    return None


def _named_pair(text: str, start: int, end: int) -> list[RelationshipCandidate]:
    """Require a single explicit action and directly adjacent named participants."""
    verb = _PREDICATE.search(text)
    if (
        not verb
        or not verb.lastgroup
        or verb["observed"]
        or _PREDICATE.search(text, verb.end() - 1)
    ):
        return []
    relation = verb.lastgroup
    form = verb[relation].lower()
    if not (form.endswith("ed") or form.endswith("s")) or relation == "ATTRIBUTED_TO":
        return []
    left, right = text[: verb.start()], text[verb.end() :]
    passive = (verb["aux"] or "").lower() in {
        "is",
        "was",
        "has been",
        "had been",
        "is being",
        "was being",
    }
    if passive:
        if not form.endswith("ed") or not right.lower().startswith("by "):
            return []
        right = right[3:]
    if re.search(
        r"\b(?:and|with|including|both|alongside|another|other|all|multiple)\b", left, re.I
    ):
        return []
    first = _LEFT_NAME.fullmatch(left)
    second = _RIGHT_NAME.match(right)
    if not first or not second:
        return []
    if _LIST.match(right[second.end() :]) or (passive and _LIST.search(right)):
        return []
    a, b = (second[1], first[1]) if passive else (first[1], second[1])
    if a.casefold() == b.casefold() or not _named(a) or not _named(b):
        return []
    src = _classify(a, relation, source=True)
    dst = _classify(b, relation, source=False)
    if not src and not _GENERIC_NAME.search(a) and len(a) > 3:
        src = "entity", a.lower().replace(" ", "-")
    if not dst and relation == "USES" and not _GENERIC_NAME.search(b) and len(b) > 3:
        dst = "tool", b.lower().replace(" ", "-")
    if not src or not dst or src[0] not in _SOURCES or dst[0] not in _TARGETS[relation]:
        return []
    if src[0] == "entity" and not (
        _DISTINCTIVE.search(a) or _DISTINCTIVE.search(b) or mention_type(b)
    ):
        return []
    return [RelationshipCandidate(*src, relation, *dst, start, end)]


def _parse(sentence: str, start: int, end: int) -> list[RelationshipCandidate]:
    """Keep qualifiers and evidence at sentence scope even when parsing a subclause."""
    text = " ".join(sentence.split())
    if not _PREDICATE.search(text) and not ("'s " in text or "\u2019s " in text):
        return []
    # Distinguish the month from modal "may" only when tied to a year.
    if _UNCERTAIN.search(re.sub(r"\bMay (?:19|20)\d\d\b", "", text)) or _REJECT.search(text):
        return []
    # Remove a Markdown heading only after checking the full evidence for qualifiers.
    body = re.sub(r"^#{1,6} [^\n]{1,120}\r?\n", "", sentence)
    text = _LEAD.sub("", _INTRO.sub("", " ".join(body.split())))
    report = _REPORTED.match(text)
    # A passive observation spans the proposed frame boundary. Keep its
    # original subject and auxiliary together for the ordinary clause parser.
    predicate = _PREDICATE.search(text)
    if report and (not predicate or predicate.start() >= report.start("subject")):
        subject = report["subject"]
        action = _PREDICATE.search(subject)
        if action and action.lastgroup:
            form = action[action.lastgroup].lower()
            if form.endswith("ing") and not action["aux"]:
                subject = "We observed " + subject
            elif form in {"use", "exploit", "target"} and not action["aux"]:
                subject = (
                    subject[: action.start()]
                    + " was observed to "
                    + subject[action.end() - len(form) - 1 :]
                )
            text = subject
    actions = _ACTION.split(text, maxsplit=1)
    first = _clause(actions[0], start, end)
    if not first and len(actions) == 1:
        complement = nested_clause(text, _PREDICATE.search(text))
        if complement and (result := _clause(complement, start, end)):
            return result
        return _named_pair(text, start, end)
    if not first or len(actions) == 1:
        return first
    # Share only a direct active subject, never a passive object or a relative
    # clause. If the second action has no complete object, keep the first claim.
    verb = _PREDICATE.search(actions[0])
    if (
        verb
        and verb["aux"] in (None, "has", "had")
        and not verb["observed"]
        and " by " not in actions[0].lower()
    ):
        second = _clause(actions[0][: verb.start()] + " " + actions[1], start, end)
        first.extend(second)
    return first


_TECHNIQUE = re.compile(r"T[0-9]{4}(?:\.[0-9]{3})?", re.I)
_COLUMNS = re.compile(r"\s*\|\s*|\t+| {2,}")
_PROCEDURE = re.compile(
    rf"^(?P<name>{_NAME}) (?P<aux>can |has |had )?"
    r"(?P<action>access|add|collect|communicate|compress|connect|copy|create|decode|delete|"
    r"deliver|deploy|detect|disable|download|drop|encode|encrypt|enumerate|establish|execute|"
    r"exfiltrate|exploit|extract|get|hide|identify|inject|install|intercept|invoke|launch|"
    r"leverage|list|load|log|modify|monitor|obtain|open|perform|persist|query|read|receive|"
    r"record|remove|retrieve|run|save|scan|search|send|set|start|steal|store|use|write)"
    r"(?:s|es|d|ed)?\b"
)


def _table_rows(text: str) -> Iterator[RelationshipCandidate]:
    """A technique mapping requires an ID column, a title and an active procedure.

    The table supplies the mapping. Preserve whether the description states
    capability ("can") rather than reporting execution. Never borrow a subject
    from a previous row, or interpret a mitigation, reference or tactic as one.
    """
    if not _TECHNIQUE.search(text, 0, _MAX_SCAN):
        return
    offset = 0
    for raw in text[:_MAX_SCAN].splitlines(keepends=True):
        start = offset + len(raw) - len(raw.lstrip())
        offset += len(raw)
        if offset == _MAX_SCAN and offset < len(text):
            return
        line = raw.strip()
        if len(line) > _MAX_SENTENCE or not _TECHNIQUE.search(line):
            continue
        visible = plain_clause(line)
        cols = _COLUMNS.split(visible.strip("| "))
        if len(cols) not in (3, 4):
            continue
        technique, title, procedure = cols[-3:]
        if (
            not _TECHNIQUE.fullmatch(technique)
            or len(_TECHNIQUE.findall(visible)) != 1
            or not 2 <= len(title) <= 180
            or not any(c.isalpha() for c in title)
        ):
            continue
        match = _PROCEDURE.match(procedure)
        if not match or not procedure[match.end() :].strip(" ."):
            continue
        name = match["name"]
        if not _named(name) or _GENERIC_NAME.search(name):
            continue
        capability = match["aux"] == "can "
        qualifiers = procedure[match.end("aux") :] if capability else procedure
        if (
            _UNCERTAIN.search(visible)
            or _REJECT.search(qualifiers)
            or re.search(
                r"\b(?:mitigation|prevention|recommendations?|hypothetical|disputed|unverified|negated|examples? only)\b",
                visible,
                re.I,
            )
        ):
            continue
        subject = _classify(name, "USES", source=True)
        if not subject or subject[0] not in _SOURCES:
            continue
        yield RelationshipCandidate(
            *subject,
            "USES",
            "attack_pattern",
            technique.lower(),
            start,
            start + len(line),
            "technique_capability" if capability else "technique_procedure",
        )
        # A procedure may separately name an object. Require an affirmative,
        # self-contained statement by the same subject. Quote the entire row.
        if not capability and not re.search(r"[.!?]\s", procedure):
            for item in _statements(procedure.rstrip("."), start, start + len(line)):
                if (item.from_type, item.from_value) == subject:
                    yield item


def _statements(sentence: str, start: int, end: int) -> Iterator[RelationshipCandidate]:
    direct = _parse(sentence, start, end)
    if direct:
        yield from direct
    elif item := parse_procedure(sentence, start, end):
        yield item


def _prose(text: str) -> Iterator[RelationshipCandidate]:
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
        yield from _statements(plain_clause(sentence), offset, offset + len(sentence))


def extract_relationships(text: str) -> list[RelationshipCandidate]:
    """Return at most 32 distinct candidates with half-open source character offsets.

    Inspect up to 65,536 characters. Ignore incomplete trailing sentences at the
    scan limit and sentences or rows over 1,024 characters. Prefer explicit
    table mappings for repeated triples.
    """
    output = []
    seen = set()
    # Retain one extra character to detect an incomplete final statement.
    text = mask_fences(text[: _MAX_SCAN + 1])
    for stream in (_table_rows(text), _prose(text), action_lists(text)):
        for candidate in stream:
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
