"""Registrations, event-day check-in, wrap-up feedback and the event report.

Everything here is lead-only except the public feedback form, which holds no identity:
it is reached by an unguessable link and stores a score and a scrubbed comment, nothing
that says who wrote it.
"""

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from html import escape
from typing import Annotated
from urllib.parse import quote

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from observability.redaction import scrub_text
from routes.auth import Caller, caller_from
from routes.db import as_lead, engine
from routes.events import _page, _same_origin
from workflow import audience

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]
_MAX_UPLOAD = 512 * 1024
_RESULT_TEXT = {
    "registered": "Checked in.",
    "walk_in": "Checked in as a walk-in (not on the registration list).",
    "already": "Already checked in.",
    "invalid": "That does not look like an email address.",
}


def _event(connection: sa.Connection, chapter_id: uuid.UUID, event_id: uuid.UUID) -> sa.Row:
    row = connection.execute(
        sa.text(
            "SELECT id, title, starts_at, expected_audience, budget_amount, actual_spend, "
            "feedback_token FROM events WHERE id = :e AND chapter_id = :c"
        ),
        {"e": event_id, "c": chapter_id},
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="no such event")
    return row


def _breakdown(title: str, counts: dict[str, int]) -> str:
    if not counts:
        return ""
    rows = "".join(f"<tr><td>{escape(k)}</td><td>{n}</td></tr>" for k, n in counts.items())
    return f"<h3>{escape(title)}</h3><table>{rows}</table>"


@router.get("/events/{event_id}/registrations", response_class=HTMLResponse)
def registrations_page(event_id: uuid.UUID, caller: CallerDep, message: str = "") -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        event = _event(connection, profile.chapter_id, event_id)
        stats = audience.turnout(connection, profile.chapter_id, event_id)
    nudge = audience.lagging(stats.registered, event.expected_audience, event.starts_at)
    notes = f'<div class="errors">{escape(nudge)}</div>' if nudge else ""
    notice = f"<p><strong>{escape(message)}</strong></p>" if message else ""
    body = f"""<h1>Registrations</h1><p>For {escape(event.title)}. {stats.registered} registered
{f" of {event.expected_audience} hoped for" if event.expected_audience else ""}.</p>{notice}{notes}
{_breakdown("By department", stats.by_department)}{_breakdown("By year", stats.by_year)}
<h2>Add registrations</h2>
<p>Upload a CSV with an <code>email</code> column and, if you have them, <code>department</code>
and <code>year</code>. Emails are kept for the lead only.</p>
<form method="post" action="/events/{event_id}/registrations" enctype="multipart/form-data">
<label for="file">CSV file</label><input id="file" name="file" type="file" accept=".csv,text/csv">
<button type="submit">Import</button></form>
<p><a href="/events/{event_id}">Back to the event</a></p>"""
    return _page("Registrations", body)


@router.post("/events/{event_id}/registrations", response_model=None)
async def registrations_import(
    event_id: uuid.UUID, request: Request, caller: CallerDep, file: UploadFile | None = None
) -> RedirectResponse | HTMLResponse:
    _same_origin(request)
    raw = await file.read(_MAX_UPLOAD + 1) if file else b""
    if not raw or len(raw) > _MAX_UPLOAD:
        return _page("Registrations", '<div class="errors">Choose a CSV under 512 KB.</div>', 422)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _page("Registrations", '<div class="errors">The file must be UTF-8.</div>', 422)
    with as_lead(caller) as (connection, profile):
        _event(connection, profile.chapter_id, event_id)
        try:
            result = audience.import_registrations(connection, profile.chapter_id, event_id, text)
        except ValueError as exc:
            return _page("Registrations", f'<div class="errors">{escape(str(exc))}</div>', 422)
    note = f"Added {result.added}, already registered {result.already_registered}"
    if result.skipped:
        note += f", skipped rows {', '.join(map(str, result.skipped[:20]))}"
    return RedirectResponse(
        f"/events/{event_id}/registrations?message={quote(note)}", status_code=303
    )


