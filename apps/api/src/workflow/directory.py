"""The chapter's mentor and venue names, for the command box to match against.

Names and aliases only (docs/data-model.md). Matching is exact apart from case and
surrounding space: a near match is a question for the lead, never a silent guess.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.engine import Connection


class DbDirectory:
    def __init__(self, connection: Connection, chapter_id: uuid.UUID) -> None:
        self._connection = connection
        self._chapter = chapter_id

    def _find(self, table: str, name: str) -> str | None:
        # `table` is one of two fixed names below, never user input.
        row = self._connection.execute(
            text(
                f"SELECT name FROM {table} WHERE chapter_id = :c AND deleted_at IS NULL "
                "AND (lower(name) = lower(btrim(:n)) OR EXISTS "
                "(SELECT 1 FROM unnest(aliases) a WHERE lower(a) = lower(btrim(:n)))) LIMIT 1"
            ),
            {"c": self._chapter, "n": name},
        ).scalar_one_or_none()
        return row

    def find_mentor(self, name: str) -> str | None:
        return self._find("mentors", name)

    def find_venue(self, name: str) -> str | None:
        return self._find("venues", name)
