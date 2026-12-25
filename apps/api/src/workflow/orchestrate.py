"""One step of an event's run: settle the engine, run what became ready, repeat."""

import uuid

from sqlalchemy.engine import Connection

from workflow.engine import settle
from workflow.helper_service import reconcile
from workflow.runner import Ctx, run_ready


def step(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, ctx: Ctx | None = None
) -> None:
    ctx = ctx or Ctx()
    reconcile(connection)
    while True:
        settle(connection, chapter_id, event_id)
        if not run_ready(connection, chapter_id, event_id, ctx):
            return
