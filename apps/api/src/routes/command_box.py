"""The command box screen: one sentence in, a brief to confirm out (docs/ui-ux.md).

The agent only ever proposes. What it assembled is shown, the lead confirms, and
creation goes through the same validation as the plain form. If the AI is not
configured, is rate limited or fails, the lead lands on the plain form with
whatever was understood already filled in, so nothing is ever blocked on a model
(docs/agents.md, the free-tier "edit by hand" state).
"""

from html import escape
from typing import Annotated
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from agents import draft as drafts
from agents.command_box import CommandBoxResult, missing_fields, run_command_box
from ai.adapter import ProviderError
from observability.redaction import scrub_text
from routes.auth import Caller, caller_from
from routes.db import engine, signed_in
from routes.deps import ProviderDep, get_provider  # noqa: F401  (re-exported for overrides)
from routes.event_form import parse_brief
from routes.events import _chapter_zone, _form, _page, _same_origin
from routes.plan_step import attach_plan_safely
from workflow.create_event import insert_event
from workflow.directory import DbDirectory

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]
MAX_INSTRUCTION = 1000
EXAMPLE = "Study jam on Git, next Friday 3pm, Lab 2, mentor Arjun"

_SPEECH = """<script>
(function(){var R=window.SpeechRecognition||window.webkitSpeechRecognition;
var box=document.getElementById('instruction');if(!R||!box)return;
var b=document.createElement('button');b.type='button';b.textContent='Speak';
b.onclick=function(){var r=new R();r.lang='en-IN';
r.onresult=function(e){box.value=(box.value+' '+e.results[0][0].transcript).trim();};r.start();};
box.parentNode.insertBefore(b,box.nextSibling);})();
</script>"""

_LABELS = {
    "title": "Title", "event_type": "Type", "mode": "Mode", "starts_at": "Starts",
    "ends_at": "Ends", "venue_text": "Venue", "online_link": "Meeting link",
    "mentor_text": "Mentor", "budget_amount": "Budget",
    "target_departments": "Departments", "target_years": "Years", "description": "Description",
}  # fmt: skip


def _require_lead(profile: sa.Row) -> None:
    if profile.role != "lead":
        raise HTTPException(status_code=403, detail="only the lead creates events")


def _input_screen(
    draft: str,
    message: str = "",
    summary: str = "",
    actions: str = "",
    status: int = 200,
    prompt: str = "Describe the event, or answer the question above",
) -> HTMLResponse:
    body = f"""<h1>Describe the event</h1>{message}{summary}
<form method="post" action="/events/command">
<input type="hidden" name="draft" value="{escape(draft)}">
<label for="instruction">{escape(prompt)}</label>
<textarea id="instruction" name="instruction" rows="3"
placeholder="{escape(EXAMPLE)}" maxlength="{MAX_INSTRUCTION}"></textarea>
<button type="submit">Send</button>
<button type="submit" formaction="/events/ideas" formenctype="multipart/form-data">
Not sure yet? Give me ideas</button></form>{actions}
<p><small>Prefer a form? <a href="/events/new">Fill it in by hand</a>.</small></p>{_SPEECH}"""
    return _page("Describe the event", body, status)


def _summary(brief: dict, zone: ZoneInfo) -> str:
    rows = []
    for key, label in _LABELS.items():
        if key not in brief:
            continue
        value = brief[key]
        if key in ("starts_at", "ends_at"):
            value = f"{value.astimezone(zone):%a %d %b %Y, %H:%M} ({zone.key})"
        elif isinstance(value, list):
            value = ", ".join(value)
        rows.append(f"<tr><th>{label}</th><td>{escape(str(value))}</td></tr>")
    return f"<h2>So far</h2><table>{''.join(rows)}</table>" if rows else ""


def _alert(text: str) -> str:
    return f'<div class="errors" role="alert">{text}</div>'


@router.get("/events/command", response_class=HTMLResponse)
def command_screen(caller: CallerDep) -> HTMLResponse:
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        _require_lead(profile)
    return _input_screen("")


@router.post("/events/command", response_model=None)
def command_run(
    request: Request,
    caller: CallerDep,
    provider: ProviderDep,
    instruction: Annotated[str, Form()] = "",
    draft: Annotated[str, Form()] = "",
) -> HTMLResponse:
    _same_origin(request)
    brief = drafts.load(draft)
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        _require_lead(profile)
        zone = _chapter_zone(connection, profile.chapter_id)

        def by_hand(why: str) -> HTMLResponse:
            kept = "Fill it in by hand; what I understood is kept."
            notice = f'<p class="errors">{escape(why)} {kept}</p>'
            return _form(drafts.form_values(brief, zone.key), [], notice=notice)

        text = instruction.strip()
        if not text:
            return _input_screen(
                drafts.dump(brief), _alert("Say something about the event."), "", "", 422
            )
        if provider is None:
            return by_hand("The AI helper is not set up.")
        # Anything that looks like contact details is removed before a model sees it
        # (docs/agents.md, hard rule 1). The lead is told, so it is not a silent change.
        clean = scrub_text(text[:MAX_INSTRUCTION])
        redacted = clean != text[:MAX_INSTRUCTION]
        try:
            result = run_command_box(
                provider,
                clean,
                directory=DbDirectory(connection, profile.chapter_id),
                timezone=zone.key,
                brief=brief,
            )
        except ProviderError:
            return by_hand("The AI helper is unavailable or its limit is reached.")
    return _render_result(result, zone, redacted)


def _render_result(result: CommandBoxResult, zone: ZoneInfo, redacted: bool) -> HTMLResponse:
    notes = []
    if redacted:
        notes.append(_alert("I removed what looked like contact details before sending your text."))
    for problem in result.refused:
        notes.append(_alert(f"Not accepted: {escape(problem)}"))
    if result.hit_step_limit:
        notes.append(_alert("I ran out of steps. Here is what I have; add what is missing."))
    if result.question:
        notes.append(
            f'<div class="errors" role="alert"><strong>{escape(result.question)}</strong></div>'
        )
    ready = not missing_fields(result.brief)
    actions = ""
    if ready:
        actions = f"""<form method="post" action="/events/command/create">
<input type="hidden" name="draft" value="{escape(drafts.dump(result.brief))}">
<p>Looks right? Or type a change above.</p><button type="submit">Create event</button></form>"""
    return _input_screen(
        drafts.dump(result.brief), "".join(notes), _summary(result.brief, zone), actions
    )


@router.post("/events/command/create", response_model=None)
def command_create(
    request: Request,
    caller: CallerDep,
    provider: ProviderDep,
    draft: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    _same_origin(request)
    brief = drafts.load(draft)
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        _require_lead(profile)
        zone = _chapter_zone(connection, profile.chapter_id)
        values = drafts.form_values(brief, zone.key)
        parsed, problems = parse_brief(values, zone.key)
        if parsed is None:
            # The draft did not survive the same checks the form applies: show the form.
            return _form(values, problems, status=422)
        event_id = insert_event(connection, profile.chapter_id, parsed, source="command_box")
    attach_plan_safely(caller, event_id, parsed.mode, parsed.event_type, provider)
    return RedirectResponse(f"/events/{event_id}", status_code=303)
