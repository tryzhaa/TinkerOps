"""Volunteer roles for an event (docs/strategy.md, Stage 7).

The lead names a person for a role; the person accepts or declines on their own screen.
A role nobody has accepted is shown as unfilled, which is the escalation: it stays at the
top of the lead's page until someone takes it. Messages are not sent from here (no WhatsApp
credentials exist); the reminder is a banner on the volunteer's page the evening before
and the morning of the event.
"""

import uuid
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from routes.auth import Caller, caller_from
from routes.db import as_lead, engine, signed_in
from routes.events import _page, _same_origin

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]

ROLES = (
    "registration desk",
    "photography",
    "videography",
    "hosting support",
    "crowd management",
    "social media",
)
SHOT_LIST = (
    "A group photo with the full audience",
    "The host or mentor mid-session",
    "Candid shots of the audience working",
    "Two or three short vertical clips for reels",
)


def reminder(starts_at: datetime, now: datetime | None = None) -> str | None:
    """The banner for a volunteer: the evening before, then the morning of the event."""
    now = now or datetime.now(UTC)
    until = starts_at - now
    if timedelta(0) < until <= timedelta(hours=24):
        return "This event is within a day. Please check the time and place below."
    return None


@router.get("/events/{event_id}/team", response_class=HTMLResponse)
def team_page(event_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        title = connection.execute(
            sa.text("SELECT title FROM events WHERE id = :e AND chapter_id = :c"),
            {"e": event_id, "c": profile.chapter_id},
        ).scalar_one_or_none()
        if title is None:
            raise HTTPException(status_code=404, detail="no such event")
        rows = connection.execute(
            sa.text(
                "SELECT v.role, v.status, p.display_name FROM volunteer_assignments v "
                "JOIN profiles p ON p.user_id = v.user_id WHERE v.event_id = :e "
                "ORDER BY v.role, p.display_name"
            ),
            {"e": event_id},
        ).all()
        people = connection.execute(
            sa.text(
                "SELECT user_id, display_name FROM profiles WHERE chapter_id = :c "
                "AND deleted_at IS NULL ORDER BY display_name"
            ),
            {"c": profile.chapter_id},
        ).all()
    filled = {r.role for r in rows if r.status == "accepted"}
    unfilled = [r for r in ROLES if r not in filled]
    warning = (
        f'<div class="errors">No one has accepted: {escape(", ".join(unfilled))}.</div>'
        if unfilled
        else ""
    )
    table = (
        "".join(
            f"<tr><td>{escape(r.role)}</td><td>{escape(r.display_name)}</td><td>{r.status}</td></tr>"
            for r in rows
        )
        or "<tr><td colspan=3>No one is assigned yet.</td></tr>"
    )
    who = "".join(f'<option value="{p.user_id}">{escape(p.display_name)}</option>' for p in people)
    what = "".join(f"<option>{escape(r)}</option>" for r in ROLES)
    shots = "".join(f"<li>{escape(s)}</li>" for s in SHOT_LIST)
    body = f"""<h1>Team</h1><p>For {escape(title)}.</p>{warning}
<table><tr><th>Role</th><th>Person</th><th>Status</th></tr>{table}</table>
<h2>Assign a role</h2>
<form method="post" action="/events/{event_id}/team">
<label for="person">Person</label><select id="person" name="person">{who}</select>
<label for="role">Role</label><select id="role" name="role">{what}</select>
<button type="submit">Assign</button></form>
<h2>Shot list for photography</h2><ul>{shots}</ul>
<p><a href="/events/{event_id}">Back to the event</a></p>"""
    return _page("Team", body)


@router.post("/events/{event_id}/team", response_model=None)
def assign(
    event_id: uuid.UUID,
    request: Request,
    caller: CallerDep,
    person: Annotated[str, Form()] = "",
    role: Annotated[str, Form()] = "",
) -> RedirectResponse:
    _same_origin(request)
    with as_lead(caller) as (connection, profile):
        # Authorisation first: a non-lead gets 403 whatever they send.
        if role not in ROLES:
            raise HTTPException(status_code=422, detail="choose one of the listed roles")
        try:
            user = uuid.UUID(person)
        except ValueError:
            raise HTTPException(status_code=422, detail="choose a person") from None
        known = connection.execute(
            sa.text(
                "SELECT (SELECT count(*) FROM events WHERE id = :e AND chapter_id = :c) AS e, "
                "(SELECT count(*) FROM profiles WHERE user_id = :u AND chapter_id = :c "
                "AND deleted_at IS NULL) AS u"
            ),
            {"e": event_id, "c": profile.chapter_id, "u": user},
        ).one()
        if not known.e or not known.u:
            raise HTTPException(status_code=404, detail="no such event or person")
        connection.execute(
            sa.text(
                "INSERT INTO volunteer_assignments (chapter_id, event_id, user_id, role) "
                "VALUES (:c, :e, :u, :r) ON CONFLICT (event_id, user_id, role) DO NOTHING"
            ),
            {"c": profile.chapter_id, "e": event_id, "u": user, "r": role},
        )
    return RedirectResponse(f"/events/{event_id}/team", status_code=303)


@router.get("/me/assignments", response_class=HTMLResponse)
def my_assignments(caller: CallerDep) -> HTMLResponse:
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        zone = connection.execute(
            sa.text("SELECT timezone FROM chapters WHERE id = :c"), {"c": profile.chapter_id}
        ).scalar_one()
        rows = connection.execute(sa.text("SELECT * FROM my_assignments()")).all()
    if not rows:
        return _page("My roles", "<h1>My roles</h1><p>You have no roles yet.</p>")
    from zoneinfo import ZoneInfo

    items = []
    for r in rows:
        when = f"{r.event_starts_at.astimezone(ZoneInfo(zone)):%a %d %b, %I:%M %p}"
        banner = reminder(r.event_starts_at)
        answer = (
            f'<form method="post" action="/assignments/{r.id}/accept">'
            "<button>Accept</button></form>"
            f'<form method="post" action="/assignments/{r.id}/decline">'
            "<button>Decline</button></form>"
            if r.status == "assigned"
            else f"<strong>{escape(r.status)}</strong>"
        )
        note = f"<p><em>{escape(banner)}</em></p>" if banner and r.status == "accepted" else ""
        items.append(
            f"<tr><td>{escape(r.role)}<br><small>{escape(r.event_title)} · {escape(when)} · "
            f"{escape(r.venue or '')}</small>{note}</td><td>{answer}</td></tr>"
        )
    return _page("My roles", f"<h1>My roles</h1><table>{''.join(items)}</table>")


def _respond(assignment_id: uuid.UUID, request: Request, caller: Caller, accept: bool) -> None:
    _same_origin(request)
    with engine().begin() as connection, signed_in(connection, caller):
        found = connection.execute(
            sa.text("SELECT respond_to_assignment(:i, :a)"), {"i": assignment_id, "a": accept}
        ).scalar_one()
    if not found:
        raise HTTPException(status_code=404, detail="no such role for you")


@router.post("/assignments/{assignment_id}/accept", response_model=None)
def accept(assignment_id: uuid.UUID, request: Request, caller: CallerDep) -> RedirectResponse:
    _respond(assignment_id, request, caller, True)
    return RedirectResponse("/me/assignments", status_code=303)


@router.post("/assignments/{assignment_id}/decline", response_model=None)
def decline(assignment_id: uuid.UUID, request: Request, caller: CallerDep) -> RedirectResponse:
    _respond(assignment_id, request, caller, False)
    return RedirectResponse("/me/assignments", status_code=303)
