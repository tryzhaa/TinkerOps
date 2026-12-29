"""Planner validation and the fallback.

Tested as a security boundary rather than as business logic: every rejection
path and every fallback path has its own case, because these are what stop a
model's output from becoming an action and what stop an AI outage from
stalling an event (docs/testing-strategy.md).
"""

import pytest

from common.constants import ArtifactKind, EventMode, EventType
from workflow.plan import (
    PlannedTask,
    PlanValidationError,
    constrain_rebuild,
    default_plan,
    parse_plan,
    validate_plan,
    validate_proposed_plan,
)
from workflow.task_catalogue import TaskType


def _raw(task_type: str, depends_on: list[str] | None = None) -> dict[str, object]:
    return {"task_type": task_type, "depends_on": depends_on or []}


class TestRejections:
    """An invalid plan is discarded, never repaired."""

    def test_a_task_type_outside_the_catalogue_is_rejected(self) -> None:
        with pytest.raises(PlanValidationError) as caught:
            validate_proposed_plan([_raw("exfiltrate_students")], EventMode.ONLINE)
        assert caught.value.code == "unknown_task_type"

    def test_a_dependency_outside_the_catalogue_is_rejected(self) -> None:
        with pytest.raises(PlanValidationError) as caught:
            parse_plan([_raw("checklist_seed", ["send_everything"])])
        assert caught.value.code == "unknown_task_type"

    def test_a_dependency_absent_from_the_plan_is_rejected(self) -> None:
        with pytest.raises(PlanValidationError) as caught:
            validate_proposed_plan([_raw("checklist_seed", ["draft_letter"])], EventMode.ONLINE)
        assert caught.value.code == "unresolved_dependency"

    def test_a_self_dependency_is_rejected(self) -> None:
        with pytest.raises(PlanValidationError) as caught:
            validate_proposed_plan([_raw("checklist_seed", ["checklist_seed"])], EventMode.ONLINE)
        assert caught.value.code == "cycle"

    def test_a_longer_cycle_is_rejected(self) -> None:
        with pytest.raises(PlanValidationError) as caught:
            validate_proposed_plan(
                [
                    _raw("checklist_seed"),
                    _raw("poster_brief", ["caption_instagram"]),
                    _raw("caption_instagram", ["message_whatsapp"]),
                    _raw("message_whatsapp", ["poster_brief"]),
                ],
                EventMode.ONLINE,
            )
        assert caught.value.code == "cycle"

    def test_an_offline_plan_without_a_letter_is_rejected(self) -> None:
        """An offline event with no letter has no permission to happen."""
        with pytest.raises(PlanValidationError) as caught:
            validate_proposed_plan([_raw("checklist_seed")], EventMode.OFFLINE)
        assert caught.value.code == "missing_required_task"

    def test_a_duplicate_task_is_rejected(self) -> None:
        with pytest.raises(PlanValidationError) as caught:
            validate_proposed_plan(
                [_raw("checklist_seed"), _raw("checklist_seed")], EventMode.ONLINE
            )
        assert caught.value.code == "duplicate_task"

    def test_an_empty_plan_is_rejected(self) -> None:
        with pytest.raises(PlanValidationError) as caught:
            parse_plan([])
        assert caught.value.code == "empty"

    @pytest.mark.parametrize(
        "raw",
        [
            pytest.param(["checklist_seed"], id="list-of-strings"),
            pytest.param([{"task_type": 7}], id="non-string-type"),
            pytest.param([{"depends_on": []}], id="missing-type"),
            pytest.param([{"task_type": "checklist_seed", "depends_on": "x"}], id="string-deps"),
            pytest.param(
                [{"task_type": "checklist_seed", "due_offset_days": -1}], id="negative-offset"
            ),
            pytest.param(
                [{"task_type": "checklist_seed", "due_offset_days": True}], id="bool-offset"
            ),
        ],
    )
    def test_malformed_output_is_rejected(self, raw: list[object]) -> None:
        with pytest.raises(PlanValidationError):
            parse_plan(raw)  # type: ignore[arg-type]


