"""Retry policy for transient failures (docs/workflow-engine.md, Retries).

Decided in week 1, as the implementation plan asks: 3 attempts, then `failed`
and visible in the UI. Delays grow geometrically so a rate-limited free tier
gets room to recover. Revise the numbers from `docs/failure-modes.md`.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: timedelta = timedelta(seconds=30)
    factor: int = 4
    max_delay: timedelta = timedelta(minutes=15)
    # A job claimed and then silent for this long is requeued (implementation plan, week 1).
    stale_claim_after: timedelta = timedelta(minutes=10)

    def delay_after(self, attempts: int) -> timedelta:
        """Wait before the next try, given how many attempts have already failed."""
        if attempts < 1:
            raise ValueError("attempts counts failures and starts at 1")
        delay = self.base_delay * (self.factor ** (attempts - 1))
        return min(delay, self.max_delay)

    def exhausted(self, attempts: int) -> bool:
        return attempts >= self.max_attempts

    def next_run_at(self, attempts: int, now: datetime) -> datetime | None:
        """When to retry, or None when the task should move to `failed`."""
        if self.exhausted(attempts):
            return None
        return now + self.delay_after(attempts)

    def claim_is_stale(self, claimed_at: datetime, now: datetime) -> bool:
        return now - claimed_at >= self.stale_claim_after


DEFAULT_RETRY_POLICY = RetryPolicy()
