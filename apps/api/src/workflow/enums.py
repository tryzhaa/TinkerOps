"""Stage and task enumerations from docs/workflow-engine.md.

All 11 stages are defined. Month-one stages are 0, 1, 2, 3 and 6; the rest are
inert but their transitions are still tested (docs/testing-strategy.md).
"""

from enum import IntEnum, StrEnum


class Stage(IntEnum):
    """Stages 0-10, strategy section 4. The order is fixed in code."""

    INSTITUTIONAL_APPROVAL = 0
    PORTAL_REGISTRATION = 1
    POSTER_DESIGN = 2
    COPY_GENERATION = 3
    DISTRIBUTION = 4
    REGISTRATION_DRIVE = 5
    PRE_EVENT_CHECKLIST = 6
    VOLUNTEER_MOBILISATION = 7
    EVENT_DAY = 8
    WRAP_UP = 9
    REPORTING = 10


MONTH_ONE_STAGES: frozenset[Stage] = frozenset(
    {
        Stage.INSTITUTIONAL_APPROVAL,
        Stage.PORTAL_REGISTRATION,
        Stage.POSTER_DESIGN,
        Stage.COPY_GENERATION,
        Stage.PRE_EVENT_CHECKLIST,
    }
)


class TaskKind(StrEnum):
    """Every task is exactly one kind (CLAUDE.md)."""

    AGENT = "agent"
    INTEGRATION = "integration"
    APPROVAL = "approval"
    HUMAN = "human"


class TaskStatus(StrEnum):
    """`pending -> ready -> running -> (waiting) -> done`, with side exits."""

    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    BLOCKED_ON_HELPER = "blocked_on_helper"
    NEEDS_HUMAN = "needs_human"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


TERMINAL_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.SKIPPED}
)
