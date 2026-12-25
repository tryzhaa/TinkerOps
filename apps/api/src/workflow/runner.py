"""Runs the tasks the engine hands over: the agent drafts and the helper handoffs.

The engine (`engine.py`) alone decides when a task is ready and is the only writer of
its status. This module only does the work of a ready task and reports where it
ended up, so no handler can skip the approval gate or the state machine.
"""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from agents.copy import CHANNELS, run_copy_specialist
from agents.letter import run_letter_specialist
from agents.poster import run_poster_specialist
from ai.adapter import Provider, ProviderError
from ai.fixtures import FixtureProvider
from common.constants import ArtifactKind
from observability.redaction import scrub_text
from observability.tracing import get_tracer
from workflow import helper_service, spans
from workflow.approvals import create_version
from workflow.brief_edit import current_brief
from workflow.copy_templates import template_copy, when_text, where_text
from workflow.engine import Task, load_tasks, set_task
from workflow.enums import TaskKind, TaskStatus
from workflow.letter import TEMPLATE_ID, base_letter, letter_html
from workflow.portal import portal_values
from workflow.poster import default_choice, poster_html
from workflow.task_catalogue import TaskType


@dataclass
class Ctx:
    """What a handler may use. The provider is None when no AI is configured."""

    provider: Provider | None = None
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    # Filled by the handler while its span is open: prompt version, whether AI was used.
    span: dict[str, Any] = field(default_factory=dict)


Handler = Callable[[Connection, uuid.UUID, uuid.UUID, Task, Ctx], None]


def _event(connection: Connection, event_id: uuid.UUID) -> Any:
    return connection.execute(
        sa.text(
            "SELECT e.trace_id, e.is_dry_run, c.name AS chapter_name, c.timezone "
            "FROM events e JOIN chapters c ON c.id = e.chapter_id WHERE e.id = :e"
        ),
        {"e": event_id},
    ).one()


def draft_letter(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, task: Task, ctx: Ctx
) -> None:
    info = _event(connection, event_id)
    brief = current_brief(connection, event_id, chapter_id)
    # The lead's extra details are free text: scrubbed before any model sees it.
    extra = scrub_text(brief.get("description") or "").strip()
    provider: Provider | None = FixtureProvider() if info.is_dry_run else ctx.provider
    body: str | None = None
    used_ai = False
    prompt_version: str | None = None
    if extra and provider is not None:
        facts = {
            k: brief[k]
            for k in ("title", "event_type", "starts_at", "venue_text", "mentor_text")
            if brief.get(k) is not None
        }
        try:
            result = run_letter_specialist(provider, facts, extra)
            body, used_ai, prompt_version = (
                result.body,
                result.body is not None,
                result.prompt_version,
            )
        except ProviderError:
            body = None
    if extra and body is None:
        # Free tier exhausted or the draft failed its checks: the lead's own words, verbatim.
        body = extra
    text = base_letter(brief, info.chapter_name, info.timezone, body)
    ctx.span.update(ai=used_ai, prompt_version=prompt_version)
    create_version(
        connection,
        chapter_id,
        event_id,
        ArtifactKind.LETTER_TEXT,
        {"text": text, "template": TEMPLATE_ID, "ai": used_ai},
        created_by="agent" if used_ai else "rule",
        source="agent" if used_ai else "rule",
        prompt_version=prompt_version,
        task_id=task.id,
    )


def render_letter(
    connection: Connection,
    chapter_id: uuid.UUID,
    event_id: uuid.UUID,
    task: Task,
    ctx: Ctx,  # noqa: ARG001
) -> None:
    info = _event(connection, event_id)
    row = connection.execute(
        sa.text(
            "SELECT a.content FROM artifacts a JOIN approvals p ON p.artifact_id = a.id "
            "WHERE a.event_id = :e AND a.kind = 'letter_text' AND p.status = 'approved' "
            "AND NOT a.stale ORDER BY a.version DESC LIMIT 1"
        ),
        {"e": event_id},
    ).one_or_none()
    if row is None:
        set_task(connection, task.id, TaskStatus.FAILED, last_error="no approved letter text")
        return
    helper_service.enqueue(
        connection,
        chapter_id,
        task.id,
        "render_letter",
        {
            "trace_id": info.trace_id,
            "event_id": str(event_id),
            "artifact_kind": ArtifactKind.LETTER_PDF.value,
            "format": "pdf",
            "filename": "principal-letter.pdf",
            "html": letter_html(row.content["text"], info.chapter_name),
        },
    )


def _provider(info: Any, ctx: Ctx) -> Provider | None:
    return FixtureProvider() if info.is_dry_run else ctx.provider


