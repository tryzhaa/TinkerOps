"""The enumerated task catalogue.

This is the safety rail that makes an agent acceptable in a tool that publishes
to students: the planner may only ever select from this list. A task type that
is not here cannot be proposed, and cannot be created by any code path
(docs/agents.md, docs/workflow-engine.md).

Adding a task type is a deliberate code change with a test, never a prompt edit.
"""

from dataclasses import dataclass
from enum import StrEnum

from common.constants import ArtifactKind, EventMode
from workflow.enums import Stage, TaskKind


class TaskType(StrEnum):
    """Every job an event can contain. The planner's entire vocabulary."""

    DRAFT_LETTER = "draft_letter"
    APPROVE_LETTER = "approve_letter"
    RENDER_LETTER = "render_letter"
    PORTAL_FILL = "portal_fill"
    PORTAL_READBACK = "portal_readback"
    POSTER_BRIEF = "poster_brief"
    RENDER_POSTER_FEED = "render_poster_feed"
    RENDER_POSTER_STORY = "render_poster_story"
    RENDER_POSTER_WHATSAPP = "render_poster_whatsapp"
    CAPTION_INSTAGRAM = "caption_instagram"
    MESSAGE_WHATSAPP = "message_whatsapp"
    POST_LINKEDIN = "post_linkedin"
    APPROVE_PROMOTION = "approve_promotion"
    CHECKLIST_SEED = "checklist_seed"


@dataclass(frozen=True)
class TaskSpec:
    """What a task type is, independent of any particular event.

    Attributes:
        stage: the stage this task belongs to. Stage order is fixed in code.
        kind: exactly one of the four task kinds.
        runs_on_helper: whether the task is executed by the laptop helper via a
            `helper_jobs` row rather than by the API (docs/architecture.md).
        produces: the artifact kind this task creates, if any.
        required_for_modes: modes where omitting this task makes the plan
            invalid. An offline event without a letter has no permission to
            happen, so the planner cannot drop it.
    """

    stage: Stage
    kind: TaskKind
    runs_on_helper: bool = False
    produces: ArtifactKind | None = None
    required_for_modes: frozenset[EventMode] = frozenset()


_OFFLINE_ONLY = frozenset({EventMode.OFFLINE})
_ALL_MODES = frozenset({EventMode.OFFLINE, EventMode.ONLINE})

CATALOGUE: dict[TaskType, TaskSpec] = {
    # Stage 0 - institutional approval. Offline events only. The letter text is
    # approved before it is rendered, so a render is never spent on unapproved
    # copy (docs/implementation-plan.md).
    TaskType.DRAFT_LETTER: TaskSpec(
        stage=Stage.INSTITUTIONAL_APPROVAL,
        kind=TaskKind.AGENT,
        produces=ArtifactKind.LETTER_TEXT,
        required_for_modes=_OFFLINE_ONLY,
    ),
    TaskType.APPROVE_LETTER: TaskSpec(
        stage=Stage.INSTITUTIONAL_APPROVAL,
        kind=TaskKind.APPROVAL,
        required_for_modes=_OFFLINE_ONLY,
    ),
    TaskType.RENDER_LETTER: TaskSpec(
        stage=Stage.INSTITUTIONAL_APPROVAL,
        kind=TaskKind.INTEGRATION,
        runs_on_helper=True,
        produces=ArtifactKind.LETTER_PDF,
        required_for_modes=_OFFLINE_ONLY,
    ),
    # Stage 1 - portal registration. Stops before submit; the lead presses it.
    TaskType.PORTAL_FILL: TaskSpec(
        stage=Stage.PORTAL_REGISTRATION,
        kind=TaskKind.INTEGRATION,
        runs_on_helper=True,
        produces=ArtifactKind.PORTAL_VALUES,
    ),
    TaskType.PORTAL_READBACK: TaskSpec(
        stage=Stage.PORTAL_REGISTRATION,
        kind=TaskKind.INTEGRATION,
        runs_on_helper=True,
    ),
    # Stage 2 - poster design. The model picks from enumerated options only.
    TaskType.POSTER_BRIEF: TaskSpec(
        stage=Stage.POSTER_DESIGN,
        kind=TaskKind.AGENT,
        produces=ArtifactKind.POSTER_BRIEF,
    ),
    TaskType.RENDER_POSTER_FEED: TaskSpec(
        stage=Stage.POSTER_DESIGN,
        kind=TaskKind.INTEGRATION,
        runs_on_helper=True,
        produces=ArtifactKind.POSTER_FEED,
    ),
    TaskType.RENDER_POSTER_STORY: TaskSpec(
        stage=Stage.POSTER_DESIGN,
        kind=TaskKind.INTEGRATION,
        runs_on_helper=True,
        produces=ArtifactKind.POSTER_STORY,
    ),
    TaskType.RENDER_POSTER_WHATSAPP: TaskSpec(
        stage=Stage.POSTER_DESIGN,
        kind=TaskKind.INTEGRATION,
        runs_on_helper=True,
        produces=ArtifactKind.POSTER_WHATSAPP,
    ),
    # Stage 3 - copy. Stages 2 and 3 share one approval item, which is why
    # APPROVE_PROMOTION sits here rather than one approval existing per stage.
    TaskType.CAPTION_INSTAGRAM: TaskSpec(
        stage=Stage.COPY_GENERATION,
        kind=TaskKind.AGENT,
        produces=ArtifactKind.CAPTION_INSTAGRAM,
    ),
    TaskType.MESSAGE_WHATSAPP: TaskSpec(
        stage=Stage.COPY_GENERATION,
        kind=TaskKind.AGENT,
        produces=ArtifactKind.MESSAGE_WHATSAPP,
    ),
    TaskType.POST_LINKEDIN: TaskSpec(
        stage=Stage.COPY_GENERATION,
        kind=TaskKind.AGENT,
        produces=ArtifactKind.POST_LINKEDIN,
    ),
    TaskType.APPROVE_PROMOTION: TaskSpec(
        stage=Stage.COPY_GENERATION,
        kind=TaskKind.APPROVAL,
    ),
    # Stage 6 - checklist. Runs in parallel from event creation, so every event
    # has it regardless of mode.
    TaskType.CHECKLIST_SEED: TaskSpec(
        stage=Stage.PRE_EVENT_CHECKLIST,
        kind=TaskKind.INTEGRATION,
        required_for_modes=_ALL_MODES,
    ),
}


def spec(task_type: TaskType) -> TaskSpec:
    """The spec for a task type.

    Raises:
        KeyError: if the type is absent from the catalogue, which means the
            enum and the catalogue have drifted apart. A unit test asserts they
            cannot.
    """
    return CATALOGUE[task_type]


def required_for(mode: EventMode) -> frozenset[TaskType]:
    """Task types a plan must contain for this mode, or be rejected."""
    return frozenset(t for t, s in CATALOGUE.items() if mode in s.required_for_modes)


def runs_on_helper(task_type: TaskType) -> bool:
    """Whether this task is executed by the laptop helper."""
    return CATALOGUE[task_type].runs_on_helper
