"""Attaching a plan to an event: propose, store, then wait for the lead (docs/workflow-engine.md).

The model call happens before any database transaction opens, so a slow or failing
provider never holds a connection. If anything here fails the event still exists,
and the event page offers "Create plan" - an AI outage never blocks an event.
"""

import logging
import uuid

from agents.planner import propose_plan
from ai.adapter import Provider
from common.constants import EventMode, EventType
from routes.auth import Caller
from routes.db import as_lead
from workflow.plans import has_live_plan, store_outcome

log = logging.getLogger(__name__)


def attach_plan(
    caller: Caller, event_id: uuid.UUID, mode: str, event_type: str, provider: Provider | None
) -> bool:
    """Create a pending plan for the event unless it already has one. True if one was made."""
    outcome = propose_plan(provider, EventMode(mode), EventType(event_type))
    with as_lead(caller) as (connection, profile):
        if has_live_plan(connection, event_id):
            return False
        store_outcome(connection, profile.chapter_id, event_id, outcome)
    return True


def attach_plan_safely(
    caller: Caller, event_id: uuid.UUID, mode: str, event_type: str, provider: Provider | None
) -> None:
    try:
        attach_plan(caller, event_id, mode, event_type, provider)
    except Exception:  # the event exists; "Create plan" on its page retries
        log.exception("could not attach a plan to event %s", event_id)
