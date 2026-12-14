"""Regression checks for timing and retry decorators."""

from unittest.mock import Mock

import pytest

from zettelforge import observability
from zettelforge.retry import RetryConfig, with_retry


def test_timing_preserves_call_and_omits_arguments_and_exception_data(monkeypatch):
    logger = Mock()
    monkeypatch.setattr(observability, "logger", logger)
    metrics = observability.Observability()

    @observability.timed_operation(metrics)
    def operation(value, *, token, success):
        if not success:
            raise ValueError(token)
        return value

    assert operation(3, token="private", success=True) == 3
    with pytest.raises(ValueError, match="private"):
        operation(4, token="private", success=False)
    assert "private" not in str(logger.mock_calls)
    assert logger.error.call_args.kwargs["error"] == "ValueError"
    assert metrics.get_metrics()["error_rate"] == 50


def test_retry_preserves_arguments_and_records_attempts():
    metrics = observability.Observability()
    work = Mock(side_effect=[ValueError("temporary"), 9])

    @with_retry(RetryConfig(max_attempts=2, base_delay=0), metrics)
    def operation(value, *, scale):
        return work(value, scale=scale)

    assert operation(3, scale=3) == 9
    assert work.call_args_list[0] == work.call_args_list[1]
    assert metrics.get_metrics()["operations"] == 2
    assert metrics.get_metrics()["errors"] == 1
