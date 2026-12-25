"""The manual fallback for portal registration (docs/implementation-plan.md, Week 4).

Shows the values the helper would type, ready to copy, and lets the lead mark the
registration done when they did it themselves. It exists so a portal redesign or a
missing helper never blocks an event.
"""

import uuid
from html import escape
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from routes.auth import Caller, caller_from
from routes.db import as_lead
from routes.events import _page, _same_origin
from workflow import helper_service
from workflow.engine import settle
from workflow.portal import label

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]


@router.get("/events/{event_id}/portal", response_class=HTMLResponse)
def portal_page(event_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        row = connection.execute(
            sa.text(
                "SELECT a.content, p.status::text AS decision, e.title FROM artifacts a "
                "JOIN approvals p ON p.artifact_id = a.id JOIN events e ON e.id = a.event_id "
                "WHERE a.event_id = :e AND a.chapter_id = :c AND a.kind = 'portal_values' "
                "AND NOT a.stale ORDER BY a.version DESC LIMIT 1"
            ),
            {"e": event_id, "c": profile.chapter_id},
        ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="no portal values yet")
    rows = "".join(
        f'<tr><th>{escape(label(k))}</th><td><input readonly value="{escape(v)}" '
        f'aria-label="{escape(label(k))}"></td></tr>'
        for k, v in row.content["values"].items()
    )
    note = (
        ""
        if row.decision == "approved"
        else "<p>These values have not been approved yet. Approve them in the inbox first.</p>"
    )
    body = f"""<h1>Register by hand</h1><p>For {escape(row.title)}. Copy each value into the
TinkerHub portal form, press submit yourself, then mark it done.</p>{note}
<table>{rows}</table>
<form method="post" action="/events/{event_id}/portal/done">
<button type="submit">I registered it myself</button></form>
<p><a href="/events/{event_id}">Back to the event</a></p>"""
    return _page("Register by hand", body, 200)


@router.post("/events/{event_id}/portal/done", response_model=None)
def portal_done(event_id: uuid.UUID, request: Request, caller: CallerDep) -> RedirectResponse:
    _same_origin(request)
    with as_lead(caller) as (connection, profile):
        task = connection.execute(
            sa.text(
                "SELECT id FROM tasks WHERE event_id = :e AND chapter_id = :c "
                "AND task_type = 'portal_readback' "
                "AND status IN ('ready', 'running', 'blocked_on_helper', 'needs_human')"
            ),
            {"e": event_id, "c": profile.chapter_id},
        ).scalar_one_or_none()
        if task is None:
            raise HTTPException(status_code=409, detail="there is nothing to mark done yet")
        helper_service.done_by_hand(connection, profile.chapter_id, task)
        settle(connection, profile.chapter_id, event_id)
    return RedirectResponse(f"/events/{event_id}", status_code=303)