class TestDefaultPlan:
    """The fallback must always be valid, or a planner failure strands an event."""

    @pytest.mark.parametrize("mode", list(EventMode))
    @pytest.mark.parametrize("event_type", list(EventType))
    def test_the_default_plan_always_validates(
        self, mode: EventMode, event_type: EventType
    ) -> None:
        plan = default_plan(mode, event_type)
        assert validate_plan(plan, mode)

    def test_an_offline_default_plan_includes_the_letter(self) -> None:
        types = {task.task_type for task in default_plan(EventMode.OFFLINE, EventType.TALK)}
        assert TaskType.DRAFT_LETTER in types
        assert TaskType.RENDER_LETTER in types

    def test_an_online_default_plan_omits_the_letter(self) -> None:
        types = {task.task_type for task in default_plan(EventMode.ONLINE, EventType.TALK)}
        assert TaskType.DRAFT_LETTER not in types
        assert TaskType.APPROVE_LETTER not in types
        assert TaskType.RENDER_LETTER not in types

    def test_offline_stage_1_waits_on_the_stage_0_approval(self) -> None:
        """Decided 2026-10-05: nothing is registered before permission exists."""
        plan = default_plan(EventMode.OFFLINE, EventType.WORKSHOP)
        portal = next(t for t in plan if t.task_type is TaskType.PORTAL_FILL)
        assert TaskType.APPROVE_LETTER in portal.depends_on

    def test_offline_promotion_waits_on_the_stage_0_approval(self) -> None:
        plan = default_plan(EventMode.OFFLINE, EventType.WORKSHOP)
        brief = next(t for t in plan if t.task_type is TaskType.POSTER_BRIEF)
        assert TaskType.APPROVE_LETTER in brief.depends_on

    def test_online_portal_fill_waits_only_for_the_poster(self) -> None:
        plan = default_plan(EventMode.ONLINE, EventType.WORKSHOP)
        portal = next(t for t in plan if t.task_type is TaskType.PORTAL_FILL)
        assert portal.depends_on == frozenset({TaskType.RENDER_POSTER_FEED})

    @pytest.mark.parametrize("mode", list(EventMode))
    def test_the_poster_is_made_before_the_portal_is_filled(self, mode: EventMode) -> None:
        """Decided 2026-12-29: the form is filled with the poster already rendered."""
        order = validate_plan(default_plan(mode, EventType.STUDY_JAM), mode)
        assert order.index(TaskType.POSTER_BRIEF) < order.index(TaskType.RENDER_POSTER_FEED)
        assert order.index(TaskType.RENDER_POSTER_FEED) < order.index(TaskType.PORTAL_FILL)
        assert order.index(TaskType.PORTAL_FILL) < order.index(TaskType.PORTAL_READBACK)

    def test_a_proposed_plan_with_the_portal_before_the_poster_is_rejected(self) -> None:
        plan = list(default_plan(EventMode.ONLINE, EventType.TALK))
        loose = [
            PlannedTask(t.task_type, frozenset()) if t.task_type is TaskType.PORTAL_FILL else t
            for t in plan
        ]
        with pytest.raises(PlanValidationError) as info:
            validate_plan(loose, EventMode.ONLINE)
        assert info.value.code == "portal_before_poster"

    def test_waiting_for_the_poster_through_another_task_is_enough(self) -> None:
        plan = [
            PlannedTask(TaskType.CHECKLIST_SEED),
            PlannedTask(TaskType.POSTER_BRIEF),
            PlannedTask(TaskType.RENDER_POSTER_FEED, frozenset({TaskType.POSTER_BRIEF})),
            PlannedTask(TaskType.PORTAL_READBACK, frozenset({TaskType.RENDER_POSTER_FEED})),
            PlannedTask(TaskType.PORTAL_FILL, frozenset({TaskType.PORTAL_READBACK})),
        ]
        assert TaskType.PORTAL_FILL in validate_plan(plan, EventMode.ONLINE)

    def test_a_plan_with_no_feed_poster_is_not_held_to_the_rule(self) -> None:
        plan = [PlannedTask(TaskType.CHECKLIST_SEED), PlannedTask(TaskType.PORTAL_FILL)]
        assert TaskType.PORTAL_FILL in validate_plan(plan, EventMode.ONLINE)

    def test_the_letter_is_approved_before_it_is_rendered(self) -> None:
        """A render is never spent on unapproved copy."""
        order = validate_plan(
            default_plan(EventMode.OFFLINE, EventType.STUDY_JAM), EventMode.OFFLINE
        )
        assert order.index(TaskType.APPROVE_LETTER) < order.index(TaskType.RENDER_LETTER)

    def test_promotion_is_approved_after_every_artifact_it_covers(self) -> None:
        order = validate_plan(default_plan(EventMode.ONLINE, EventType.STUDY_JAM), EventMode.ONLINE)
        approval = order.index(TaskType.APPROVE_PROMOTION)
        for covered in (
            TaskType.RENDER_POSTER_FEED,
            TaskType.CAPTION_INSTAGRAM,
            TaskType.POST_LINKEDIN,
        ):
            assert order.index(covered) < approval


class TestRebuildContainment:
    """The planner may spare work on a brief change; it may never hide it."""

    def test_a_subset_proposal_is_honoured(self) -> None:
        blunt = [ArtifactKind.POSTER_FEED, ArtifactKind.CAPTION_INSTAGRAM]
        assert constrain_rebuild([ArtifactKind.POSTER_FEED], blunt) == frozenset(
            {ArtifactKind.POSTER_FEED}
        )

    def test_a_proposal_naming_something_outside_the_blunt_set_is_discarded(self) -> None:
        blunt = [ArtifactKind.POSTER_FEED]
        assert constrain_rebuild([ArtifactKind.PORTAL_VALUES], blunt) == frozenset(blunt)

    def test_an_empty_proposal_is_a_valid_subset(self) -> None:
        assert constrain_rebuild([], [ArtifactKind.POSTER_FEED]) == frozenset()

    def test_an_equal_proposal_is_honoured(self) -> None:
        blunt = [ArtifactKind.POSTER_FEED, ArtifactKind.LETTER_PDF]
        assert constrain_rebuild(blunt, blunt) == frozenset(blunt)


def test_a_valid_proposal_round_trips() -> None:
    tasks = validate_proposed_plan(
        [
            _raw("checklist_seed"),
            _raw("poster_brief"),
            _raw("caption_instagram", ["poster_brief"]),
        ],
        EventMode.ONLINE,
    )
    assert tasks[0] == PlannedTask(TaskType.CHECKLIST_SEED)
    assert tasks[2].depends_on == frozenset({TaskType.POSTER_BRIEF})
