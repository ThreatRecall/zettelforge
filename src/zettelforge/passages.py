"""Select a bounded verbatim passage. Offsets are Python string indices."""

import re
from collections import Counter, deque

_TERM = re.compile(r"\w+(?:[.-]\w+)*")
_COMMON = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "did",
        "do",
        "for",
        "from",
        "how",
        "in",
        "is",
        "of",
        "on",
        "or",
        "the",
        "to",
        "was",
        "what",
        "when",
        "which",
        "who",
        "with",
    ]
)


def excerpt(text: str, query: str, limit: int) -> tuple[str, int, int]:
    """Prefer a complete phrase, then the most distinct query terms within the budget.

    Return the original substring and its half-open character interval. Search
    the original text so that Unicode case folding cannot shift the offsets.
    """
    if limit <= 0:
        return "", 0, 0
    if len(text) <= limit:
        return text, 0, len(text)

    def centered(left: int, right: int) -> tuple[str, int, int]:
        start = min(len(text) - limit, max(0, (left + right - limit) // 2))
        return text[start : start + limit], start, start + limit

    query = query.strip()
    if query and len(query) <= limit:
        phrase = re.search(r"(?<!\w)" + re.escape(query) + r"(?!\w)", text, flags=re.IGNORECASE)
        if phrase:
            return centered(*phrase.span())

    terms = {m[0].casefold() for m in _TERM.finditer(query)} - _COMMON
    if not terms:
        return text[:limit], 0, limit
    window: deque[tuple[int, str]] = deque()
    counts: Counter[str] = Counter()
    best = (0, 0)
    left = right = 0
    for match in _TERM.finditer(text):
        term = match[0].casefold()
        if term not in terms or len(match[0]) > limit:
            continue
        window.append((match.start(), term))
        counts[term] += 1
        while match.end() - window[0][0] > limit or counts[window[0][1]] > 1:
            _, old = window.popleft()
            counts[old] -= 1
            if not counts[old]:
                del counts[old]
        # Break coverage ties by proximity, then by earliest occurrence.
        score = len(counts), window[0][0] - match.end()
        if score > best:
            best = score
            left, right = window[0][0], match.end()
    return centered(left, right)
