from itertools import pairwise
from uuid import uuid4

import pytest

from workflow.enums import TaskStatus
from workflow.transitions import (
    InvalidTransitionError,
    can_transition,
    require_transition,
    tasks_now_ready,
)

S = TaskStatus


def test_the_happy_path_is_allowed_end_to_end() -> None:
    path = [S.PENDING, S.READY, S.RUNNING, S.AWAITING_APPROVAL, S.DONE]
    for current, target in pairwise(path):
        assert can_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (S.PENDING, S.DONE),  # cannot skip running
        (S.PENDING, S.RUNNING),  # must be ready first
        (S.DONE, S.RUNNING),  # done is final except staleness
        (S.SKIPPED, S.READY),  # skipped is final
        (S.FAILED, S.DONE),  # a failure is not silently turned into success
    ],
)
def test_illegal_transitions_are_refused(current: TaskStatus, target: TaskStatus) -> None:
    assert not can_transition(current, target)
    with pytest.raises(InvalidTransitionError):
        require_transition(current, target)


def test_a_brief_change_can_return_a_done_task_to_pending() -> None:
    assert can_transition(S.DONE, S.PENDING)


def test_every_status_has_a_rule() -> None:
    for status in TaskStatus:
        can_transition(status, S.PENDING)  # raises KeyError if a status is unmapped


def test_nothing_is_ready_before_the_plan_is_approved() -> None:
    a = uuid4()
    assert tasks_now_ready({a: S.PENDING}, {}, plan_approved=False) == frozenset()


def test_a_task_is_ready_only_when_every_dependency_is_done() -> None:
    a, b, c = uuid4(), uuid4(), uuid4()
    statuses = {a: S.DONE, b: S.RUNNING, c: S.PENDING}
    assert tasks_now_ready(statuses, {c: [a, b]}, plan_approved=True) == frozenset()
    statuses[b] = S.DONE
    assert tasks_now_ready(statuses, {c: [a, b]}, plan_approved=True) == frozenset({c})


def test_a_missing_dependency_blocks_rather_than_unblocks() -> None:
    a = uuid4()
    assert tasks_now_ready({a: S.PENDING}, {a: [uuid4()]}, plan_approved=True) == frozenset()


def test_only_pending_tasks_are_reported_ready() -> None:
    a, b = uuid4(), uuid4()
    result = tasks_now_ready({a: S.RUNNING, b: S.DONE}, {}, plan_approved=True)
    assert result == frozenset()
