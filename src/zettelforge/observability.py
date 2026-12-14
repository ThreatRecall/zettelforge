"""Observability helpers for ZettelForge.

.. note::
   As of v2.2.0 this module is **not wired into** ``MemoryManager``. GOV-012
   observability is satisfied by ``zettelforge.log`` (structlog) and
   ``zettelforge.ocsf`` (audit events). This module is kept for users who
   want a lightweight ``@timed_operation`` decorator on their own code and
   may be removed in a future release.
"""

import time
from collections.abc import Callable
from functools import wraps
from typing import ParamSpec, TypeVar

from zettelforge.log import get_logger

logger = get_logger("zettelforge.observability")


P = ParamSpec("P")
T = TypeVar("T")


class Observability:
    """
    Observability wrapper for ZettelForge operations.
    Provides structured logging, metrics, and tracing.
    """

    def __init__(self) -> None:
        self.metrics: dict[str, float] = {
            "operations": 0,
            "errors": 0,
            "total_latency_ms": 0,
            "cache_hits": 0,
            "cache_misses": 0,
        }

    def log_operation(
        self, operation: str, duration_ms: float, success: bool = True, **kwargs: object
    ) -> None:
        """Log operation with structured data."""
        self.metrics["operations"] += 1
        if not success:
            self.metrics["errors"] += 1
        self.metrics["total_latency_ms"] += duration_ms

        log_data = {
            "operation": operation,
            "duration_ms": round(duration_ms, 2),
            "success": success,
            **kwargs,
        }

        if success:
            logger.info("operation_completed", **log_data)
        else:
            logger.error("operation_failed", **log_data)

    def record_cache_event(self, hit: bool) -> None:
        if hit:
            self.metrics["cache_hits"] += 1
        else:
            self.metrics["cache_misses"] += 1

    def get_metrics(self) -> dict[str, float]:
        total_ops = self.metrics["operations"]
        avg_latency = self.metrics["total_latency_ms"] / total_ops if total_ops > 0 else 0
        return {
            **self.metrics,
            "avg_latency_ms": round(avg_latency, 2),
            "error_rate": round(self.metrics["errors"] / total_ops * 100, 2)
            if total_ops > 0
            else 0,
        }


def timed_operation(obs: Observability) -> Callable[[Callable[P, T]], Callable[P, T]]:
    """Decorator to automatically time and log operations."""

    def decorator(func: Callable[P, T]) -> Callable[P, T]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            start = time.perf_counter()
            try:
                result = func(*args, **kwargs)
                duration_ms = (time.perf_counter() - start) * 1000
                obs.log_operation(func.__name__, duration_ms, success=True)
                return result
            except Exception as e:
                duration_ms = (time.perf_counter() - start) * 1000
                obs.log_operation(func.__name__, duration_ms, success=False, error=type(e).__name__)
                raise

        return wrapper

    return decorator
