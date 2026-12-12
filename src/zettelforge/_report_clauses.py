"""Explicit, same-clause procedures and action lists in CTI reports."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from zettelforge.relationship_extractor import RelationshipCandidate


# Require a concrete action. Terms such as "found", "mentioned", "observed",
# "detected" and "associated with" do not establish use or targeting.
_ACTION = re.compile(
    r" (?:(?:has|had|then|also|first|later|subsequently|regularly|actively|"
    r"automatically|directly|previously|successfully|recently) ){0,3}"
    r"(?:(?P<invoked>invokes|invoked|runs|ran|executes|executed|launches|launched|"
    r"starts|started|installs|installed|loads|loaded|calls)"
    r"|(?P<channel>communicates(?:-| )with|communicated with|contacts|contacted|"
    r"establish(?:es|ed) (?:communications?|a connection|contact) with|"
    r"connects to|connected to|beacons to|beaconed to)"
    r"|(?P<transfer>uploads|uploaded|downloads|downloaded|sends|sent|transmits|"
    r"transmitted|receives|received|exfiltrates|exfiltrated|retrieves|retrieved|"
    r"collects|collected|encrypts|encrypted|decrypts|decrypted|encodes|encoded|"
    r"decodes|decoded|compresses|compressed|stores|stored|accesses|accessed|"
    r"performs|performed|communicates|communicated|persists|persisted)"
    r"|(?P<exploit>exploits|exploited|takes advantage of|took advantage of|"
    r"gained access by exploiting)"
    r"|(?P<target>targets|targeted|attacks|attacked|focuses on targeting|focused on targeting)"
    r"|(?P<use>uses|used|leverages|leveraged|abuses|abused)) ",
    re.I,
)
_TRANSIT = re.compile(
    r"(?:^| )(using|via|over|through|by invoking|by running|by exploiting|to|from) ", re.I
)
_CVE = re.compile(r"(?<![\w-])CVE-[0-9]{4}-[0-9]{4,}(?![\w-])", re.I)
_CVE_NOUN = re.compile(
    r"(?:(?:the|a|an) )?(?:[\w.-]+ ){0,8}(?:vulnerability|issue|bug|flaw|zero-day)"
    r"(?: in (?:[\w.-]+ ){1,5}| )?(?:tracked as |identified as |assigned |known as )?\(?",
    re.I,
)
_PLATFORM = re.compile(
    r"^(?:(?:the |specific )?(?:users|servers|devices|systems|machines|instances|installations)"
    r" (?:of|running|using|based on) )?"
    r"(?P<name>(?:[A-Z][\w.-]{1,48}|[a-z][A-Z][\w.-]{1,48})(?: (?:[A-Z][\w.-]{1,48}|\d{1,4})){0,3})"
    r"(?P<noun> (?:devices|users|servers|systems|machines|networks|platforms|appliances|endpoints))?"
    r"(?=$| (?:to|via|running|connected|across|in|through|by|using|during|with|since|for|on|when) )"
)
_SERVICE = re.compile(
    r"^(?:(?:the|a|an|its|legitimate|public|cloud-based|popular) ){0,3}"
    r"(?P<name>[A-Z][\w.-]{1,47}(?: [A-Z][\w.-]{1,47}){0,3})"
    r" (?:(?:cloud storage|storage|messaging|social media|content distribution|content delivery|chat|"
    r"file sharing|communication|email|hosting|instant messaging) )?"
    r"(?:service|platform|network|database|server|channel|protocol|account|infrastructure|bot)\b"
)
_API = re.compile(
    r"^(?:the )?(?:API call|function|command|binary|utility|executable|library) ", re.I
)
_TAIL = re.compile(
    r" (?:to|for|in|on|as|via|within|instead of|against|using|over|after|through|before|"
    r"at|which|that|with|where|while|when|during|via|since|from|by) |, (?:which|allowing|using) ",
    re.I,
)
_BLOCK = re.compile(
    r"\b(?:never|unable|prevent\w*|recommend\w*|denies|refuses?|deny|stop\w*|"
    r"mitigat\w*|impossible|theoretical|conditional|simply|unsuccessful\w*|"
    r"reportedly|associated with|rules? out|ruled out|hypothetical|unknown|"
    r"unrelated|if|unconfirmed|rather than|avoid\w*|detect\w*)\b",
    re.I,
)
_GENERIC_CHANNEL = re.compile(
    r"\b(?:C2|CNC|C&C|HTTP|HTTPS|SMTP|VPN|FTP|RDP|TLS|IRC|DNS|TCP|UDP|SMS|SSH|SSL|Proxy)\b", re.I
)
_HEADING = re.compile(r"^(?:#{1,4} )?(.{2,86}):$")
_BULLET = re.compile(r"^(?:[-*•]|[1-9][.)]) (.{4,300})$")


def _role(action: str, verb: str, right: str) -> tuple[str, str, str] | None:
    """Return a predicate and typed object for the immediate procedure argument."""
    from zettelforge.relationship_extractor import (
        _DISTINCTIVE,
        _GENERIC_NAME,
        _LIST,
        _classify,
        _named,
        mention_type,
    )

    if action == "transfer":
        via = _TRANSIT.search(right)
        if (
            not via
            or via.start() > 140
            or re.search(r"[,;]|\b(?:and|which|who|that|while|when)\b", right[: via.start()], re.I)
        ):
            return None
        right = right[via.end() :]
        marker = via[1].lower()
        if marker == "by exploiting":
            action = "exploit"
        elif marker in {"to", "from"}:
            action = "channel"
    if action == "exploit":
        found = list(_CVE.finditer(right))
        if len(found) != 1:
            return None
        prefix = right[: found[0].start()]
        if prefix and (_LIST.search(prefix) or not _CVE_NOUN.fullmatch(prefix)):
            return None
        return "EXPLOITS", "cve", found[0].group().lower()
    if action == "target":
        platform = _PLATFORM.match(right)
        if not platform or not (platform["noun"] or platform.start("name") > 0):
            return None
        name = platform["name"]
        if _GENERIC_NAME.search(name) or mention_type(name) in {"actor", "intrusion_set", "cve"}:
            return None
        return "TARGETS", "asset", name.lower().replace(" ", "-")
    if action in {"use", "channel", "transfer"}:
        service = _SERVICE.match(right)
        if service and _named(service["name"]) and not _GENERIC_NAME.search(service["name"]):
            name = service["name"]
            if not _GENERIC_CHANNEL.search(name) and mention_type(name) not in {
                "actor",
                "intrusion_set",
                "cve",
            }:
                return "USES", "mechanism", name.lower().replace(" ", "-")
        if action == "use" and not _API.match(right):
            return None
    name = _API.sub("", _TAIL.split(right, 1)[0])
    if _LIST.search(name) or _GENERIC_NAME.search(name) or _GENERIC_CHANNEL.search(name):
        return None
    if name.upper() in {"DLL", "EXE", "API", "IP"}:
        return None
    obj = _classify(name, "USES", source=False)
    if obj and obj[0] == "tool" and re.match("encod|decod|encrypt|decrypt|compress", verb, re.I):
        return "USES", "mechanism", obj[1]
    if obj and obj[0] in {"tool", "attack_pattern"}:
        return "USES", *obj
    if (
        not obj
        and action in {"channel", "transfer"}
        and _named(name)
        and (
            _DISTINCTIVE.search(name)
            or name.endswith((" Database", " Drive", " Cloud", " Storage", " Messenger", " Chat"))
        )
    ):
        return "USES", "mechanism", name.lower().replace(" ", "-")
    return None


def procedure(sentence: str, start: int, end: int) -> RelationshipCandidate | None:
    from zettelforge.relationship_extractor import (
        _GENERIC_NAME,
        _INTRO,
        _LEAD,
        _LIST,
        _REJECT,
        _SOURCES,
        _UNCERTAIN,
        RelationshipCandidate,
        _classify,
        plain_clause,
    )

    text = " ".join(plain_clause(sentence).split())
    body = _LEAD.sub("", _INTRO.sub("", text))
    action = _ACTION.search(body)
    if not action or not action.lastgroup:
        return None
    if _UNCERTAIN.search(text) or _REJECT.search(text) or _BLOCK.search(text):
        return None
    left, right = body[: action.start()], body[action.end() :]
    if _LIST.search(left) or re.search(
        r"\b(?:and|alongside|also known as|plus|together with)\b", right, re.I
    ):
        return None
    source = _classify(left, "USES", source=True)
    if (
        not source
        or source[0] not in _SOURCES
        or (source[0] == "entity" and _GENERIC_NAME.search(left))
    ):
        return None
    target = _role(action.lastgroup, action[action.lastgroup], right)
    if not target or target[2] == source[1]:
        return None
    return RelationshipCandidate(*source, *target, start, end)


def action_lists(text: str) -> Iterator[RelationshipCandidate]:
    """Carry only an explicit heading through consecutive unambiguous actions."""
    from zettelforge.relationship_extractor import _MAX_SCAN, _MAX_SENTENCE

    # Headings are a syntactic subject only for their contiguous action list.
    # Stop at any unsupported row. Keep the entire heading-to-action span.
    heading = ""
    start = 0
    offset = 0
    for line in text[:_MAX_SCAN].splitlines(keepends=True):
        row = line.strip()
        offset += len(line)
        if offset == _MAX_SCAN and offset < len(text):
            break
        title = _HEADING.fullmatch(row)
        if title:
            heading = title[1]
            start = offset - len(line.lstrip())
            continue
        bullet = _BULLET.fullmatch(row) if heading else None
        end = offset - len(line) + len(line.rstrip())
        if bullet and end - start <= _MAX_SENTENCE and not re.search(r"[.!?] ", bullet[1]):
            item = procedure(heading + " " + bullet[1].rstrip("."), start, end)
            if item:
                yield item
                continue
        heading = ""
