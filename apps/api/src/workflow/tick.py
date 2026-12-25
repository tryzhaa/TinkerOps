"""What one scheduler tick does (docs/workflow-engine.md, Waiting and scheduling).

Work is driven by due times stored in the database, so a missed tick is harmless
and a duplicated tick is idempotent. Today a tick requeues helper jobs whose
claimant went silent. The query it runs is also the keep-alive against
Supabase's 7-day inactivity pause.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.engine import Connection

from workflow.jobs import requeue_silent_helper_jobs
from workflow.retry import DEFAULT_RETRY_POLICY, RetryPolicy


@dataclass(frozen=True)
class TickResult:
    helper_jobs_requeued: int


def run_tick(
    connection: Connection, now: datetime, policy: RetryPolicy = DEFAULT_RETRY_POLICY
) -> TickResult:
    return TickResult(helper_jobs_requeued=requeue_silent_helper_jobs(connection, now, policy))
