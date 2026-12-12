"""
Synthesis Validator — Phase 7 Response Validation
A-MEM Agentic Memory Architecture V1.0
"""

import re
import threading


class SynthesisValidator:
    """Validates synthesis responses against quality thresholds."""

    _INLINE_CITATION_RE = re.compile(r"\[((?:note|mem|zf)[_-][A-Za-z0-9_-]+)\]")

    def __init__(
        self,
        min_confidence: float = 0.3,
        min_sources: int = 1,
        max_sources: int = 20,
        max_summary_length: int = 500,
        max_answer_length: int = 200,
    ) -> None:
        self.min_confidence = min_confidence
        self.min_sources = min_sources
        self.max_sources = max_sources
        self.max_summary_length = max_summary_length
        self.max_answer_length = max_answer_length

    @classmethod
    def _extract_inline_text_citations(cls, value: object, cited: list[str]) -> None:
        """Recursively scan string fields in synthesis output for inline ``[note_...]`` citations."""
        if isinstance(value, str):
            for match in cls._INLINE_CITATION_RE.finditer(value):
                cited.append(match.group(1))
        elif isinstance(value, list):
            for item in value:
                cls._extract_inline_text_citations(item, cited)
        elif isinstance(value, dict):
            for k, v in value.items():
                if k in ("sources", "citations"):
                    continue
                cls._extract_inline_text_citations(v, cited)

    @classmethod
    def _extract_cited_ids(cls, synthesis: dict) -> list[str]:
        """Collect all note IDs cited inside structured lists and inline synthesis text."""
        cited: list[str] = []
        for field_name in ("sources", "citations"):
            raw_list = synthesis.get(field_name)
            if not isinstance(raw_list, list):
                continue
            for item in raw_list:
                if isinstance(item, str) and item.strip():
                    cited.append(item.strip())
                elif isinstance(item, dict):
                    nid = item.get("note_id") or item.get("id")
                    if isinstance(nid, str) and nid.strip():
                        cited.append(nid.strip())
        cls._extract_inline_text_citations(synthesis, cited)
        return list(dict.fromkeys(cited))

    def verify_citations(
        self,
        response: dict,
        retrieved_note_ids: set[str] | list[str] | None = None,
    ) -> tuple[bool, list[str]]:
        """Verify that every cited source ID matches an actually retrieved note ID.

        When ``retrieved_note_ids`` is omitted, the allowed set is derived from
        ``response["sources"]``. Returns ``(is_grounded, fabricated_ids)``.
        """
        synthesis = response.get("synthesis", {})
        response_sources = response.get("sources", [])

        response_source_ids = [
            str(s.get("note_id") or s.get("id"))
            for s in response_sources
            if isinstance(s, dict) and (s.get("note_id") or s.get("id"))
        ]
        allowed_ids = (
            set(retrieved_note_ids) if retrieved_note_ids is not None else set(response_source_ids)
        )

        fabricated: list[str] = []
        if retrieved_note_ids is not None:
            for sid in response_source_ids:
                if sid not in allowed_ids and sid not in fabricated:
                    fabricated.append(sid)

        if isinstance(synthesis, dict):
            for cid in self._extract_cited_ids(synthesis):
                if cid not in allowed_ids and cid not in fabricated:
                    fabricated.append(cid)

        return len(fabricated) == 0, fabricated

    def citation_report(self, response: dict) -> dict:
        """Distinguish absent citations from IDs verified against retrieved sources."""
        synthesis = response.get("synthesis", {})
        cited = self._extract_cited_ids(synthesis) if isinstance(synthesis, dict) else []
        valid, unknown = self.verify_citations(response)
        return {
            "status": ("verified" if valid else "invalid") if cited else "uncited",
            "cited_ids": cited,
            "unknown_ids": unknown,
        }

    def validate_response(
        self,
        response: dict,
        *,
        retrieved_note_ids: set[str] | list[str] | None = None,
    ) -> tuple[bool, list[str]]:
        """Validate a complete synthesis response, including citation grounding."""
        errors = []
        synthesis = response.get("synthesis", {})
        sources = response.get("sources", [])

        # Validate synthesis
        if "confidence" in synthesis:
            conf = synthesis["confidence"]
            if not isinstance(conf, (int, float)):
                errors.append("confidence must be a number")
            elif conf < self.min_confidence:
                errors.append(f"confidence below threshold: {conf} < {self.min_confidence}")

        # Validate sources
        if len(sources) < self.min_sources:
            errors.append(f"sources count below minimum: {len(sources)} < {self.min_sources}")
        if len(sources) > self.max_sources:
            errors.append(f"sources count exceeds maximum: {len(sources)} > {self.max_sources}")

        # Strict citation verification (Spec 002 FR-021)
        is_grounded, fabricated = self.verify_citations(
            response, retrieved_note_ids=retrieved_note_ids
        )
        if not is_grounded:
            for bad_id in fabricated:
                errors.append(f"fabricated citation: {bad_id} not in retrieved sources")

        return len(errors) == 0, errors

    def check_quality_score(self, response: dict) -> dict:
        """Compute a quality score for a response."""
        synthesis = response.get("synthesis", {})
        sources = response.get("sources", [])

        confidence = synthesis.get("confidence", 0)
        confidence_score = min(1.0, confidence / 0.7)
        source_score = min(1.0, len(sources) / 5)

        completeness = 1.0
        if "answer" not in synthesis and "summary" not in synthesis:
            completeness = 0.0

        score = confidence_score * 0.4 + source_score * 0.3 + completeness * 0.3

        return {
            "score": round(score, 3),
            "components": {
                "confidence": round(confidence_score, 3),
                "sources": round(source_score, 3),
                "completeness": round(completeness, 3),
            },
            "quality": "EXCELLENT" if score >= 0.8 else "GOOD" if score >= 0.5 else "NEEDS_WORK",
        }


_validator: SynthesisValidator | None = None
_validator_lock = threading.Lock()


def get_synthesis_validator() -> SynthesisValidator:
    global _validator
    if _validator is None:
        with _validator_lock:
            if _validator is None:
                _validator = SynthesisValidator()
    return _validator
