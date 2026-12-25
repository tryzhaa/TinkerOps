"""The catalogue is the rail that keeps model output from becoming an action.

These tests guard drift between the enum and the catalogue, which would fail
silently: a task type with no spec would be accepted by the enum check and then
blow up at execution time.
"""

from common.constants import EventMode
from workflow.enums import MONTH_ONE_STAGES, Stage, TaskKind
from workflow.task_catalogue import CATALOGUE, TaskType, required_for, runs_on_helper


def test_every_task_type_has_a_spec() -> None:
    assert set(CATALOGUE) == set(TaskType)


def test_no_spec_without_a_task_type() -> None:
    assert all(isinstance(task_type, TaskType) for task_type in CATALOGUE)


def test_every_month_one_task_sits_in_a_month_one_stage() -> None:
    for task_type, task_spec in CATALOGUE.items():
        assert task_spec.stage in MONTH_ONE_STAGES, task_type


def test_offline_events_require_the_letter_chain() -> None:
    required = required_for(EventMode.OFFLINE)
    assert TaskType.DRAFT_LETTER in required
    assert TaskType.APPROVE_LETTER in required
    assert TaskType.RENDER_LETTER in required


def test_online_events_do_not_require_a_letter() -> None:
    required = required_for(EventMode.ONLINE)
    assert TaskType.DRAFT_LETTER not in required
    assert TaskType.RENDER_LETTER not in required


def test_every_event_requires_the_checklist() -> None:
    for mode in EventMode:
        assert TaskType.CHECKLIST_SEED in required_for(mode)


def test_render_and_portal_tasks_run_on_the_helper() -> None:
    """Only `render_*` and `portal_*` leave the backend (docs/architecture.md)."""
    for task_type in TaskType:
        expected = task_type.value.startswith(("render_", "portal_"))
        assert runs_on_helper(task_type) is expected, task_type


def test_helper_tasks_are_never_agent_or_approval_kind() -> None:
    for task_type, task_spec in CATALOGUE.items():
        if task_spec.runs_on_helper:
            assert task_spec.kind is TaskKind.INTEGRATION, task_type


def test_the_shared_promotion_approval_covers_both_stages() -> None:
    """Stages 2 and 3 share one approval item, so there is exactly one."""
    approvals = [t for t, s in CATALOGUE.items() if s.kind is TaskKind.APPROVAL]
    promotion = [
        t for t in approvals if CATALOGUE[t].stage in (Stage.POSTER_DESIGN, Stage.COPY_GENERATION)
    ]
    assert promotion == [TaskType.APPROVE_PROMOTION]
