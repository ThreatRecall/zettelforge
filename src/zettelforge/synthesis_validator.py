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
    def _extract_citations(cls, value: object, cited: list[str]) -> None:
        """Recursively scan synthesis output for inline and structured citations."""
        if isinstance(value, str):
            for match in cls._INLINE_CITATION_RE.finditer(value):
                cited.append(match.group(1))
        elif isinstance(value, list):
            for item in value:
                cls._extract_citations(item, cited)
        elif isinstance(value, dict):
            for k, v in value.items():
                if k in ("sources", "citations"):
                    for item in v if isinstance(v, list) else [v]:
                        if isinstance(item, dict):
                            item = item.get("note_id") or item.get("id")
                        if isinstance(item, str) and item.strip():
                            cited.append(item.strip())
                    continue
                cls._extract_citations(v, cited)

    @classmethod
    def _extract_cited_ids(cls, synthesis: dict) -> list[str]:
        """Collect all note IDs cited inside structured lists and inline synthesis text."""
        cited: list[str] = []
        cls._extract_citations(synthesis, cited)
        return list(dict.fromkeys(cited))

    def verify_citations(
        self,
        response: dict,
        retrieved_note_ids: set[str] | list[str] | None = None,
    ) -> tuple[bool, list[str]]:
        """Return (IDs verified against retrieval, unknown IDs).

        Self-reported sources can show inconsistencies but cannot establish
        retrieval. A match checks ID membership only, without entailment.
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

        cited = self._extract_cited_ids(synthesis) if isinstance(synthesis, dict) else []
        for cid in cited:
            if cid not in allowed_ids and cid not in fabricated:
                fabricated.append(cid)

        return retrieved_note_ids is not None and bool(cited) and not fabricated, fabricated

    def citation_report(
        self, response: dict, *, retrieved_note_ids: set[str] | list[str] | None = None
    ) -> dict:
        """Require an independent retrieval receipt for verified status."""
        synthesis = response.get("synthesis", {})
        cited = self._extract_cited_ids(synthesis) if isinstance(synthesis, dict) else []
        valid, unknown = self.verify_citations(response, retrieved_note_ids)
        if unknown:
            status = "invalid"
        elif not cited:
            status = "uncited"
        else:
            status = "verified" if valid else "unverified"
        return {
            "status": status,
            "scope": "retrieved_note_ids" if retrieved_note_ids is not None else "response_sources",
            "claim_support": "unverified",
            "cited_ids": cited,
            "unknown_ids": unknown,
        }

    def validate_response(
        self,
        response: dict,
        *,
        retrieved_note_ids: set[str] | list[str] | None = None,
    ) -> tuple[bool, list[str]]:
        """Validate quality thresholds and citation ID membership."""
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
        report = self.citation_report(response, retrieved_note_ids=retrieved_note_ids)
        if report["status"] == "unverified":
            errors.append("citation validation requires independently retrieved note IDs")
        elif report["status"] == "uncited":
            errors.append("synthesis contains no citations")
        for bad_id in report["unknown_ids"]:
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
