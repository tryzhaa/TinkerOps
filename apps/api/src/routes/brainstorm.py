"""Brainstorm event ideas, optionally from a PDF of example events.

Lead only. The lead types a theme (or nothing), may upload a PDF of events they like,
and gets a few ideas back. Choosing one hands its text to the command box, which turns
it into a brief and asks for whatever is missing - so a picked idea goes through the same
validation, confirmation and approvals as any event typed by hand.
"""

from html import escape
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse

from agents.brainstorm import BrainstormResult, Idea, run_brainstorm
from observability.redaction import scrub_text
from routes.auth import Caller, caller_from
from routes.db import engine, signed_in
from routes.deps import ProviderDep
from routes.events import _page, _same_origin
from workflow.pdf_text import PdfError, extract_text

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]
MAX_WANTED = 1000


def _alert(text: str) -> str:
    return f'<div class="errors" role="alert">{escape(text)}</div>'


def _form_body(wanted: str) -> str:
    return f"""<p>Not sure what to run yet? Say what you are after, or leave it empty and I
will suggest some. You can also upload a PDF of events you like and I will follow their
style.</p>
<form method="post" action="/events/ideas" enctype="multipart/form-data">
<label for="instruction">What are you after? <small>(optional)</small></label>
<textarea id="instruction" name="instruction" rows="3" maxlength="{MAX_WANTED}"
placeholder="Something for first-years who are new to coding">{escape(wanted)}</textarea>
<label for="examples">PDF of example events <small>(optional, up to 5 MB)</small></label>
<input id="examples" type="file" name="examples" accept="application/pdf,.pdf">
<p><small>Only the text of the PDF is read, contact details are removed first, and the
file is not saved.</small></p>
<button type="submit">Brainstorm ideas</button></form>
<p><small>Already know what you want?
<a href="/events/command">Describe the event</a>.</small></p>"""


def _form(wanted: str = "", message: str = "", status: int = 200) -> HTMLResponse:
    body = f"<h1>Brainstorm event ideas</h1>{message}{_form_body(wanted)}"
    return _page("Brainstorm ideas", body, status)


def _card(idea: Idea, top: bool) -> str:
    facts = [idea.event_type.value.replace("_", " "), idea.mode.value]
    if idea.audience:
        facts.append(f"for {idea.audience}")
    facts.append(f"about ₹{idea.budget}" if idea.budget else "no budget needed")
    extra = f"<p><small>{escape(idea.why)}</small></p>" if idea.why else ""
    if idea.inspired_by:
        extra += f"<p><small>Follows: {escape(idea.inspired_by)}</small></p>"
    label = "Top pick: " if top else ""
    return f"""<section style="border:1px solid #ddd;padding:.5rem 1rem;margin:1rem 0">
<h2>{label}{escape(idea.title)}</h2><p>{escape(idea.pitch)}</p>
<p><small>{escape(" · ".join(facts))}</small></p>{extra}
<form method="post" action="/events/command">
<input type="hidden" name="instruction" value="{escape(idea.as_instruction())}">
<button type="submit">Use this idea</button></form></section>"""


def _results(result: BrainstormResult, wanted: str, notes: list[str]) -> HTMLResponse:
    if not result.ideas:
        return _form(wanted, "".join(map(_alert, [*notes, "No ideas this time. Try again."])), 502)
    cards = "".join(_card(idea, i == 0) for i, idea in enumerate(result.ideas))
    notes_html = "".join(_alert(n) for n in notes)
    body = f"<h1>Ideas</h1>{notes_html}{cards}<h2>Not quite right?</h2>{_form_body(wanted)}"
    return _page("Ideas", body)


@router.get("/events/ideas", response_class=HTMLResponse)
def ideas_screen(caller: CallerDep) -> HTMLResponse:
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        _require_lead(profile)
    return _form()


def _require_lead(profile: sa.Row) -> None:
    if profile.role != "lead":
        raise HTTPException(status_code=403, detail="only the lead brainstorms events")


@router.post("/events/ideas", response_model=None)
def ideas_run(
    request: Request,
    caller: CallerDep,
    provider: ProviderDep,
    instruction: Annotated[str, Form()] = "",
    examples: Annotated[UploadFile | None, File()] = None,
) -> HTMLResponse:
    _same_origin(request)
    wanted_raw = instruction.strip()[:MAX_WANTED]
    notes: list[str] = []
    example_text = ""
    if examples is not None and examples.filename:
        try:
            example_text = extract_text(examples.file.read(5 * 1024 * 1024 + 1))
        except PdfError as problem:
            return _form(wanted_raw, _alert(str(problem)), 422)
    wanted, scrubbed_examples = scrub_text(wanted_raw), scrub_text(example_text)
    if wanted != wanted_raw or scrubbed_examples != example_text:
        notes.append("I removed what looked like contact details before sending your text.")
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        _require_lead(profile)
        titles = [
            row.title
            for row in connection.execute(
                sa.text(
                    "SELECT title FROM events WHERE chapter_id = :c "
                    "ORDER BY created_at DESC LIMIT 15"
                ),
                {"c": profile.chapter_id},
            )
        ]
    if provider is None:
        return _form(wanted_raw, _alert("The AI helper is not set up."), 503)
    result = run_brainstorm(provider, wanted, titles, scrubbed_examples)
    if result.problems and "provider" in result.problems[0]:
        notes.append("The AI helper is unavailable or its limit is reached.")
    return _results(result, wanted_raw, notes)
