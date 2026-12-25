"""The checklist: the lead's view of an event's items, and everyone's own screen.

A volunteer sees only items assigned to them, with the event's title and date and
nothing else of the event: no brief, no budget (docs/roles-permissions.md). That is
enforced in the database, so this code only has to ask.
"""

import uuid
from datetime import date, datetime, time
from html import escape
from typing import Annotated
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from common.dates import combine_local
from routes.auth import Caller, caller_from
from routes.db import engine, signed_in
from routes.events import _chapter_zone, _page, _same_origin

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]


def _safe_next(target: str, fallback: str) -> str:
    """Only ever redirect to a path on this site."""
    return target if target.startswith("/") and not target.startswith("//") else fallback


def _day(moment: datetime | None, zone: ZoneInfo) -> str:
    return f"{moment.astimezone(zone):%a %d %b}" if moment else "no date"


def _tick(item_id: uuid.UUID, done: bool, back: str) -> str:
    return (
        f'<form method="post" action="/checklist/{item_id}/done">'
        f'<input type="hidden" name="done" value="{0 if done else 1}">'
        f'<input type="hidden" name="next" value="{escape(back)}">'
        f'<button type="submit">{"Undo" if done else "Mark done"}</button></form>'
    )


def _note(item_id: uuid.UUID, note: str | None, back: str) -> str:
    return (
        f'<form method="post" action="/checklist/{item_id}/note">'
        f'<input type="hidden" name="next" value="{escape(back)}">'
        f'<input name="note" value="{escape(note or "")}" aria-label="Note" maxlength="500">'
        f'<button type="submit">Save note</button></form>'
    )


@router.get("/me", response_class=HTMLResponse)
def my_checklist(caller: CallerDep) -> HTMLResponse:
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        zone = _chapter_zone(connection, profile.chapter_id)
        rows = connection.execute(sa.text("SELECT * FROM my_checklist()")).all()
    if not rows:
        return _page("My checklist", "<h1>My checklist</h1><p>Nothing is assigned to you.</p>")
    items = "".join(
        f"<tr><td>{escape(r.label)}<br><small>{escape(r.event_title)} · "
        f"{_day(r.event_starts_at, zone)}</small></td>"
        f"<td>{'done' if r.done else 'due ' + _day(r.due_at, zone)}</td>"
        f"<td>{_tick(r.id, r.done, '/me')}{_note(r.id, r.note, '/me')}</td></tr>"
        for r in rows
    )
    return _page("My checklist", f"<h1>My checklist</h1><table>{items}</table>")


@router.post("/checklist/{item_id}/done", response_model=None)
def set_done(
    item_id: uuid.UUID,
    request: Request,
    caller: CallerDep,
    done: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/me",  # noqa: A002 - the form field is named `next`
) -> RedirectResponse:
    _same_origin(request)
    with engine().begin() as connection, signed_in(connection, caller):
        changed = connection.execute(
            sa.text(
                "UPDATE checklist_items SET done = :d, done_at = CASE WHEN :d THEN now() END, "
                "updated_at = now() WHERE id = :i"
            ),
            {"d": done == "1", "i": item_id},
        ).rowcount
    if not changed:
        raise HTTPException(status_code=404, detail="no such item")
    return RedirectResponse(_safe_next(next, "/me"), status_code=303)


@router.post("/checklist/{item_id}/note", response_model=None)
def set_note(
    item_id: uuid.UUID,
    request: Request,
    caller: CallerDep,
    note: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/me",  # noqa: A002
) -> RedirectResponse:
    _same_origin(request)
    with engine().begin() as connection, signed_in(connection, caller):
        changed = connection.execute(
            sa.text("UPDATE checklist_items SET note = :n, updated_at = now() WHERE id = :i"),
            {"n": note.strip()[:500] or None, "i": item_id},
        ).rowcount
    if not changed:
        raise HTTPException(status_code=404, detail="no such item")
    return RedirectResponse(_safe_next(next, "/me"), status_code=303)


