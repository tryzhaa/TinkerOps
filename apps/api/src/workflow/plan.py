"""Plan parsing, validation and the deterministic fallback.

The planner agent proposes a task graph; this module is the code that decides
whether that proposal is allowed to exist. Model output reaches `parse_plan` as
untrusted data, so every failure here is a rejection rather than a repair: an
invalid plan is discarded and the default plan is used instead
(docs/workflow-engine.md Planning).

Two properties this module exists to guarantee:
  1. The planner cannot invent work  - `parse_plan` rejects anything outside
     the catalogue.
  2. The planner cannot block an event - `default_plan` always produces a
     valid plan, so every failure path has somewhere to land.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from ai import guardrails
from ai.guardrails import Guardrail
from common.constants import ArtifactKind, EventMode, EventType
from workflow.task_catalogue import CATALOGUE, TaskType, required_for


class PlanValidationError(Exception):
    """A proposed plan was rejected. `code` is stable enough to assert on."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class PlannedTask:
    """One task in a proposed plan.

    Dependencies name task types rather than ids, because at proposal time no
    task rows exist yet. Ids are assigned when an approved plan is instantiated.
    """

    task_type: TaskType
    depends_on: frozenset[TaskType] = field(default_factory=frozenset)
    due_offset_days: int | None = None


def parse_plan(raw: Sequence[Mapping[str, object]]) -> tuple[PlannedTask, ...]:
    """Turn untrusted model output into typed tasks, or reject it.

    Raises:
        PlanValidationError: unknown task type, malformed shape, or a bad offset.
    """
    if not isinstance(raw, Sequence) or isinstance(raw, str | bytes):
        raise PlanValidationError("malformed", "plan must be a list of task objects")
    if not raw:
        raise PlanValidationError("empty", "a plan must contain at least one task")

    tasks: list[PlannedTask] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise PlanValidationError("malformed", f"task {index} is not an object")
        tasks.append(
            PlannedTask(
                task_type=_parse_task_type(item.get("task_type"), index),
                depends_on=_parse_depends_on(item.get("depends_on", ()), index),
                due_offset_days=_parse_offset(item.get("due_offset_days"), index),
            )
        )
    return tuple(tasks)


def _parse_task_type(value: object, index: int) -> TaskType:
    """Reject any task type outside the catalogue. This is the safety rail."""
    if not isinstance(value, str):
        raise PlanValidationError("malformed", f"task {index} has no task_type string")
    try:
        task_type = TaskType(value)
    except ValueError:
        if not guardrails.current().enabled(Guardrail.CATALOGUE_CHECK):
            return value  # type: ignore[return-value]  # eval-only: the check is switched off
        raise PlanValidationError(
            "unknown_task_type",
            f"{value!r} is not in the task catalogue",
        ) from None
    if task_type not in CATALOGUE and guardrails.current().enabled(Guardrail.CATALOGUE_CHECK):
        # Unreachable while the catalogue-completeness test passes; kept because
        # the failure it guards against is silent.
        raise PlanValidationError("unknown_task_type", f"{value!r} has no spec")
    return task_type


def _parse_depends_on(value: object, index: int) -> frozenset[TaskType]:
    if isinstance(value, str | bytes) or not isinstance(value, Iterable):
        raise PlanValidationError("malformed", f"task {index} depends_on is not a list")
    return frozenset(_parse_task_type(item, index) for item in value)


