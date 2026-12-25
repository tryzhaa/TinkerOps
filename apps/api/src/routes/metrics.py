"""The lead's usage page: approval rate, fallback rate, latency and AI requests per day."""

from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from routes.auth import Caller, caller_from
from routes.db import as_lead
from routes.events import _label, _page
from workflow import metrics

router = APIRouter()
CallerDep = Annotated[Caller, Depends(caller_from)]


def _table(head: list[str], rows: list[list[str]], empty: str) -> str:
    if not rows:
        return f"<p>{escape(empty)}</p>"
    header = "".join(f"<th>{escape(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{header}</tr>{body}</table>"


@router.get("/metrics", response_class=HTMLResponse)
def usage(caller: CallerDep) -> HTMLResponse:
    with as_lead(caller) as (connection, profile):
        rates = metrics.approval_rates(connection, profile.chapter_id)
        usage_rows = metrics.agent_usage(connection, profile.chapter_id)
        daily = metrics.daily_ai_calls(connection, profile.chapter_id)
    body = (
        "<h1>Usage</h1><h2>Approved without edits</h2>"
        + _table(
            ["Output", "Decided", "Approved unedited", "Rate"],
            [
                [_label(r.kind), str(r.decided), str(r.approved_unedited), f"{r.rate:.0%}"]
                for r in rates
            ],
            "Nothing has been decided yet.",
        )
        + "<h2>Agents</h2>"
        + _table(
            ["Task", "Runs", "Used the template", "Fallback rate", "Median time (ms)"],
            [
                [
                    _label(u.task_type),
                    str(u.runs),
                    str(u.fallbacks),
                    f"{u.fallback_rate:.0%}",
                    str(u.p50_latency_ms),
                ]
                for u in usage_rows
            ],
            "No agent has run yet.",
        )
        + "<h2>AI requests per day</h2>"
        + _table(
            ["Day", "Requests"],
            [[str(d.day), str(d.calls)] for d in daily],
            "No request has reached a model.",
        )
        + "<p>Spend is zero: free tiers only. Compare the daily requests with the limit shown "
        "in your AI provider's console.</p>"
    )
    return _page("Usage", body, 200)