@router.get("/events/{event_id}/checklist", response_class=HTMLResponse)
def event_checklist(event_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        if profile.role != "lead":
            raise HTTPException(status_code=403, detail="only the lead sees every item")
        zone = _chapter_zone(connection, profile.chapter_id)
        event = connection.execute(
            sa.text("SELECT title FROM events WHERE id = :e"), {"e": event_id}
        ).one_or_none()
        if event is None:
            raise HTTPException(status_code=404, detail="no such event")
        items = connection.execute(
            sa.text(
                "SELECT id, label, owner_id, due_at, done, note FROM checklist_items "
                "WHERE event_id = :e ORDER BY done, due_at NULLS LAST, label"
            ),
            {"e": event_id},
        ).all()
        team = connection.execute(
            sa.text(
                "SELECT user_id, display_name FROM profiles WHERE deleted_at IS NULL "
                "ORDER BY display_name"
            )
        ).all()
    back = f"/events/{event_id}/checklist"
    rows = []
    for item in items:
        options = '<option value="">Unassigned</option>' + "".join(
            f'<option value="{m.user_id}"{" selected" if m.user_id == item.owner_id else ""}>'
            f"{escape(m.display_name)}</option>"
            for m in team
        )
        due = f"{item.due_at.astimezone(zone):%Y-%m-%d}" if item.due_at else ""
        assign = (
            f'<form method="post" action="/events/{event_id}/checklist/{item.id}/assign">'
            f'<select name="owner" aria-label="Owner">{options}</select>'
            f'<input type="date" name="due" value="{due}" aria-label="Due date">'
            f'<button type="submit">Save</button></form>'
        )
        actions = _tick(item.id, item.done, back) + _note(item.id, item.note, back)
        rows.append(
            f"<tr><td>{escape(item.label)}{' ✓' if item.done else ''}</td>"
            f"<td>{assign}</td><td>{actions}</td></tr>"
        )
    finished = sum(1 for i in items if i.done)
    body = (
        f"<h1>Checklist: {escape(event.title)}</h1><p>{finished} of {len(items)} done · "
        f'<a href="/events/{event_id}">Back to the event</a></p><table>{"".join(rows)}</table>'
    )
    return _page("Checklist", body)


@router.post("/events/{event_id}/checklist/{item_id}/assign", response_model=None)
def assign(
    event_id: uuid.UUID,
    item_id: uuid.UUID,
    request: Request,
    caller: CallerDep,
    owner: Annotated[str, Form()] = "",
    due: Annotated[str, Form()] = "",
) -> RedirectResponse:
    _same_origin(request)
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        if profile.role != "lead":
            raise HTTPException(status_code=403, detail="only the lead assigns items")
        owner_id = None
        if owner:
            try:
                owner_id = uuid.UUID(owner)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="not a team member") from exc
            # Read through row-level security, so someone in another chapter is not found.
            if not connection.execute(
                sa.text("SELECT 1 FROM profiles WHERE user_id = :u AND deleted_at IS NULL"),
                {"u": owner_id},
            ).first():
                raise HTTPException(status_code=422, detail="not a team member")
        current = connection.execute(
            sa.text(
                "SELECT due_at, offset_days FROM checklist_items WHERE id = :i AND event_id = :e"
            ),
            {"i": item_id, "e": event_id},
        ).one_or_none()
        if current is None:
            raise HTTPException(status_code=404, detail="no such item")
        zone = _chapter_zone(connection, profile.chapter_id)
        due_at, offset = current.due_at, current.offset_days
        existing = f"{current.due_at.astimezone(zone):%Y-%m-%d}" if current.due_at else ""
        if due != existing:  # a date typed by hand stops following the event
            if due:
                try:
                    day = date.fromisoformat(due)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail="not a date") from exc
                clock = current.due_at.astimezone(zone).time() if current.due_at else time(9, 0)
                due_at = combine_local(day, clock.replace(tzinfo=None), zone.key)
            else:
                due_at = None
            offset = None
        connection.execute(
            sa.text(
                "UPDATE checklist_items SET owner_id = :o, due_at = :d, offset_days = :f, "
                "updated_at = now() WHERE id = :i"
            ),
            {"o": owner_id, "d": due_at, "f": offset, "i": item_id},
        )
    return RedirectResponse(f"/events/{event_id}/checklist", status_code=303)
