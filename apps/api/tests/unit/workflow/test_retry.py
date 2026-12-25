from datetime import UTC, datetime, timedelta

import pytest

from workflow.retry import DEFAULT_RETRY_POLICY, RetryPolicy

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def test_delays_grow_geometrically_and_are_capped() -> None:
    policy = RetryPolicy(max_attempts=10)
    assert policy.delay_after(1) == timedelta(seconds=30)
    assert policy.delay_after(2) == timedelta(minutes=2)
    assert policy.delay_after(3) == timedelta(minutes=8)
    assert policy.delay_after(4) == timedelta(minutes=15)  # capped
    assert policy.delay_after(9) == timedelta(minutes=15)


def test_the_third_failure_is_final() -> None:
    assert DEFAULT_RETRY_POLICY.next_run_at(1, NOW) == NOW + timedelta(seconds=30)
    assert DEFAULT_RETRY_POLICY.next_run_at(2, NOW) == NOW + timedelta(minutes=2)
    assert DEFAULT_RETRY_POLICY.next_run_at(3, NOW) is None


def test_attempts_below_one_are_a_programming_error() -> None:
    with pytest.raises(ValueError, match="starts at 1"):
        DEFAULT_RETRY_POLICY.delay_after(0)


def test_a_claim_is_stale_after_ten_minutes_of_silence() -> None:
    assert not DEFAULT_RETRY_POLICY.claim_is_stale(NOW - timedelta(minutes=9, seconds=59), NOW)
    assert DEFAULT_RETRY_POLICY.claim_is_stale(NOW - timedelta(minutes=10), NOW)
