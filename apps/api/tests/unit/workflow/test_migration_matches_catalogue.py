"""The migration's frozen task-type list must equal the catalogue in code.

Adding a task type is a deliberate change in two places; this test is what makes
forgetting one of them a failure instead of a runtime database error.
"""

import importlib.util
from pathlib import Path

from workflow.task_catalogue import TaskType

MIGRATION = (
    Path(__file__).resolve().parents[3] / "migrations" / "versions" / "0002_month_one_tables.py"
)


def _migration_task_types() -> set[str]:
    spec = importlib.util.spec_from_file_location("migration_0002", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return set(module.TASK_TYPES)


def test_the_migration_lists_exactly_the_catalogue() -> None:
    assert _migration_task_types() == {member.value for member in TaskType}