def _facts(brief: dict[str, Any], timezone: str) -> dict[str, Any]:
    """What an agent may see: the event's facts, with the time already worded by code."""
    facts = {
        "title": brief["title"],
        "event_type": brief["event_type"],
        "when": when_text(brief, timezone),
        "where": where_text(brief),
        "mentor": brief["mentor_text"],
        "departments": ", ".join(brief["target_departments"]),
        "years": ", ".join(brief["target_years"]),
    }
    if brief.get("description"):
        facts["extra_details"] = scrub_text(brief["description"])
    return facts


def poster_brief(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, task: Task, ctx: Ctx
) -> None:
    info = _event(connection, event_id)
    brief = current_brief(connection, event_id, chapter_id)
    provider = _provider(info, ctx)
    choice, version = None, None
    if provider is not None:
        try:
            result = run_poster_specialist(provider, _facts(brief, info.timezone))
            choice, version = result.choice, result.prompt_version
        except ProviderError:
            choice = None
    ai = choice is not None
    ctx.span.update(ai=ai, prompt_version=version)
    if choice is None:
        choice = default_choice(brief["event_type"], brief["title"]).as_content()
    create_version(
        connection,
        chapter_id,
        event_id,
        ArtifactKind.POSTER_BRIEF,
        {**choice, "ai": ai},
        created_by="agent" if ai else "rule",
        source="agent" if ai else "rule",
        prompt_version=version if ai else None,
        task_id=task.id,
    )


def _render_poster(size: str, kind: ArtifactKind) -> Handler:
    def handler(
        connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, task: Task, _ctx: Ctx
    ) -> None:
        info = _event(connection, event_id)
        row = connection.execute(
            sa.text(
                "SELECT a.content FROM artifacts a JOIN approvals p ON p.artifact_id = a.id "
                "WHERE a.event_id = :e AND a.kind = 'poster_brief' AND p.status = 'approved' "
                "AND NOT a.stale ORDER BY a.version DESC LIMIT 1"
            ),
            {"e": event_id},
        ).one_or_none()
        if row is None:
            set_task(connection, task.id, TaskStatus.FAILED, last_error="no approved poster brief")
            return
        brief = current_brief(connection, event_id, chapter_id)
        helper_service.enqueue(
            connection,
            chapter_id,
            task.id,
            "render_poster",
            {
                "trace_id": info.trace_id,
                "event_id": str(event_id),
                "artifact_kind": kind.value,
                "format": "png",
                "size": size,
                "filename": f"poster-{size}.png",
                "html": poster_html(brief, row.content, size, info.timezone),
            },
        )

    return handler


def _prior_copy(connection: Connection, event_id: uuid.UUID, chapter_id: uuid.UUID) -> dict:
    """Earlier approved copy from this chapter's other events, per channel, newest first."""
    rows = connection.execute(
        sa.text(
            "SELECT a.kind::text AS kind, a.content->>'text' AS text FROM artifacts a "
            "JOIN approvals p ON p.artifact_id = a.id WHERE a.chapter_id = :c AND a.event_id <> :e "
            "AND p.status IN ('approved') AND a.kind IN "
            "('caption_instagram', 'message_whatsapp', 'post_linkedin') "
            "ORDER BY a.created_at DESC LIMIT 30"
        ),
        {"c": chapter_id, "e": event_id},
    )
    out: dict[str, list[str]] = {}
    for row in rows:
        out.setdefault(CHANNELS[ArtifactKind(row.kind)], []).append(scrub_text(row.text or ""))
    return out


def _copy(kind: ArtifactKind) -> Handler:
    def handler(
        connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, task: Task, ctx: Ctx
    ) -> None:
        info = _event(connection, event_id)
        brief = current_brief(connection, event_id, chapter_id)
        provider = _provider(info, ctx)
        text, version = None, None
        if provider is not None:
            try:
                result = run_copy_specialist(
                    provider,
                    kind,
                    _facts(brief, info.timezone),
                    _prior_copy(connection, event_id, chapter_id),
                )
                text, version = result.text, result.prompt_version
            except ProviderError:
                text = None
        ai = text is not None
        ctx.span.update(ai=ai, prompt_version=version)
        if text is None:
            text = template_copy(kind, brief, info.chapter_name, info.timezone)
        create_version(
            connection,
            chapter_id,
            event_id,
            kind,
            {"text": text, "ai": ai},
            created_by="agent" if ai else "rule",
            source="agent" if ai else "rule",
            prompt_version=version if ai else None,
            task_id=task.id,
        )

    return handler


