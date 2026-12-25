"""Usage metrics for the lead (docs/agents.md, Cost and Evaluation): read-only.

Approval rate is the share of decided drafts approved without the lead editing them,
per output type: the real-world quality score. Fallback rate is the share of agent
tasks that used the template because the model was unavailable or its draft failed
the checks. Latency is the task's own time, not the waiting on humans or the laptop.
"""

import uuid
from dataclasses import dataclass
from datetime import date

import sqlalchemy as sa
from sqlalchemy.engine import Connection


@dataclass(frozen=True)
class ApprovalRate:
    kind: str
    decided: int
    approved_unedited: int

    @property
    def rate(self) -> float:
        return self.approved_unedited / self.decided if self.decided else 0.0


@dataclass(frozen=True)
class AgentUsage:
    task_type: str
    runs: int
    fallbacks: int
    p50_latency_ms: int

    @property
    def fallback_rate(self) -> float:
        return self.fallbacks / self.runs if self.runs else 0.0


@dataclass(frozen=True)
class DailyCalls:
    day: date
    calls: int


def approval_rates(connection: Connection, chapter_id: uuid.UUID) -> list[ApprovalRate]:
    rows = connection.execute(
        sa.text(
            "SELECT a.kind::text AS kind, count(*) AS decided, "
            "count(*) FILTER (WHERE p.status = 'approved' AND a.source <> 'user') AS clean "
            "FROM approvals p JOIN artifacts a ON a.id = p.artifact_id "
            "WHERE p.chapter_id = :c AND p.status IN ('approved', 'rejected', 'changes_requested') "
            "AND a.kind <> 'plan' GROUP BY a.kind ORDER BY a.kind"
        ),
        {"c": chapter_id},
    )
    return [ApprovalRate(r.kind, r.decided, r.clean) for r in rows]


def agent_usage(connection: Connection, chapter_id: uuid.UUID) -> list[AgentUsage]:
    rows = connection.execute(
        sa.text(
            "SELECT task_type, count(*) AS runs, count(*) FILTER (WHERE NOT used_ai) AS fallbacks, "
            "coalesce(percentile_disc(0.5) WITHIN GROUP (ORDER BY latency_ms), 0) AS p50 "
            "FROM ai_calls WHERE chapter_id = :c GROUP BY task_type ORDER BY task_type"
        ),
        {"c": chapter_id},
    )
    return [AgentUsage(r.task_type, r.runs, r.fallbacks, r.p50) for r in rows]


def daily_ai_calls(
    connection: Connection, chapter_id: uuid.UUID, days: int = 14
) -> list[DailyCalls]:
    """Requests that really reached a model, per day, against the free tier's daily limit."""
    rows = connection.execute(
        sa.text(
            "SELECT created_at::date AS day, count(*) AS calls FROM ai_calls "
            "WHERE chapter_id = :c AND used_ai AND created_at > now() - make_interval(days => :d) "
            "GROUP BY 1 ORDER BY 1 DESC"
        ),
        {"c": chapter_id, "d": days},
    )
    return [DailyCalls(r.day, r.calls) for r in rows]