@router.get("/events/{event_id}/attendance", response_class=HTMLResponse)
def attendance_page(event_id: uuid.UUID, caller: CallerDep, message: str = "") -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        event = _event(connection, profile.chapter_id, event_id)
        stats = audience.turnout(connection, profile.chapter_id, event_id)
    notice = f"<p><strong>{escape(message)}</strong></p>" if message else ""
    body = f"""<h1>Check-in</h1><p>For {escape(event.title)}.</p>{notice}
<p>{stats.attended} here ({stats.walk_ins} walk-ins) of {stats.registered} registered
- show-up {stats.show_up_rate:.0%}.</p>
<form method="post" action="/events/{event_id}/attendance">
<label for="email">Student email</label>
<input id="email" name="email" type="email" required autofocus autocomplete="off">
<button type="submit">Check in</button></form>
<p><a href="/events/{event_id}/report">Event report</a> ·
<a href="/events/{event_id}">Back to the event</a></p>"""
    return _page("Check-in", body)


@router.post("/events/{event_id}/attendance", response_model=None)
def attendance_check_in(
    event_id: uuid.UUID, request: Request, caller: CallerDep, email: Annotated[str, Form()] = ""
) -> RedirectResponse:
    _same_origin(request)
    with as_lead(caller) as (connection, profile):
        _event(connection, profile.chapter_id, event_id)
        outcome = audience.check_in(
            connection, profile.chapter_id, event_id, email, datetime.now(UTC)
        )
    return RedirectResponse(
        f"/events/{event_id}/attendance?message={quote(_RESULT_TEXT[outcome])}", status_code=303
    )


# --- feedback (public form, anonymous) -------------------------------------------------

_RATINGS = (("content", "The content"), ("pace", "The pace"), ("overall", "Overall"))
_FORM_STYLE = "body{font:16px system-ui;max-width:32rem;margin:2rem auto;padding:0 1rem}"


def _feedback_event(token: str) -> sa.Row:
    with engine().connect() as connection:
        row = connection.execute(
            sa.text("SELECT id, chapter_id, title FROM events WHERE feedback_token = :t"),
            {"t": token},
        ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="this feedback link is not valid")
    return row


@router.get("/feedback/{token}", response_class=HTMLResponse)
def feedback_form(token: str) -> HTMLResponse:
    event = _feedback_event(token)
    rows = "".join(
        f"<fieldset><legend>{label}</legend>"
        + " ".join(
            f'<label><input type="radio" name="{key}" value="{n}" required> {n}</label>'
            for n in range(1, 6)
        )
        + "</fieldset>"
        for key, label in _RATINGS
    )
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Feedback</title>
<style>{_FORM_STYLE}</style></head><body><h1>How was {escape(event.title)}?</h1>
<p>1 is poor, 5 is excellent. This is anonymous.</p>
<form method="post" action="/feedback/{escape(token)}">{rows}
<label for="comments">Anything else? (please leave names out)</label>
<textarea id="comments" name="comments" rows="4" maxlength="1000"></textarea>
<button type="submit">Send</button></form></body></html>""")


@router.post("/feedback/{token}", response_class=HTMLResponse)
async def feedback_submit(token: str, request: Request) -> HTMLResponse:
    event = _feedback_event(token)
    form = await request.form()
    scores: dict[str, int] = {}
    for key, _ in _RATINGS:
        try:
            value = int(str(form.get(key, "")))
        except ValueError:
            raise HTTPException(status_code=422, detail="please rate every question") from None
        if not 1 <= value <= 5:
            raise HTTPException(status_code=422, detail="ratings are from 1 to 5")
        scores[key] = value
    # Comments are scrubbed before storing, so nothing indexed later carries contact details.
    comments = scrub_text(str(form.get("comments", ""))[:1000]).strip() or None
    with engine().begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO feedback_responses (chapter_id, event_id, scores, comments) "
                "VALUES (:c, :e, CAST(:s AS jsonb), :m)"
            ),
            {
                "c": event.chapter_id,
                "e": event.id,
                "s": json.dumps(scores),
                "m": comments,
            },
        )
    return HTMLResponse(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Thank you</title>'
        f"<style>{_FORM_STYLE}</style></head><body><h1>Thank you</h1>"
        "<p>Your feedback was recorded.</p></body></html>"
    )


# --- the event report -------------------------------------------------------------------


def _feedback_summary(connection: sa.Connection, chapter_id: uuid.UUID, event_id: uuid.UUID):
    row = connection.execute(
        sa.text(
            "SELECT count(*) AS n, avg((scores->>'overall')::numeric) AS overall, "
            "avg((scores->>'content')::numeric) AS content, "
            "avg((scores->>'pace')::numeric) AS pace "
            "FROM feedback_responses WHERE event_id = :e AND chapter_id = :c"
        ),
        {"e": event_id, "c": chapter_id},
    ).one()
    comments = (
        connection.execute(
            sa.text(
                "SELECT comments FROM feedback_responses WHERE event_id = :e AND chapter_id = :c "
                "AND comments IS NOT NULL ORDER BY id LIMIT 20"
            ),
            {"e": event_id, "c": chapter_id},
        )
        .scalars()
        .all()
    )
    return row, comments


@router.get("/events/{event_id}/report", response_class=HTMLResponse)
def report(event_id: uuid.UUID, request: Request, caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        event = connection.execute(
            sa.text(
                "SELECT title, event_type::text AS event_type, starts_at, venue_text, online_link, "
                "mentor_text, target_departments, target_years, budget_amount, actual_spend, "
                "feedback_token FROM events WHERE id = :e AND chapter_id = :c"
            ),
            {"e": event_id, "c": profile.chapter_id},
        ).one_or_none()
        if event is None:
            raise HTTPException(status_code=404, detail="no such event")
        stats = audience.turnout(connection, profile.chapter_id, event_id)
        total, returned = audience.retention(connection, profile.chapter_id, event_id)
        summary, comments = _feedback_summary(connection, profile.chapter_id, event_id)
        zone = connection.execute(
            sa.text("SELECT timezone FROM chapters WHERE id = :c"), {"c": profile.chapter_id}
        ).scalar_one()
    from zoneinfo import ZoneInfo

    when = f"{event.starts_at.astimezone(ZoneInfo(zone)):%A, %d %B %Y, %I:%M %p}"
    spend = (
        f"{event.actual_spend:,.2f} of {event.budget_amount:,.2f} planned"
        if event.actual_spend is not None
        else f"not entered yet (planned {event.budget_amount:,.2f})"
    )

    def average(value: Decimal | None) -> str:
        return f"{value:.1f} / 5" if value is not None else "no responses"

    link = f"{request.base_url}feedback/{event.feedback_token}"
    comment_list = "".join(f"<li>{escape(c)}</li>" for c in comments) or "<li>None yet.</li>"
    body = f"""<h1>Event report: {escape(event.title)}</h1>