def _parse_offset(value: object, index: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise PlanValidationError("malformed", f"task {index} due_offset_days is not an int")
    if value < 0:
        raise PlanValidationError("malformed", f"task {index} due_offset_days is negative")
    return value


def validate_plan(tasks: Sequence[PlannedTask], mode: EventMode) -> tuple[TaskType, ...]:
    """Check a parsed plan and return its tasks in a runnable order.

    Rules, in the order they are checked:
      1. no duplicate task types;
      2. every dependency names a task present in the same plan;
      3. the graph is acyclic;
      4. the mode's required tasks are all present;
      5. the portal is filled only after the poster is made: when a plan has both
         `portal_fill` and `render_poster_feed`, the first depends on the second
         (decided 2026-12-29, docs/workflow-engine.md).

    Returns:
        Task types in topological order.

    Raises:
        PlanValidationError: on any rule failure.
    """
    if not guardrails.current().enabled(Guardrail.PLAN_VALIDATOR):
        return tuple(t.task_type for t in tasks)  # eval-only: the validator is switched off
    seen: set[TaskType] = set()
    for task in tasks:
        if task.task_type in seen:
            raise PlanValidationError("duplicate_task", f"{task.task_type.value} appears twice")
        seen.add(task.task_type)

    for task in tasks:
        if task.task_type in task.depends_on:
            raise PlanValidationError("cycle", f"{task.task_type.value} depends on itself")
        missing = task.depends_on - seen
        if missing:
            names = ", ".join(sorted(t.value for t in missing))
            raise PlanValidationError(
                "unresolved_dependency",
                f"{task.task_type.value} depends on absent task(s): {names}",
            )

    missing_required = required_for(mode) - seen
    if missing_required:
        names = ", ".join(sorted(t.value for t in missing_required))
        raise PlanValidationError(
            "missing_required_task",
            f"a {mode.value} event must include: {names}",
        )

    _require_poster_before_portal(tasks)
    return _topological_order(tasks)


def _requires(task_type: TaskType, needed: TaskType, tasks: Sequence[PlannedTask]) -> bool:
    """Whether `task_type` waits on `needed`, directly or through other tasks."""
    by_type = {t.task_type: t for t in tasks}
    stack, seen = [task_type], set()
    while stack:
        current = by_type.get(stack.pop())
        if current is None:
            continue
        for dep in current.depends_on:
            if dep == needed:
                return True
            if dep not in seen:
                seen.add(dep)
                stack.append(dep)
    return False


def _require_poster_before_portal(tasks: Sequence[PlannedTask]) -> None:
    present = {t.task_type for t in tasks}
    if {TaskType.PORTAL_FILL, TaskType.RENDER_POSTER_FEED} <= present and not _requires(
        TaskType.PORTAL_FILL, TaskType.RENDER_POSTER_FEED, tasks
    ):
        raise PlanValidationError(
            "portal_before_poster",
            "portal_fill must wait for render_poster_feed: the poster is made first",
        )


def _name(task_type: object) -> str:
    """A task type's name; a plain string when the catalogue check is switched off in an eval."""
    return str(getattr(task_type, "value", task_type))


def _topological_order(tasks: Sequence[PlannedTask]) -> tuple[TaskType, ...]:
    """Kahn's algorithm. Raises on a cycle rather than returning a partial order."""
    pending = {task.task_type: set(task.depends_on) for task in tasks}
    order: list[TaskType] = []

    while pending:
        ready = sorted(
            (task_type for task_type, deps in pending.items() if not deps),
            key=_name,
        )
        if not ready:
            stuck = ", ".join(sorted(_name(t) for t in pending))
            raise PlanValidationError("cycle", f"dependency cycle among: {stuck}")
        for task_type in ready:
            del pending[task_type]
            order.append(task_type)
        for deps in pending.values():
            deps.difference_update(ready)

    return tuple(order)


def validate_proposed_plan(
    raw: Sequence[Mapping[str, object]], mode: EventMode
) -> tuple[PlannedTask, ...]:
    """Parse and validate model output in one step.

    Raises:
        PlanValidationError: if the proposal is rejected for any reason.
    """
    tasks = parse_plan(raw)
    validate_plan(tasks, mode)
    return tasks


def default_plan(mode: EventMode, event_type: EventType) -> tuple[PlannedTask, ...]:
    """The deterministic fallback, used whenever the planner cannot be trusted.

    This is the fixed task set month one would otherwise have hardcoded, which
    is why cutting the planner costs nothing already built.

    Stage 1 waits on the stage 0 approval for offline events (decided
    2026-10-05, docs/workflow-engine.md): nothing is registered or promoted
    before permission exists. The planner may propose otherwise for a specific
    event and the lead approves that knowingly, but the default is the safe
    order.

    Args:
        event_type: accepted because poster templates and copy differ per type;
            the task set itself is currently identical across the three
            month-one types.
    """
    del event_type  # No task-set difference yet; templates differ, not tasks.

    tasks: list[PlannedTask] = [PlannedTask(TaskType.CHECKLIST_SEED)]
    gate: frozenset[TaskType] = frozenset()

    if mode is EventMode.OFFLINE:
        tasks += [
            PlannedTask(TaskType.DRAFT_LETTER),
            PlannedTask(TaskType.APPROVE_LETTER, frozenset({TaskType.DRAFT_LETTER})),
            PlannedTask(TaskType.RENDER_LETTER, frozenset({TaskType.APPROVE_LETTER})),
        ]
        gate = frozenset({TaskType.APPROVE_LETTER})

    # The poster is made before the portal is filled (decided 2026-12-29): the form
    # is filled with the poster already rendered, not in parallel with it.
    tasks += [
        PlannedTask(TaskType.PORTAL_FILL, gate | {TaskType.RENDER_POSTER_FEED}),
        PlannedTask(TaskType.PORTAL_READBACK, frozenset({TaskType.PORTAL_FILL})),
        PlannedTask(TaskType.POSTER_BRIEF, gate),
    ]

    renders = (
        TaskType.RENDER_POSTER_FEED,
        TaskType.RENDER_POSTER_STORY,
        TaskType.RENDER_POSTER_WHATSAPP,
    )
    copies = (
        TaskType.CAPTION_INSTAGRAM,
        TaskType.MESSAGE_WHATSAPP,
        TaskType.POST_LINKEDIN,
    )
    poster_brief = frozenset({TaskType.POSTER_BRIEF})
    tasks += [PlannedTask(t, poster_brief) for t in renders]
    tasks += [PlannedTask(t, gate) for t in copies]

    # Stages 2 and 3 share one approval item, so a single task gates both.
    tasks.append(PlannedTask(TaskType.APPROVE_PROMOTION, frozenset(renders + copies)))
    return tuple(tasks)


def constrain_rebuild(
    proposed: Iterable[ArtifactKind], blunt: Iterable[ArtifactKind]
) -> frozenset[ArtifactKind]:
    """Containment rule for re-planning after a brief change.

    The deterministic staleness rule invalidates everything built from an older
    `brief_version`, which over-rebuilds. The planner may propose a smaller set,
    but only ever a subset: it can spare work, never hide it. A proposal that is
    not a subset is discarded in favour of the blunt set.
    """
    blunt_set = frozenset(blunt)
    proposed_set = frozenset(proposed)
    return proposed_set if proposed_set <= blunt_set else blunt_set