def portal_fill(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, task: Task, _ctx: Ctx
) -> None:
    """Stage the registration values for the lead to approve; no AI, and nothing is typed yet."""
    info = _event(connection, event_id)
    brief = current_brief(connection, event_id, chapter_id)
    create_version(
        connection,
        chapter_id,
        event_id,
        ArtifactKind.PORTAL_VALUES,
        {"values": portal_values(brief, info.timezone)},
        created_by="rule",
        source="rule",
        task_id=task.id,
    )


def portal_readback(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, task: Task, _ctx: Ctx
) -> None:
    """Hand the approved values to the helper: fill, wait for the lead to submit, read back."""
    info = _event(connection, event_id)
    row = connection.execute(
        sa.text(
            "SELECT a.content FROM artifacts a JOIN approvals p ON p.artifact_id = a.id "
            "WHERE a.event_id = :e AND a.kind = 'portal_values' AND p.status = 'approved' "
            "AND NOT a.stale ORDER BY a.version DESC LIMIT 1"
        ),
        {"e": event_id},
    ).one_or_none()
    if row is None:
        set_task(connection, task.id, TaskStatus.FAILED, last_error="no approved portal values")
        return
    # The OTP is never part of a payload: the lead types it into the helper's own browser.
    helper_service.enqueue(
        connection,
        chapter_id,
        task.id,
        "portal_fill",
        {
            "trace_id": info.trace_id,
            "event_id": str(event_id),
            "values": row.content["values"],
        },
    )


HANDLERS: dict[str, Handler] = {
    TaskType.DRAFT_LETTER.value: draft_letter,
    TaskType.RENDER_LETTER.value: render_letter,
    TaskType.PORTAL_FILL.value: portal_fill,
    TaskType.PORTAL_READBACK.value: portal_readback,
    TaskType.POSTER_BRIEF.value: poster_brief,
    TaskType.RENDER_POSTER_FEED.value: _render_poster("feed", ArtifactKind.POSTER_FEED),
    TaskType.RENDER_POSTER_STORY.value: _render_poster("story", ArtifactKind.POSTER_STORY),
    TaskType.RENDER_POSTER_WHATSAPP.value: _render_poster("whatsapp", ArtifactKind.POSTER_WHATSAPP),
    TaskType.CAPTION_INSTAGRAM.value: _copy(ArtifactKind.CAPTION_INSTAGRAM),
    TaskType.MESSAGE_WHATSAPP.value: _copy(ArtifactKind.MESSAGE_WHATSAPP),
    TaskType.POST_LINKEDIN.value: _copy(ArtifactKind.POST_LINKEDIN),
}


def run_ready(connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, ctx: Ctx) -> bool:
    """Run every ready task that has a handler. Returns whether any ran."""
    ran = False
    trace_id = spans.trace_of(connection, event_id) or ""
    for task in load_tasks(
        connection,
        "event_id = :e AND chapter_id = :c AND status = 'ready' AND task_type = ANY(:t)",
        {"e": event_id, "c": chapter_id, "t": list(HANDLERS)},
    ):
        set_task(connection, task.id, TaskStatus.RUNNING)
        ctx.span = {}
        started = time.monotonic()
        with get_tracer().task_span(trace_id, task.task_type, task.kind.value) as span:
            try:
                with connection.begin_nested():
                    HANDLERS[task.task_type](connection, chapter_id, event_id, task, ctx)
            except Exception as error:  # a handler bug must fail its task, not the request
                # The class name only: the message may carry brief text.
                set_task(connection, task.id, TaskStatus.FAILED, last_error=type(error).__name__)
                span["error_type"] = type(error).__name__
            span.update(ctx.span)
            span["latency_ms"] = round((time.monotonic() - started) * 1000)
        _record_ai_call(connection, chapter_id, event_id, task, ctx.span, span["latency_ms"])
        ran = True
    return ran


def _record_ai_call(
    connection: Connection,
    chapter_id: uuid.UUID,
    event_id: uuid.UUID,
    task: Task,
    span: dict[str, Any],
    latency_ms: int,
) -> None:
    """One row per agent task, so approval, fallback and latency can be read per agent."""
    if task.kind is not TaskKind.AGENT:
        return
    connection.execute(
        sa.text(
            "INSERT INTO ai_calls (chapter_id, event_id, task_type, prompt_version, used_ai, "
            "latency_ms) VALUES (:c, :e, :t, :p, :u, :l)"
        ),
        {
            "c": chapter_id, "e": event_id, "t": task.task_type, "p": span.get("prompt_version"),
            "u": bool(span.get("ai")), "l": latency_ms,
        },
    )  # fmt: skip
