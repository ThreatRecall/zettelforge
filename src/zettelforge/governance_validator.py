"""
Governance Validator for ZettelForge

Automatically validates operations against our governance documentation
(GOV-003, GOV-007, GOV-011, GOV-012, and GOV-013 for PII).

PII validation via Microsoft Presidio is optional -- disabled by default,
no new core dependencies. Requires ``pip install zettelforge[pii]`` and
``governance.pii.enabled: true`` in config.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from zettelforge.log import get_logger
from zettelforge.prompt_injection_guard import (
    PromptInjectionError,
    assert_no_prompt_injection,
)

if TYPE_CHECKING:
    from zettelforge.config import LimitsConfig, PIIConfig

_logger = get_logger("zettelforge.governance")


class GovernanceValidator:
    """
    Validates ZettelForge operations against governance rules.

    When ``pii_config`` is provided and enabled, PIIValidator is loaded
    lazily (soft dependency on presidio-analyzer). The core package never
    hard-depends on it.
    """

    def __init__(
        self,
        governance_dir: Path | None = None,
        pii_config: PIIConfig | None = None,
        limits_config: LimitsConfig | None = None,
    ) -> None:
        self.governance_dir = governance_dir
        self.rules = self._load_governance_rules()
        self._pii = None
        # RFC-014: operation limits (DoS mitigation)
        self._limits = limits_config

        # RFC-013: Optional PII validator. If the config says enabled but
        # presidio-analyzer is not installed, log a warning and continue --
        # no core functionality breaks.
        if pii_config and pii_config.enabled:
            try:
                from zettelforge.pii_validator import PIIValidator

                self._pii = PIIValidator(
                    action=pii_config.action,
                    placeholder=pii_config.redact_placeholder,
                    entities=pii_config.entities,
                    language=pii_config.language,
                    nlp_model=pii_config.nlp_model,
                )
                _logger.info("pii_validator_loaded", action=pii_config.action)
            except ImportError:
                _logger.warning(
                    "pii_validator_unavailable",
                    hint="Install with: pip install zettelforge[pii]",
                )

    def _load_governance_rules(self) -> dict:
        """Load key governance rules relevant to memory operations."""
        rules = {
            "GOV-003": {"python_standards": True, "type_hints": True, "naming": True},
            "GOV-007": {"testing": True, "coverage": 0.8},
            "GOV-011": {
                "security": True,
                "input_validation": True,
                "no_hardcoded_secrets": True,
            },
            "GOV-012": {"observability": True, "structured_logging": True},
        }
        return rules

    def validate_operation(self, operation: str, data: object = None) -> tuple[bool, list[str]]:
        """
        Validate an operation against governance rules.

        Returns: (is_valid, list_of_violations)
        """
        violations = []

        if operation == "remember":
            if not isinstance(data, str) and not hasattr(data, "content"):
                violations.append("GOV-011: Input validation required for memory storage")

            if "GOV-012" in self.rules:
                pass  # Should log operation (placeholder)

        is_valid = len(violations) == 0
        return is_valid, violations

    def validate_remember(self, content: str) -> str:
        """Validate content for remember().

        Runs governance rules and optional PII detection.
        If PII is configured with action=redact, returns redacted content.
        If PII is configured with action=block and PII found, raises.

        Returns:
            Content safe to store (possibly redacted).
        """
        # Base governance validation
        is_valid, violations = self.validate_operation("remember", content)
        if not is_valid:
            raise GovernanceViolationError(f"Governance violation in remember: {violations}")

        # RFC-014: Content size limit (DoS mitigation)
        if (
            self._limits is not None
            and self._limits.max_content_length > 0
            and len(content) > self._limits.max_content_length
        ):
            raise GovernanceViolationError(
                f"Content exceeds max_content_length "
                f"({len(content)} > {self._limits.max_content_length} bytes). "
                f"Increase governance.limits.max_content_length or "
                f"reduce input size."
            )

        try:
            assert_no_prompt_injection(content, field="remember.content")
        except PromptInjectionError as exc:
            raise GovernanceViolationError(str(exc)) from exc

        # RFC-013: Optional PII validation
        if self._pii is not None:
            try:
                passed, processed, detections = self._pii.validate(content)
            except ImportError:
                # presidio-analyzer not installed -- skip PII gracefully
                _logger.warning(
                    "pii_validation_skipped",
                    hint="Install with: pip install zettelforge[pii]",
                )
                return content
            except GovernanceViolationError:
                raise
            except Exception as exc:
                # PIIBlockedError and any other non-recoverable PII error
                # is converted to GovernanceViolationError so the caller
                # (memory_manager._remember_inner) catches it via its
                # existing except GovernanceViolationError handler.
                raise GovernanceViolationError(f"PII validation failed: {exc}") from exc
            if not passed:
                raise GovernanceViolationError(
                    f"PII validation blocked content: {len(detections)} detections"
                )
            if detections:
                _logger.info(
                    "pii_validation_applied",
                    action=self._pii._action,
                    count=len(detections),
                )
            return processed

        return content

    def enforce(self, operation: str, data: object = None) -> str:
        """Enforce governance.

        For ``remember`` operations, returns (possibly redacted) content.
        For other operations, returns the original data.
        Raises GovernanceViolationError on violations.
        """
        # Always run the structural validation first so callers that pass
        # invalid data (e.g. ``None``) get a GovernanceViolationError, not a
        # silently-returned ``None`` or a ``TypeError`` deeper in the pipeline.
        is_valid, violations = self.validate_operation(operation, data)
        if not is_valid:
            raise GovernanceViolationError(f"Governance violation in {operation}: {violations}")

        if operation == "remember" and isinstance(data, str):
            return self.validate_remember(data)
        return data if isinstance(data, str) else ""


class GovernanceViolationError(Exception):
    """Raised when a governance rule is violated."""

    pass


class TLPEgressViolationError(GovernanceViolationError):
    """Raised when restricted TLP notes would be sent to a cloud LLM provider."""

    def __init__(
        self, message: str, *, note_ids: list[str], highest_tlp: str, max_allowed: str
    ) -> None:
        super().__init__(message)
        self.note_ids = note_ids
        self.highest_tlp = highest_tlp
        self.max_allowed = max_allowed


# ── Traffic Light Protocol (TLP 2.0 + v1 WHITE compat) ───────────────────────

_TLP_RANK: dict[str, int] = {
    "": 0,
    "CLEAR": 0,
    "WHITE": 0,
    "GREEN": 1,
    "AMBER": 2,
    "AMBER+STRICT": 3,
    "AMBER_STRICT": 3,
    "RED": 4,
}

_RANK_TO_CANONICAL_TLP: dict[int, str] = {
    0: "TLP:CLEAR",
    1: "TLP:GREEN",
    2: "TLP:AMBER",
    3: "TLP:AMBER+STRICT",
    4: "TLP:RED",
}

_DEFAULT_CLOUD_MAX_TLP: str = "TLP:AMBER"


def _strip_tlp_prefix(tlp: str | None) -> str:
    raw = (tlp or "").strip().upper()
    if raw.startswith("TLP:"):
        raw = raw[4:].strip()
    return raw.replace(" ", "")


def tlp_rank(tlp: str | None, *, unknown_rank: int = 4) -> int:
    """Return numeric TLP sensitivity rank ``0..4``.

    Empty / unmarked / ``CLEAR`` / ``WHITE`` map to ``0``; ``GREEN`` -> ``1``;
    ``AMBER`` -> ``2``; ``AMBER+STRICT`` -> ``3``; ``RED`` -> ``4``.
    Unknown non-empty markings return ``unknown_rank``: ``4`` (``TLP:RED``) for
    note markings and ``0`` (``TLP:CLEAR``) for caller/egress ceilings so both
    directions fail closed.
    """
    key = _strip_tlp_prefix(tlp)
    if key in _TLP_RANK:
        return _TLP_RANK[key]
    return unknown_rank


def normalize_tlp(tlp: str | None, *, for_ceiling: bool = False) -> str:
    """Normalize a TLP string to canonical TLP 2.0 form (or ``""`` if empty)."""
    key = _strip_tlp_prefix(tlp)
    if not key:
        return ""
    rank = tlp_rank(key, unknown_rank=0 if for_ceiling else 4)
    return _RANK_TO_CANONICAL_TLP[rank]


def tlp_allowed(note_tlp: str | None, max_tlp: str | None) -> bool:
    """Return True when ``note_tlp`` does not exceed ``max_tlp``.

    If ``max_tlp`` is None or empty, no caller TLP filter is active and all
    notes are allowed. Unrecognized ``max_tlp`` ceilings fail closed to
    ``TLP:CLEAR`` (rank 0) while unrecognized note markings fail closed to
    ``TLP:RED`` (rank 4).
    """
    if max_tlp is None or not str(max_tlp).strip():
        return True
    return tlp_rank(note_tlp, unknown_rank=4) <= tlp_rank(max_tlp, unknown_rank=0)


def max_tlp_marking(markings: Iterable[str | None]) -> str:
    """Return the high-water-mark canonical TLP across an iterable of markings."""
    highest = 0
    for m in markings:
        rank = tlp_rank(m, unknown_rank=4)
        if rank > highest:
            highest = rank
    return _RANK_TO_CANONICAL_TLP[highest]


def source_tlp(content: str, *markings: str | None) -> str:
    """Apply the strictest explicit or line-leading TLP marking before splitting text."""
    labels = [normalize_tlp(m) or "TLP:RED" for m in markings if m and m.strip()]
    for match in re.finditer(r"(?im)^[ \t\ufeff]*TLP[ \t]*:[ \t]*([^\s]*)", content):
        labels.append(match.group(1).rstrip(".,;") or "RED")
    return max_tlp_marking(labels) if labels else ""


def _is_remote_url(url: str) -> bool:
    """Only explicit loopback endpoints count as in-host HTTP inference."""
    return urlsplit(url).hostname not in {"127.0.0.1", "::1", "localhost"}


def assert_embedding_egress_allowed(tlp: str | None) -> None:
    """Apply the cloud ceiling when embedding marked text off-host."""
    from zettelforge.vector_memory import get_embedding_provider, get_embedding_url

    if tlp and get_embedding_provider() == "ollama" and _is_remote_url(get_embedding_url()):
        assert_tlp_cloud_egress_allowed([], tlp=tlp, provider="remote_embedding")


def _sends_off_host(provider: str) -> bool:
    from zettelforge.llm_client import get_ollama_url

    name = provider.strip().lower()
    if name == "ollama":
        return _is_remote_url(get_ollama_url())
    return name not in {"local", "mock"}


def get_cloud_max_tlp() -> str:
    """Return the configured maximum TLP permitted for cloud LLM egress."""
    import os

    env_val = os.environ.get("ZETTELFORGE_CLOUD_MAX_TLP", "").strip()
    if env_val:
        return normalize_tlp(env_val, for_ceiling=True) or _DEFAULT_CLOUD_MAX_TLP
    try:
        from zettelforge.config import get_config

        cfg_val = getattr(get_config().governance, "cloud_max_tlp", "")
        if cfg_val:
            return normalize_tlp(cfg_val, for_ceiling=True) or _DEFAULT_CLOUD_MAX_TLP
    except Exception:
        _logger.debug("cloud_max_tlp_config_lookup_failed", exc_info=True)
    return _DEFAULT_CLOUD_MAX_TLP


def assert_tlp_cloud_egress_allowed(
    notes: list[Any],
    *,
    provider: str | None = None,
    max_cloud_tlp: str | None = None,
    tlp: str | None = None,
) -> None:
    """Fail closed if restricted TLP notes would be sent to a cloud LLM provider.

    In-process and loopback providers may handle restricted material unless
    a fallback sends text off-host. Include ``tlp`` for unpersisted source
    content. Remote providers block notes exceeding ``max_cloud_tlp``
    (default ``TLP:AMBER``, so ``TLP:AMBER+STRICT`` and ``TLP:RED`` are refused
    unless explicitly overridden). Unrecognized ceilings fail closed to
    ``TLP:CLEAR``.
    """
    if not notes and not tlp:
        return

    candidate_providers: list[str] = []
    if provider is not None:
        candidate_providers.append(provider)
    else:
        from zettelforge.llm_client import _fallback_provider, get_llm_provider

        primary = get_llm_provider()
        candidate_providers.append(primary)
        fallback = _fallback_provider(primary)
        if fallback:
            candidate_providers.append(fallback)

    cloud_provider = next((p for p in candidate_providers if _sends_off_host(p)), None)
    if cloud_provider is None:
        return

    ceiling = (
        normalize_tlp(max_cloud_tlp, for_ceiling=True) if max_cloud_tlp else get_cloud_max_tlp()
    )
    ceiling_rank = tlp_rank(ceiling, unknown_rank=0)

    blocked_ids: list[str] = []
    highest_rank = tlp_rank(tlp)
    for note in notes:
        meta = getattr(note, "metadata", None)
        note_tlp = getattr(meta, "tlp", "") if meta is not None else ""
        rank = tlp_rank(note_tlp, unknown_rank=4)
        if rank > ceiling_rank:
            blocked_ids.append(str(getattr(note, "id", "")))
            highest_rank = max(highest_rank, rank)

    if highest_rank > ceiling_rank:
        blocked_count = len(blocked_ids) + int(tlp_rank(tlp) > ceiling_rank)
        highest_str = _RANK_TO_CANONICAL_TLP[highest_rank]
        _logger.warning(
            "tlp_cloud_egress_blocked",
            provider=cloud_provider,
            highest_tlp=highest_str,
            max_cloud_tlp=ceiling,
            blocked_count=blocked_count,
        )
        raise TLPEgressViolationError(
            f"Blocked cloud LLM egress via '{cloud_provider}': "
            f"{blocked_count} source(s) marked up to {highest_str} exceed "
            f"cloud limit {ceiling}. Use a local LLM provider or explicitly "
            f"set ZETTELFORGE_CLOUD_MAX_TLP.",
            note_ids=blocked_ids,
            highest_tlp=highest_str,
            max_allowed=ceiling,
        )