<p>{escape(event.event_type.replace("_", " ").title())} on {escape(when)} at
{escape(event.venue_text or event.online_link or "")}, led by {escape(event.mentor_text)}.
For {escape(", ".join(event.target_departments))}, year {escape(", ".join(event.target_years))}.</p>
<h2>Turnout</h2><p>{stats.registered} registered, {stats.attended} attended
({stats.walk_ins} walk-ins). Show-up rate {stats.show_up_rate:.0%}.</p>
{_breakdown("Registrations by department", stats.by_department)}
<h2>Retention</h2><p>{returned} of {total} attendees came to a later event.</p>
<h2>Feedback</h2><p>{summary.n} responses. Content {average(summary.content)}, pace
{average(summary.pace)}, overall {average(summary.overall)}.</p><ul>{comment_list}</ul>
<p><small>Feedback link to share: {escape(link)}</small></p>
<h2>Budget</h2><p>Spent {escape(spend)}.</p>
<form method="post" action="/events/{event_id}/spend"><label for="spend">Actual spend (INR)</label>
<input id="spend" name="spend" inputmode="decimal"><button type="submit">Save</button></form>
<p><small>Use your browser's Print, then Save as PDF, for a copy to hand in.</small></p>
<p><a href="/events/{event_id}">Back to the event</a></p>"""
    return _page("Event report", body)


@router.post("/events/{event_id}/spend", response_model=None)
def save_spend(
    event_id: uuid.UUID, request: Request, caller: CallerDep, spend: Annotated[str, Form()] = ""
) -> RedirectResponse | HTMLResponse:
    _same_origin(request)
    try:
        amount = Decimal(spend.replace(",", "").strip())
        if amount < 0 or amount > Decimal("99999999"):
            raise InvalidOperation
    except InvalidOperation:
        return _page("Event report", '<div class="errors">Enter a non-negative amount.</div>', 422)
    with as_lead(caller) as (connection, profile):
        changed = connection.execute(
            sa.text("UPDATE events SET actual_spend = :a WHERE id = :e AND chapter_id = :c"),
            {"a": amount, "e": event_id, "c": profile.chapter_id},
        ).rowcount
    if not changed:
        raise HTTPException(status_code=404, detail="no such event")
    return RedirectResponse(f"/events/{event_id}/report", status_code=303)
