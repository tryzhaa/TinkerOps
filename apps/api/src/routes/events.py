"""The plain event form: create an event, list events, see an event's stages.

Server-rendered HTML with no scripts, so it works on a phone browser and needs
no build step. The rules live elsewhere: validation in `event_form`, access in
the database's row-level security.
"""

import uuid
from html import escape
from typing import Annotated
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from routes.auth import Caller, caller_from
from routes.db import engine, signed_in
from routes.deps import ProviderDep
from routes.event_form import EVENT_TYPES, MODES, parse_brief
from routes.plan_step import attach_plan, attach_plan_safely
from workflow import helper_service
from workflow.create_event import insert_event
from workflow.enums import Stage

router = APIRouter()

CallerDep = Annotated[Caller, Depends(caller_from)]

_FIELDS = (
    "title", "event_type", "mode", "date", "start_time", "end_time", "venue",
    "online_link", "mentor", "departments", "years", "budget", "description",
)  # fmt: skip


def _label(name: str) -> str:
    return name.replace("_", " ").capitalize()


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} - TinkerOps</title>
<style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:40rem;margin:2rem auto;
padding:0 1rem;color:#1a1a1a}}
label{{display:block;margin-top:1rem;font-weight:600}} small{{font-weight:400;color:#555}}
input,select,textarea{{width:100%;padding:.5rem;font:inherit;box-sizing:border-box}}
button{{margin-top:1.5rem;padding:.6rem 1.2rem;font:inherit}}
.errors{{background:#fdecea;border:1px solid #c62828;padding:.5rem 1rem;margin:1rem 0}}
ol.stages{{padding-left:1.5rem}} ol.stages li.current{{font-weight:700}}
ol.stages li.done{{color:#2e7d32}} table{{border-collapse:collapse;width:100%}}
td,th{{text-align:left;padding:.4rem;border-bottom:1px solid #ddd}}
</style></head><body>
<nav><a href="/events">Events</a> · <a href="/events/command">Describe an event</a> ·
<a href="/events/ideas">Ideas</a> · <a href="/events/new">New event (form)</a> ·
<a href="/inbox">Inbox</a> · <a href="/me">My checklist</a> ·
<a href="/me/assignments">My roles</a> · <a href="/metrics">Usage</a> ·
<a href="/logout">Sign out</a></nav>
{body}</body></html>"""
    return HTMLResponse(html, status_code=status)


def _field(
    name: str, label: str, values: dict[str, str], kind: str = "text", hint: str = ""
) -> str:
    hint_html = f" <small>{escape(hint)}</small>" if hint else ""
    return (
        f'<label for="{name}">{escape(label)}{hint_html}</label>'
        f'<input id="{name}" name="{name}" type="{kind}" value="{escape(values.get(name, ""))}">'
    )


def _select(name: str, label: str, options: tuple[str, ...], values: dict[str, str]) -> str:
    chosen = values.get(name, "")
    items = "".join(
        f'<option value="{o}"{" selected" if o == chosen else ""}>{escape(_label(o))}</option>'
        for o in options
    )
    return (
        f'<label for="{name}">{escape(label)}</label>'
        f'<select id="{name}" name="{name}"><option value="">Choose…</option>{items}</select>'
    )


def _form(
    values: dict[str, str],
    problems: list[str],
    status: int = 200,
    *,
    action: str = "/events",
    heading: str = "New event",
    submit: str = "Create event",
    hidden: str = "",
    notice: str = "",
) -> HTMLResponse:
    errors = ""
    if problems:
        items = "".join(f"<li>{escape(p)}</li>" for p in problems)
        errors = f'<div class="errors" role="alert"><ul>{items}</ul></div>'
    body = f"""<h1>{escape(heading)}</h1>{notice}{errors}
<form method="post" action="{action}">{hidden}
{_field("title", "Title", values)}
{_select("event_type", "Type", EVENT_TYPES, values)}
{_select("mode", "Offline or online", MODES, values)}
{_field("date", "Date", values, "date")}
{_field("start_time", "Starts", values, "time")}
{_field("end_time", "Ends", values, "time", "optional")}
{_field("venue", "Venue", values, hint="offline events")}
{_field("online_link", "Meeting link", values, "url", "online events")}
{_field("mentor", "Mentor", values)}
{_field("departments", "Target departments", values, hint="comma separated, e.g. CSE, ECE")}
{_field("years", "Target years", values, hint="comma separated, e.g. 1, 2")}
{_field("budget", "Budget (INR)", values, "number", "0 if none")}
<label for="description">Description <small>optional</small></label>
<textarea id="description" name="description" rows="4">
{escape(values.get("description", ""))}</textarea>
{_dry_run_box(values)}
<button type="submit">{escape(submit)}</button>
</form>"""
    return _page(heading, body, status)


def _chapter_zone(connection: sa.Connection, chapter_id: uuid.UUID) -> ZoneInfo:
    name = connection.execute(
        sa.text("SELECT timezone FROM chapters WHERE id = :c"), {"c": chapter_id}
    ).scalar_one()
    return ZoneInfo(name)


def _dry_run_box(values: dict[str, str]) -> str:
    checked = " checked" if values.get("dry_run") else ""
    return (
        f'<label><input type="checkbox" name="dry_run" value="1"{checked}> '
        "Rehearsal (dry run): no real AI call, nothing sent or published</label>"
    )


_HELPER_TEXT = {
    "online": "The helper is online and will pick this up.",
    "offline": "The helper is offline. Open it on your laptop to continue.",
    "never_seen": "The helper has not connected yet. Start it on your laptop to continue.",
    "needs_update": "The helper needs updating before it can take jobs.",
}


def _helper_notice(helper: helper_service.HelperState | None, waiting: int) -> str:
    if helper is None or not waiting:
        return ""
    text = _HELPER_TEXT[helper.state]
    if helper.waiting_too_long:
        text += " A job has been waiting more than 15 minutes."
    return f'<p class="notice">Waiting for the helper ({waiting}). {escape(text)}</p>'


def _same_origin(request: Request) -> None:
    """A signed-in browser must not be tricked into posting from another site."""
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(status_code=403, detail="cross-site form post refused")


@router.get("/events/new", response_class=HTMLResponse)
def new_event(_: CallerDep) -> HTMLResponse:
    return _form({}, [])


@router.post("/events", response_model=None)
def create_event(
    request: Request,
    caller: CallerDep,
    provider: ProviderDep,
    title: Annotated[str, Form()] = "",
    event_type: Annotated[str, Form()] = "",
    mode: Annotated[str, Form()] = "",
    date: Annotated[str, Form()] = "",
    start_time: Annotated[str, Form()] = "",
    end_time: Annotated[str, Form()] = "",
    venue: Annotated[str, Form()] = "",
    online_link: Annotated[str, Form()] = "",
    mentor: Annotated[str, Form()] = "",
    departments: Annotated[str, Form()] = "",
    years: Annotated[str, Form()] = "",
    budget: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    dry_run: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    _same_origin(request)
    values = {k: v for k, v in locals().items() if k in _FIELDS}
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        timezone = connection.execute(
            sa.text("SELECT timezone FROM chapters WHERE id = :c"), {"c": profile.chapter_id}
        ).scalar_one()
        brief, problems = parse_brief(values, timezone)
        if brief is None:
            return _form(values, problems, status=422)
        event_id = insert_event(connection, profile.chapter_id, brief, is_dry_run=bool(dry_run))
    # A rehearsal burns no free-tier quota: its plan comes from the rule, not the model.
    attach_plan_safely(
        caller, event_id, brief.mode, brief.event_type, None if dry_run else provider
    )
    return RedirectResponse(f"/events/{event_id}", status_code=303)


@router.get("/events", response_class=HTMLResponse)
def list_events(caller: CallerDep) -> HTMLResponse:
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        zone = _chapter_zone(connection, profile.chapter_id)
        rows = connection.execute(
            sa.text(
                "SELECT id, title, starts_at, mode::text AS mode, stage FROM events "
                "ORDER BY starts_at DESC LIMIT 100"
            )
        ).all()
    if not rows:
        return _page(
            "Events", '<h1>Events</h1><p>No events yet. <a href="/events/new">Create one.</a></p>'
        )
    lines = "".join(
        f'<tr><td><a href="/events/{r.id}">{escape(r.title)}</a></td>'
        f"<td>{r.starts_at.astimezone(zone):%d %b %Y}</td><td>{escape(r.mode)}</td>"
        f"<td>{escape(_label(Stage(r.stage).name))}</td></tr>"
        for r in rows
    )
    head = "<tr><th>Title</th><th>Date</th><th>Mode</th><th>Stage</th></tr>"
    body = f"<h1>Events</h1><table>{head}{lines}</table>"
    return _page("Events", body)


def _plan_status(event_id: uuid.UUID, plan: sa.Row | None, is_lead: bool) -> str:
    create = (
        f'<form method="post" action="/events/{event_id}/plan">'
        '<button type="submit">Create plan</button></form>'
        if is_lead
        else ""
    )
    if plan is None:
        return f"<p>No plan yet. Nothing runs until a plan is approved.</p>{create}"
    who = "proposed by the planner" if plan.source == "agent" else "generated by rule"
    if plan.stale or plan.status in ("rejected", "changes_requested", "voided"):
        return f"<p>The plan is out of date.</p>{create}"
    if plan.status == "approved":
        return f"<p>Plan approved ({who}).</p>"
    link = f'<a href="/approvals/{plan.approval_id}">Review the plan</a>' if is_lead else ""
    return f"<p>The plan ({who}) is waiting for approval. {link}</p>"


@router.post("/events/{event_id}/plan", response_model=None)
def create_plan(
    event_id: uuid.UUID, request: Request, caller: CallerDep, provider: ProviderDep
) -> RedirectResponse:
    _same_origin(request)
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        if profile.role != "lead":
            raise HTTPException(status_code=403, detail="only the lead creates a plan")
        event = connection.execute(
            sa.text(
                "SELECT mode::text AS mode, event_type::text AS event_type FROM events "
                "WHERE id = :e"
            ),
            {"e": event_id},
        ).one_or_none()
    if event is None:
        raise HTTPException(status_code=404, detail="no such event")
    attach_plan(caller, event_id, event.mode, event.event_type, provider)
    return RedirectResponse(f"/events/{event_id}", status_code=303)


@router.get("/events/{event_id}", response_class=HTMLResponse)
def show_event(event_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        zone = _chapter_zone(connection, profile.chapter_id)
        event = connection.execute(
            sa.text("SELECT * FROM events WHERE id = :id"), {"id": event_id}
        ).one_or_none()
        plan = connection.execute(
            sa.text(
                "SELECT (a.stale OR a.brief_version < e.brief_version) AS stale, "
                "a.source::text AS source, p.id AS approval_id, p.status::text AS status "
                "FROM artifacts a JOIN events e ON e.id = a.event_id "
                "LEFT JOIN approvals p ON p.artifact_id = a.id "
                "WHERE a.event_id = :id AND a.kind = 'plan' ORDER BY a.version DESC LIMIT 1"
            ),
            {"id": event_id},
        ).one_or_none()
        tasks = connection.execute(
            sa.text(
                "SELECT stage, name, status::text AS status FROM tasks WHERE event_id = :id "
                "ORDER BY stage, created_at, name"
            ),
            {"id": event_id},
        ).all()
        done = connection.execute(
            sa.text(
                "SELECT count(*) FILTER (WHERE done) AS done, count(*) AS total "
                "FROM checklist_items WHERE event_id = :id"
            ),
            {"id": event_id},
        ).one()
        waiting = (
            connection.execute(
                sa.text(
                    "SELECT count(*) FROM tasks WHERE event_id = :id "
                    "AND status = 'blocked_on_helper'"
                ),
                {"id": event_id},
            ).scalar_one()
            if profile.role == "lead"
            else 0
        )
        helper = helper_service.status(connection, profile.chapter_id) if waiting else None
    if event is None:
        raise HTTPException(status_code=404, detail="no such event")
    checklist_link = (
        f'<a href="/events/{event.id}/checklist">Checklist</a>: {done.done} of {done.total} done'
        if profile.role == "lead"
        else ""
    )
    edit_link = (
        f' · <a href="/events/{event.id}/edit">Edit brief</a>' if profile.role == "lead" else ""
    )
    if profile.role == "lead":
        edit_link += (
            f' · <a href="/events/{event.id}/team">Team</a>'
            f' · <a href="/events/{event.id}/publish">Publish</a>'
            f' · <a href="/events/{event.id}/registrations">Registrations</a>'
            f' · <a href="/events/{event.id}/attendance">Check-in</a>'
            f' · <a href="/events/{event.id}/report">Report</a>'
        )
    if profile.role == "lead" and any(t.name.lower().startswith("portal") for t in tasks):
        edit_link += f' · <a href="/events/{event.id}/portal">Register by hand</a>'
    helper_html = _helper_notice(helper, waiting)
    plan_html = _plan_status(event.id, plan, profile.role == "lead")
    tasks_html = (
        "<h2>Tasks</h2><table><tr><th>Task</th><th>Status</th></tr>"
        + "".join(
            f"<tr><td>{escape(t.name)}</td><td>{escape(t.status.replace('_', ' '))}</td></tr>"
            for t in tasks
        )
        + "</table>"
        if tasks
        else ""
    )
    stages = "".join(
        f'<li class="{"current" if s == event.stage else "done" if s < event.stage else ""}">'
        f"{escape(_label(s.name))}{' (current)' if s == event.stage else ''}</li>"
        for s in Stage
    )
    when = f"{event.starts_at.astimezone(zone):%A %d %B %Y, %H:%M}"
    where = event.venue_text if event.mode == "offline" else event.online_link
    body = f"""<h1>{escape(event.title)}</h1>
<p>{escape(_label(str(event.event_type)))} · {escape(str(event.mode))} · {escape(where or "")}<br>
{when} ({zone.key}) · mentor {escape(event.mentor_text or "")}<br>
For {escape(", ".join(event.target_departments))}, year {escape(", ".join(event.target_years))}
· budget {event.budget_amount}<br>
Brief version {event.brief_version}{edit_link}<br>
{checklist_link}</p>
{helper_html}<h2>Plan</h2>{plan_html}
<h2>Stages</h2><ol class="stages" start="0">{stages}</ol>{tasks_html}"""
    return _page(event.title, body)
