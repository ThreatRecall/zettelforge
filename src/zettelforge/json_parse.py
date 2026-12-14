"""
Shared JSON extraction from LLM output.

Handles markdown code fences, surrounding prose, and malformed responses.
All structured-output call sites delegate here instead of inline regex+json.loads.
"""

import json
import re
from typing import Literal, overload

_parse_stats = {"success": 0, "failure": 0}
_THINKING_TAG_RE = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.DOTALL | re.IGNORECASE)


def strip_thinking_tags(raw: str) -> str:
    """Remove reasoning-model thinking blocks before JSON extraction."""
    return _THINKING_TAG_RE.sub("", raw)


@overload
def extract_json(raw: str | None, expect: Literal["object"] = "object") -> dict | None:
    """Extract a JSON object."""


@overload
def extract_json(raw: str | None, expect: Literal["array"]) -> list | None:
    """Extract a JSON array."""


@overload
def extract_json(raw: str | None, expect: str) -> dict | list | None:
    """Select the expected shape at runtime."""


def extract_json(raw: str | None, expect: str = "object") -> dict | list | None:
    """Extract JSON from LLM output, handling code fences and surrounding text.

    Args:
        raw: Raw LLM output string (may contain code fences, prose, etc). None is safe.
        expect: "object" to find {...}, "array" to find [...].

    Returns:
        Parsed dict/list, or None if extraction failed.
    """
    if not raw or not isinstance(raw, str) or not raw.strip():
        _parse_stats["failure"] += 1
        return None

    text = _strip_code_fences(strip_thinking_tags(raw))

    # Try to find JSON in the text
    if expect == "array":
        match = re.search(r"\[.*\]", text, re.DOTALL)
    else:
        # Greedy match first to capture nested objects; fallback to non-greedy
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match is None:
            match = re.search(r"\{.*?\}", text, re.DOTALL)

    if match is None:
        _parse_stats["failure"] += 1
        return None

    try:
        result = json.loads(match.group(0))
        expected_type = list if expect == "array" else dict
        if not isinstance(result, expected_type):
            _parse_stats["failure"] += 1
            return None
        _parse_stats["success"] += 1
        return result
    except (json.JSONDecodeError, ValueError):
        _parse_stats["failure"] += 1
        return None


def _strip_code_fences(text: str) -> str:
    """Strip markdown code fences from LLM output."""
    # Handle ```json ... ``` or ``` ... ```
    fence_match = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL)
    if fence_match:
        return fence_match.group(1).strip()
    return text.strip()


def get_parse_stats() -> dict:
    """Return parse success/failure counters."""
    return dict(_parse_stats)


def reset_parse_stats() -> None:
    """Reset counters (for testing)."""
    _parse_stats["success"] = 0
    _parse_stats["failure"] = 0
