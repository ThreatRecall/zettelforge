"""Read visible report prose without changing the quoted source or following links."""

import re

# Each pattern applies to one already bounded sentence. Keep every label,
# including words like "not". Do not flatten tables, strikeouts or code blocks.
_LINK = re.compile(r"(?<!!)\[([^\[\]\n]{1,160})\]\(https?://[^\s()]{1,512}\)")
_MARKUP = re.compile(r"(?<!\w)(?P<mark>\*\*|__|\*|_)(?P<label>[\w .,-]{1,128})(?P=mark)(?!\w)")
_INLINE_CODE = re.compile(r"(?<![\w\x60])\x60([\w.+-]{1,96})\x60(?![\w\x60])")
_TAG = re.compile(r"</?(?:strong|em|b|i|code)>", re.IGNORECASE)
_CITATION = re.compile(r"(?<=\w)\s*\[[0-9]{1,3}\](?=\s|[,.]|$)")
_LEADING = re.compile(r"^(?:[-*•] |[0-9]{1,2}\) )")
_FENCE = re.compile(r"^[ \t]*(?P<mark>\x60{3,}|~{3,})(?P<tail>.*)$")


def mask_fences(text: str) -> str:
    """Remove fenced examples before splitting. Keep every character offset."""
    if "\x60\x60\x60" not in text and "~~~" not in text:
        return text
    result = []
    delimiter = ""
    for line in text.splitlines(keepends=True):
        fence = _FENCE.match(line)
        if not delimiter and not fence:
            result.append(line)
            continue
        # Blank lines prevent clauses and action lists from crossing a block.
        result.append("\n" * len(line))
        if fence:
            if not delimiter:
                delimiter = fence["mark"]
            elif fence["mark"].startswith(delimiter) and not fence["tail"].strip():
                delimiter = ""
    return "".join(result)


def plain_clause(sentence: str) -> str:
    """Return visible prose for parsing. Retain the entire raw span as evidence."""
    if not sentence or "~~" in sentence or "\x60\x60\x60" in sentence:
        return ""
    if any(mark in sentence for mark in ("[", "*", "_", "\x60", "<", "•", "- ", ") ")):
        sentence = _LEADING.sub("", sentence)
        sentence = _LINK.sub(r"\1", sentence)
        sentence = _TAG.sub(" ", sentence)
        sentence = _MARKUP.sub(r"\g<label>", sentence)
        sentence = _INLINE_CODE.sub(r"\1", sentence)
        sentence = _CITATION.sub("", sentence)
    return sentence


# Preserve the subject of the quoted clause. A name that merely occurs
# somewhere before a verb (e.g. "our comparison of X") is insufficient.
_POSSESSIVE = re.compile(
    r"['\u2019]s (?:continued |extensive |frequent |documented |previous |first )?"
    r"(?P<action>use|deployment|exploitation|targeting) of ",
    re.IGNORECASE,
)
_NOMINAL = {
    "use": "used",
    "deployment": "deployed",
    "exploitation": "exploited",
    "targeting": "targeted",
}
_ADJECTIVE = re.compile(
    r"^(?:the |a |an )?(?:(?:state-sponsored|financially motivated|advanced|"
    r"cyberespionage|cyber espionage|espionage|nation-state|sophisticated) )?"
    r"(?:threat (?:actor|group)|hacking group|group|actor|cluster|campaign|malware|backdoor) "
    r"(?:known as|called|named|tracked as|dubbed|identified as) ",
    re.I,
)
_SUBJECT = re.compile(
    r"(?:\bof |\babout |\binto |\bby |\bobserved |\bidentified |\bdocumented |\brevealed )"
    r"(?P<subject>[\w.-]+(?: [\w.-]+){0,4})$",
    re.I,
)
_COMPOUND = re.compile(r"\b(?:and|alongside|together with|including|such as|with)\b", re.I)
_COMPLEMENT = re.compile(
    r"^(?:(?:the |a )?(?:report|vendor|analysis|study|authors|researchers|analysts|team)|we) "
    r"(?:(?:has|have) )?(?:explain(?:s|ed)?|show(?:s|ed)?|document(?:s|ed)?|"
    r"confirm(?:s|ed)?|describ(?:e|es|ed)|reveal(?:s|ed)?|observ(?:e|es|ed)) "
    r"(?:that|how|when|where) (?P<subject>[^,]+)$",
    re.I,
)


def nested_clause(text: str, verb: re.Match[str] | None) -> str | None:
    """Recognize reporting complements and explicit possessive constructions.

    Only remove a syntactic frame. The caller checks uncertainty on the
    complete sentence first and validates both endpoint roles afterwards.
    """
    if verb is None or verb.group().lower() == " use ":
        possessive = _POSSESSIVE.search(text)
        if not possessive:
            return None
        left = text[: possessive.start()]
        if _COMPOUND.search(left):
            return None
        if subject := _SUBJECT.search(left):
            left = subject["subject"]
        right = text[possessive.end() :]
        return left + " " + _NOMINAL[possessive["action"].lower()] + " " + right

    left = text[: verb.start()]
    if _COMPOUND.search(left):
        return None
    # Only a positive reporting frame may be discarded. Arbitrary prefixes
    # can contain a rejection, a question or a condition.
    frame = _COMPLEMENT.fullmatch(left)
    subject = frame["subject"] if frame else left
    subject = _ADJECTIVE.sub("", subject)
    if subject == left or not 1 <= len(subject) <= 100:
        return None
    return subject + text[verb.start() :]
