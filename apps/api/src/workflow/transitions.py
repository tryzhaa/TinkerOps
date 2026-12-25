"""Task status transitions and dependency readiness (docs/workflow-engine.md).

Pure functions: no database, no clock. The state machine is the only writer of
task status, so the rules live in one place that can be tested exhaustively.
"""

from collections.abc import Iterable, Mapping
from uuid import UUID

from workflow.enums import TERMINAL_STATUSES, TaskStatus

S = TaskStatus

# `pending -> ready -> running -> (waiting) -> done`, with side exits.
_ALLOWED: Mapping[TaskStatus, frozenset[TaskStatus]] = {
    S.PENDING: frozenset({S.READY, S.SKIPPED}),
    S.READY: frozenset({S.RUNNING, S.PENDING, S.SKIPPED}),
    S.RUNNING: frozenset(
        {S.AWAITING_APPROVAL, S.BLOCKED_ON_HELPER, S.NEEDS_HUMAN, S.DONE, S.FAILED, S.READY}
    ),
    S.AWAITING_APPROVAL: frozenset({S.DONE, S.READY, S.FAILED, S.PENDING, S.SKIPPED}),
    S.BLOCKED_ON_HELPER: frozenset({S.RUNNING, S.NEEDS_HUMAN, S.DONE, S.FAILED, S.SKIPPED}),
    S.NEEDS_HUMAN: frozenset({S.RUNNING, S.DONE, S.FAILED, S.SKIPPED}),
    # A failed task can be retried by the lead; done and skipped are final except
    # that a brief change returns affected tasks to pending (staleness rule).
    S.FAILED: frozenset({S.READY, S.SKIPPED}),
    S.DONE: frozenset({S.PENDING}),
    S.SKIPPED: frozenset(),
}


class InvalidTransitionError(Exception):
    def __init__(self, current: TaskStatus, target: TaskStatus) -> None:
        super().__init__(f"task cannot move from {current.value} to {target.value}")
        self.current = current
        self.target = target


def can_transition(current: TaskStatus, target: TaskStatus) -> bool:
    return target in _ALLOWED[current]


def require_transition(current: TaskStatus, target: TaskStatus) -> None:
    if not can_transition(current, target):
        raise InvalidTransitionError(current, target)


def is_terminal(status: TaskStatus) -> bool:
    return status in TERMINAL_STATUSES


def tasks_now_ready(
    statuses: Mapping[UUID, TaskStatus],
    depends_on: Mapping[UUID, Iterable[UUID]],
    *,
    plan_approved: bool,
) -> frozenset[UUID]:
    """Pending tasks whose dependencies are all `done`.

    Nothing becomes ready before the plan is approved: before approval there is
    no task to run (docs/workflow-engine.md, Planning step 5). A dependency
    that is missing from `statuses` blocks the task, never unblocks it.
    """
    if not plan_approved:
        return frozenset()
    ready: set[UUID] = set()
    for task_id, status in statuses.items():
        if status is not S.PENDING:
            continue
        deps = tuple(depends_on.get(task_id, ()))
        if all(statuses.get(dep) is S.DONE for dep in deps):
            ready.add(task_id)
    return frozenset(ready)
