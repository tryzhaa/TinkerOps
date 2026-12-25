"""Publishing, by hand (docs/strategy.md, Stage 4).

No Instagram, WhatsApp or LinkedIn credentials exist yet, so each channel's adapter is
the manual one: the lead copies the approved text, posts it, and presses "I posted this".
That press goes through `outbound.send` like any real adapter would, so the approval and
staleness checks, the idempotency key and the log all apply, and a real adapter can replace
`ManualAdapter` later without touching this page.
"""

import uuid
from collections.abc import Mapping
from html import escape
from typing import Annotated, Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from routes.auth import Caller, caller_from
from routes.db import as_lead
from routes.events import _label, _page, _same_origin
from workflow import outbound
from workflow.outbound import OutboundRefusedError

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]

CHANNELS = {
    "caption_instagram": "instagram",
    "poster_feed": "instagram",
    "poster_story": "instagram",
    "message_whatsapp": "whatsapp",
    "poster_whatsapp": "whatsapp",
    "post_linkedin": "linkedin",
}
_TEXT = {"caption_instagram", "message_whatsapp", "post_linkedin"}


class ManualAdapter:
    """Records that the lead posted it themselves. Nothing leaves the system from here."""

    def send(self, payload: Mapping[str, Any]) -> str:  # noqa: ARG002
        return "posted-by-hand"


@router.get("/events/{event_id}/publish", response_class=HTMLResponse)
def publish_page(event_id: uuid.UUID, caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        rows = connection.execute(
            sa.text(
                "SELECT DISTINCT ON (a.kind) a.id, a.kind::text AS kind, a.content, "
                "a.published_at, a.storage_path, p.id AS approval_id FROM artifacts a "
                "JOIN approvals p ON p.artifact_id = a.id JOIN events e ON e.id = a.event_id "
                "WHERE a.event_id = :e AND a.chapter_id = :c AND p.status = 'approved' "
                "AND NOT a.stale AND a.brief_version >= e.brief_version "
                "AND a.kind::text = ANY(:k) ORDER BY a.kind, a.version DESC"
            ),
            {"e": event_id, "c": profile.chapter_id, "k": list(CHANNELS)},
        ).all()
        title = connection.execute(
            sa.text("SELECT title FROM events WHERE id = :e AND chapter_id = :c"),
            {"e": event_id, "c": profile.chapter_id},
        ).scalar_one_or_none()
    if title is None:
        raise HTTPException(status_code=404, detail="no such event")
    items = []
    for row in rows:
        shown = (
            f"<textarea readonly rows=\"4\">{escape(str(row.content.get('text', '')))}</textarea>"
            if row.kind in _TEXT
            else f'<a href="/approvals/{row.approval_id}/file">Download the image</a>'
        )
        done = (
            f"<p>Posted {row.published_at:%d %b %H:%M}.</p>"
            if row.published_at
            else f'<form method="post" action="/events/{event_id}/publish/{row.id}">'
            '<button type="submit">I posted this</button></form>'
        )
        items.append(
            f"<h2>{escape(_label(row.kind))} <small>for {CHANNELS[row.kind]}</small></h2>"
            f"{shown}{done}"
        )
    body = (
        f"<h1>Publish</h1><p>For {escape(title)}. Only approved, current items appear. "
        "Post each one yourself, then say so here.</p>"
        + ("".join(items) or "<p>Nothing is approved yet.</p>")
        + f'<p><a href="/events/{event_id}">Back to the event</a></p>'
    )
    return _page("Publish", body)


@router.post("/events/{event_id}/publish/{artifact_id}", response_model=None)
def mark_posted(
    event_id: uuid.UUID,
    artifact_id: uuid.UUID,
    request: Request,
    caller: CallerDep,
) -> RedirectResponse:
    _same_origin(request)
    with as_lead(caller) as (connection, profile):
        kind = connection.execute(
            sa.text("SELECT kind::text FROM artifacts WHERE id = :a AND chapter_id = :c"),
            {"a": artifact_id, "c": profile.chapter_id},
        ).scalar_one_or_none()
        if kind not in CHANNELS:
            raise HTTPException(status_code=404, detail="nothing to publish there")
        try:
            outbound.send(
                connection, profile.chapter_id, event_id, artifact_id, CHANNELS[kind],
                ManualAdapter(), {"kind": kind},
            )  # fmt: skip
        except OutboundRefusedError as exc:
            raise HTTPException(status_code=409, detail=exc.detail) from exc
    return RedirectResponse(f"/events/{event_id}/publish", status_code=303)
