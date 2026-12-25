"""The approval inbox and the review screen (docs/ui-ux.md, The approval loop).

Edit and redraft are separate screens on purpose: they produce versions with
different authors (the lead versus the agent), and that distinction feeds the
approval-rate metric. Reject is available but visually secondary, because a
redraft is almost always what is wanted.
"""

import uuid
from html import escape
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.engine import Connection

from common.constants import ArtifactKind
from routes.auth import Caller, caller_from
from routes.db import as_lead
from routes.events import _label, _page, _same_origin
from workflow import approvals
from workflow.approvals import ApprovalError
from workflow.constraints import TEXT_KINDS, check_text

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]

_STATUS = {"not_found": 404, "not_pending": 409, "stale": 409, "fails_checks": 409}


def _author(created_by: str) -> str:
    return "agent" if created_by == "agent" else "lead"


def _stale_badge() -> str:
    return ' <strong class="errors">STALE</strong>'


@router.get("/inbox", response_class=HTMLResponse)
def inbox(caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        rows = connection.execute(
            sa.text(
                "SELECT p.id, e.title, a.kind::text AS kind, a.version, a.created_by, "
                "(a.stale OR a.brief_version < e.brief_version) AS stale "
                "FROM approvals p JOIN artifacts a ON a.id = p.artifact_id "
                "JOIN events e ON e.id = a.event_id "
                "WHERE p.status = 'pending' AND p.chapter_id = :c ORDER BY p.created_at"
            ),
            {"c": profile.chapter_id},
        ).all()
    if not rows:
        return _page("Inbox", "<h1>Inbox</h1><p>Nothing is waiting for you.</p>")
    lines = "".join(
        f'<tr><td><a href="/approvals/{r.id}">{escape(_label(r.kind))}</a>'
        f"{_stale_badge() if r.stale else ''}</td><td>{escape(r.title)}</td>"
        f"<td>v{r.version} by {_author(r.created_by)}</td></tr>"
        for r in rows
    )
    head = "<tr><th>Draft</th><th>Event</th><th>Version</th></tr>"
    return _page("Inbox", f"<h1>Inbox</h1><table>{head}{lines}</table>")


def _history(connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, kind: str) -> str:
    rows = connection.execute(
        sa.text(
            "SELECT a.version, a.created_by, a.source::text AS source, a.stale, "
            "coalesce(p.status::text, 'none') AS decision, p.note "
            "FROM artifacts a LEFT JOIN approvals p ON p.artifact_id = a.id "
            "WHERE a.event_id = :e AND a.kind = CAST(:k AS artifact_kind) AND a.chapter_id = :c "
            "ORDER BY a.version DESC"
        ),
        {"e": event_id, "k": kind, "c": chapter_id},
    )
    items = "".join(
        f"<tr><td>v{r.version}</td><td>{_author(r.created_by)}</td>"
        f"<td>{escape(r.decision.replace('_', ' '))}{' (stale)' if r.stale else ''}</td>"
        f"<td>{escape(r.note or '')}</td></tr>"
        for r in rows
    )
    head = "<tr><th>Version</th><th>By</th><th>Decision</th><th>Note</th></tr>"
    return f"<h2>History</h2><table>{head}{items}</table>"


def _review(
    connection: Connection,
    chapter_id: uuid.UUID,
    approval_id: uuid.UUID,
    message: str | None = None,
    status: int = 200,
) -> HTMLResponse:
    row = connection.execute(
        sa.text(
            "SELECT p.status::text AS decision, a.id AS artifact_id, a.event_id, "
            "a.kind::text AS kind, a.version, a.content, a.created_by, e.title, "
            "(a.stale OR a.brief_version < e.brief_version) AS stale "
            "FROM approvals p JOIN artifacts a ON a.id = p.artifact_id "
            "JOIN events e ON e.id = a.event_id WHERE p.id = :p AND p.chapter_id = :c"
        ),
        {"p": approval_id, "c": chapter_id},
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="no such approval")
    kind = ArtifactKind(row.kind)
    text = str(row.content.get("text", "")) if row.kind in {k.value for k in TEXT_KINDS} else ""
    shown = (
        f"<pre>{escape(text)}</pre>"
        if kind in TEXT_KINDS
        else f"<pre>{escape(str(row.content))}</pre>"
    )
    notes = []
    if message:
        notes.append(f'<div class="errors" role="alert">{escape(message)}</div>')
    if row.stale:
        notes.append(
            '<div class="errors">This draft was built from an older version of the brief. '
            "It cannot be approved; it needs to be redrafted.</div>"
        )
    problems = check_text(kind, text) if kind in TEXT_KINDS else []
    if problems and row.decision == "pending":
        notes.append(f'<div class="errors">Fails checks: {escape(" ".join(problems))}</div>')
    pid = approval_id
    actions = ""
    if row.decision == "pending":
        can_approve = not row.stale and not problems
        edit = f'<a href="/approvals/{pid}/edit">Edit myself</a> · ' if kind in TEXT_KINDS else ""
        actions = f"""<form method="post" action="/approvals/{pid}/approve">
<button type="submit"{"" if can_approve else " disabled"}>Approve</button></form>
<p>{edit}<a href="/approvals/{pid}/redraft">Request a redraft</a></p>
<details><summary>Reject</summary>
<form method="post" action="/approvals/{pid}/reject">
<label for="reason">Why <small>this fails the task</small></label>
<input id="reason" name="reason"><button type="submit">Reject</button></form></details>"""
    else:
        actions = f"<p>Decision: <strong>{escape(row.decision.replace('_', ' '))}</strong></p>"
    badge = _stale_badge() if row.stale else ""
    event_link = f'<a href="/events/{row.event_id}">{escape(row.title)}</a>'
    body = f"""<h1>{escape(_label(row.kind))} v{row.version}{badge}</h1>
<p>For {event_link} · by {_author(row.created_by)}</p>
{"".join(notes)}{shown}{actions}
{_history(connection, chapter_id, row.event_id, row.kind)}"""
    return _page("Review", body, status)


def _fail(connection: Connection, chapter_id: uuid.UUID, pid: uuid.UUID, exc: ApprovalError):
    return _review(connection, chapter_id, pid, exc.detail, _STATUS.get(exc.code, 422))


@router.get("/approvals/{approval_id}", response_class=HTMLResponse)
def review(approval_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        return _review(connection, profile.chapter_id, approval_id)


@router.post("/approvals/{approval_id}/approve", response_model=None)
def approve(
    approval_id: uuid.UUID, request: Request, caller: CallerDep
) -> HTMLResponse | RedirectResponse:
    _same_origin(request)
    with as_lead(caller) as (connection, profile):
        try:
            approvals.approve(connection, profile.chapter_id, approval_id, profile.user_id)
        except ApprovalError as exc:
            return _fail(connection, profile.chapter_id, approval_id, exc)
    return RedirectResponse("/inbox", status_code=303)


@router.post("/approvals/{approval_id}/reject", response_model=None)
def reject(
    approval_id: uuid.UUID, request: Request, caller: CallerDep, reason: Annotated[str, Form()] = ""
) -> HTMLResponse | RedirectResponse:
    _same_origin(request)
    with as_lead(caller) as (connection, profile):
        try:
            approvals.reject(connection, profile.chapter_id, approval_id, profile.user_id, reason)
        except ApprovalError as exc:
            return _fail(connection, profile.chapter_id, approval_id, exc)
    return RedirectResponse("/inbox", status_code=303)


def _text_screen(
    approval_id: uuid.UUID,
    action: str,
    heading: str,
    label: str,
    submit: str,
    value: str = "",
    message: str | None = None,
    status: int = 200,
) -> HTMLResponse:
    error = f'<div class="errors" role="alert">{escape(message)}</div>' if message else ""
    body = f"""<h1>{escape(heading)}</h1>{error}
<form method="post" action="/approvals/{approval_id}/{action}">
<label for="text">{escape(label)}</label>
<textarea id="text" name="text" rows="8">\n{escape(value)}</textarea>
<button type="submit">{escape(submit)}</button>
<a href="/approvals/{approval_id}">Cancel</a></form>"""
    return _page(heading, body, status)


@router.get("/approvals/{approval_id}/edit", response_class=HTMLResponse)
def edit_screen(approval_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        pending = _load(connection, profile.chapter_id, approval_id)
        if pending.kind not in TEXT_KINDS:
            raise HTTPException(status_code=409, detail="only text drafts can be edited by hand")
        return _text_screen(
            approval_id, "edit", "Edit this draft yourself", "Your version",
            "Save as a new version", approvals.text_of(pending.content),
        )  # fmt: skip


@router.post("/approvals/{approval_id}/edit", response_model=None)
def edit_save(
    approval_id: uuid.UUID, request: Request, caller: CallerDep, text: Annotated[str, Form()] = ""
) -> HTMLResponse | RedirectResponse:
    _same_origin(request)
    with as_lead(caller) as (connection, profile):
        try:
            _, new_approval = approvals.lead_edit(
                connection, profile.chapter_id, approval_id, profile.user_id, text
            )
        except ApprovalError as exc:
            return _text_screen(
                approval_id, "edit", "Edit this draft yourself", "Your version",
                "Save as a new version", text, exc.detail, _STATUS.get(exc.code, 422),
            )  # fmt: skip
    return RedirectResponse(f"/approvals/{new_approval}", status_code=303)


@router.get("/approvals/{approval_id}/redraft", response_class=HTMLResponse)
def redraft_screen(approval_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        _load(connection, profile.chapter_id, approval_id)
        return _text_screen(
            approval_id, "redraft", "Request a redraft", "What should change?", "Ask for a redraft"
        )


@router.post("/approvals/{approval_id}/redraft", response_model=None)
def redraft_save(
    approval_id: uuid.UUID, request: Request, caller: CallerDep, text: Annotated[str, Form()] = ""
) -> HTMLResponse | RedirectResponse:
    _same_origin(request)
    with as_lead(caller) as (connection, profile):
        try:
            approvals.request_redraft(
                connection, profile.chapter_id, approval_id, profile.user_id, text
            )
        except ApprovalError as exc:
            return _text_screen(
                approval_id, "redraft", "Request a redraft", "What should change?",
                "Ask for a redraft", text, exc.detail, _STATUS.get(exc.code, 422),
            )  # fmt: skip
    return RedirectResponse("/inbox", status_code=303)


def _load(connection: Connection, chapter_id: uuid.UUID, approval_id: uuid.UUID):
    try:
        return approvals.load(connection, chapter_id, approval_id)
    except ApprovalError as exc:
        raise HTTPException(status_code=_STATUS.get(exc.code, 422), detail=exc.detail) from exc
