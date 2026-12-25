"""Edit a brief, with the confirmation that names exactly what will be undone.

Lead only. Whether core may edit is [Open] in docs/ui-ux.md, and until it is
decided the safe answer is no: a non-approver could not see the approvals they
were voiding.
"""

import uuid
from html import escape
from typing import Annotated
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from routes.auth import Caller, caller_from
from routes.db import engine, signed_in
from routes.event_form import parse_brief
from routes.events import _chapter_zone, _form, _page, _same_origin
from workflow import brief_edit
from workflow.staleness import Impact

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]

FIELDS = (
    "title", "event_type", "mode", "date", "start_time", "end_time", "venue",
    "online_link", "mentor", "departments", "years", "budget", "description",
)  # fmt: skip


def _values(current: dict, zone: ZoneInfo) -> dict[str, str]:
    start = current["starts_at"].astimezone(zone)
    end = current["ends_at"].astimezone(zone) if current["ends_at"] else None
    return {
        "title": current["title"],
        "event_type": current["event_type"],
        "mode": current["mode"],
        "date": f"{start:%Y-%m-%d}",
        "start_time": f"{start:%H:%M}",
        "end_time": f"{end:%H:%M}" if end else "",
        "venue": current["venue_text"] or "",
        "online_link": current["online_link"] or "",
        "mentor": current["mentor_text"] or "",
        "departments": ", ".join(current["target_departments"]),
        "years": ", ".join(current["target_years"]),
        "budget": str(current["budget_amount"]),
        "description": current["description"] or "",
    }


def _require_lead(profile: sa.Row) -> None:
    if profile.role != "lead":
        raise HTTPException(status_code=403, detail="only the lead can edit the brief")


def _hidden(values: dict[str, str], version: int, confirm: bool = False) -> str:
    items = {**values, "expected_version": str(version), **({"confirm": "1"} if confirm else {})}
    return "".join(
        f'<input type="hidden" name="{k}" value="{escape(v)}">' for k, v in items.items()
    )


def _bullets(label: str, count: int, names: tuple[str, ...]) -> str:
    return f"<li><strong>{label} {count}</strong>: {escape(', '.join(names))}</li>"


def _confirmation(
    event_id: uuid.UUID, changed: list[str], impact: Impact, values: dict[str, str], version: int
) -> HTMLResponse:
    what = ", ".join(brief_edit.LABELS[f] for f in changed)
    lines = []
    if impact.voided:
        lines.append(_bullets("void approvals:", len(impact.voided), impact.voided))
    if impact.reopened:
        lines.append(_bullets("reopen tasks:", len(impact.reopened), impact.reopened))
    stale_only = len(impact.artifact_ids) - len(impact.voided)
    if stale_only > 0:
        lines.append(f"<li><strong>mark {stale_only} unapproved draft(s) stale</strong></li>")
    if impact.in_flight:
        lines.append(
            _bullets("let run with the old details:", len(impact.in_flight), impact.in_flight)
        )
    if impact.published:
        lines.append(
            f'<li class="errors"><strong>{len(impact.published)} already published and cannot be '
            f"recalled</strong>: {escape(', '.join(impact.published))}</li>"
        )
    body = f"""<h1>Change {escape(what)}?</h1>
<p>Saving this will:</p><ul>{"".join(lines)}</ul>
<form method="post" action="/events/{event_id}/edit">{_hidden(values, version, True)}
<a href="/events/{event_id}">Cancel</a>
<button type="submit">Change anyway</button></form>"""
    return _page("Confirm change", body)


@router.get("/events/{event_id}/edit", response_class=HTMLResponse)
def edit_form(event_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        _require_lead(profile)
        zone = _chapter_zone(connection, profile.chapter_id)
        current = brief_edit.current_brief(connection, event_id, profile.chapter_id)
    if not current:
        raise HTTPException(status_code=404, detail="no such event")
    return _form(
        _values(current, zone),
        [],
        action=f"/events/{event_id}/edit",
        heading="Edit brief",
        submit="Save changes",
        hidden=_hidden({}, current["brief_version"]),
    )


@router.post("/events/{event_id}/edit", response_model=None)
async def save_edit(
    event_id: uuid.UUID, request: Request, caller: CallerDep
) -> HTMLResponse | RedirectResponse:
    _same_origin(request)
    form = await request.form()
    values = {k: str(form.get(k, "")) for k in FIELDS}
    confirmed = form.get("confirm") == "1"
    try:
        expected = int(str(form.get("expected_version", "")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="missing brief version") from exc

    with engine().begin() as connection, signed_in(connection, caller) as profile:
        _require_lead(profile)
        zone = _chapter_zone(connection, profile.chapter_id)
        current = brief_edit.current_brief(connection, event_id, profile.chapter_id)
        if not current:
            raise HTTPException(status_code=404, detail="no such event")
        if current["brief_version"] != expected:
            raise HTTPException(
                status_code=409,
                detail="the brief changed since you opened it: reload and try again",
            )
        brief, problems = parse_brief(values, zone.key, keep_start=current["starts_at"])
        action = f"/events/{event_id}/edit"
        if brief is None:
            return _form(
                values, problems, 422, action=action, heading="Edit brief",
                submit="Save changes", hidden=_hidden({}, expected),
            )  # fmt: skip
        changed = brief_edit.changed_fields(current, brief)
        if not changed:
            return RedirectResponse(f"/events/{event_id}", status_code=303)

        # Reads above ran as the caller; the writes below are the state machine's.
        connection.execute(sa.text("RESET ROLE"))
        impact = brief_edit.preview(connection, event_id, profile.chapter_id, changed)
        if not impact.is_empty and not confirmed:
            return _confirmation(event_id, changed, impact, values, expected)
        brief_edit.apply_edit(
            connection, event_id, profile.chapter_id, profile.user_id, brief, expected
        )
    return RedirectResponse(f"/events/{event_id}", status_code=303)
