"""What a brief change undoes (docs/workflow-engine.md Staleness, docs/ui-ux.md).

Pure: rows in, an `Impact` out. The same function drives the confirmation
screen's wording and the writes that follow, so what the lead is told is exactly
what happens.

Decision: the `plan` artifact is only invalidated when the change alters the task
set (mode or event type). Otherwise "move it to 4pm" would void the plan's approval,
and nothing may run before the plan is approved, which would stall the whole event.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from uuid import UUID

from common.constants import ArtifactKind
from workflow.enums import TaskStatus
from workflow.plan import constrain_rebuild
from workflow.transitions import can_transition

PLAN_AFFECTING_FIELDS = frozenset({"mode", "event_type"})
# Tasks that can go straight back to pending. The others are in flight.
_REOPENABLE = (TaskStatus.DONE, TaskStatus.AWAITING_APPROVAL, TaskStatus.READY)
_IN_FLIGHT = (TaskStatus.RUNNING, TaskStatus.BLOCKED_ON_HELPER, TaskStatus.NEEDS_HUMAN)


@dataclass(frozen=True)
class ArtifactRow:
    id: UUID
    kind: ArtifactKind
    brief_version: int
    stale: bool
    approved: bool
    published: bool


@dataclass(frozen=True)
class TaskRow:
    id: UUID
    name: str
    status: TaskStatus
    artifact_id: UUID | None
    depends_on: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class Impact:
    artifact_ids: tuple[UUID, ...] = ()
    voided: tuple[str, ...] = ()  # artifact kinds whose approval is voided
    reopened_ids: tuple[UUID, ...] = ()
    reopened: tuple[str, ...] = ()  # task names
    in_flight: tuple[str, ...] = ()  # tasks running now; they finish with the old brief
    published: tuple[str, ...] = ()  # kinds already public: cannot be recalled

    @property
    def is_empty(self) -> bool:
        return not (self.artifact_ids or self.reopened_ids or self.in_flight)


def compute_impact(
    changed: Collection[str],
    new_version: int,
    artifacts: Iterable[ArtifactRow],
    tasks: Iterable[TaskRow],
    proposed_rebuild: Collection[ArtifactKind] | None = None,
) -> Impact:
    """`proposed_rebuild` is the planner's smaller proposal, honoured only as a subset."""
    if not changed:
        return Impact()
    plan_changes = bool(PLAN_AFFECTING_FIELDS & set(changed))
    blunt = [
        a
        for a in artifacts
        if a.brief_version < new_version
        and not a.stale
        and (a.kind is not ArtifactKind.PLAN or plan_changes)
    ]
    if proposed_rebuild is not None:
        keep = constrain_rebuild(proposed_rebuild, (a.kind for a in blunt))
        chosen = [a for a in blunt if a.kind in keep]
    else:
        chosen = blunt
    ids = {a.id for a in chosen}

    task_list = list(tasks)
    seeds = [t for t in task_list if t.artifact_id in ids]
    reopen = {t.id: t for t in seeds if t.status in _REOPENABLE}
    # Anything downstream of a reopened task must be redone too.
    grew = True
    while grew:
        grew = False
        for t in task_list:
            if t.id in reopen or t.status not in _REOPENABLE:
                continue
            if any(d in reopen for d in t.depends_on):
                reopen[t.id] = t
                grew = True
    assert all(can_transition(t.status, TaskStatus.PENDING) for t in reopen.values())

    return Impact(
        artifact_ids=tuple(a.id for a in chosen),
        voided=tuple(a.kind.value for a in chosen if a.approved),
        reopened_ids=tuple(reopen),
        reopened=tuple(t.name for t in reopen.values()),
        in_flight=tuple(t.name for t in seeds if t.status in _IN_FLIGHT),
        published=tuple(a.kind.value for a in chosen if a.published),
    )
