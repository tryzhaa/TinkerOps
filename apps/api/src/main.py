import hmac
import os
from datetime import UTC, datetime

import sentry_sdk
import sqlalchemy as sa
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from observability.redaction import sentry_before_send
from routes.brainstorm import router as brainstorm_router
from routes.brief_edit import router as brief_edit_router
from routes.checklist import router as checklist_router
from routes.command_box import router as command_box_router
from routes.db import engine as _engine
from routes.event_day import router as event_day_router
from routes.events import router as events_router
from routes.helper_api import router as helper_router
from routes.inbox import router as inbox_router
from routes.login import router as login_router
from routes.metrics import router as metrics_router
from routes.portal import router as portal_router
from routes.publish import router as publish_router
from routes.team import router as team_router
from workflow.helper_service import reconcile
from workflow.tick import run_tick


def _init_sentry() -> None:
    """Sentry with redaction applied before send (docs/security-privacy.md).

    Without a DSN this does nothing, so tests and local runs send nothing anywhere.
    `send_default_pii` stays off: no IPs, cookies or user objects.
    """
    dsn = os.environ.get("SENTRY_DSN")
    if dsn:
        sentry_sdk.init(
            dsn=dsn,
            before_send=sentry_before_send,  # type: ignore[arg-type]
            send_default_pii=False,
            environment=os.environ.get("ENVIRONMENT", "development"),
        )


_init_sentry()

app = FastAPI()
app.include_router(login_router)
app.include_router(command_box_router)
app.include_router(brainstorm_router)
app.include_router(events_router)
app.include_router(brief_edit_router)
app.include_router(inbox_router)
app.include_router(checklist_router)
app.include_router(helper_router)
app.include_router(portal_router)
app.include_router(event_day_router)
app.include_router(publish_router)
app.include_router(team_router)
app.include_router(metrics_router)


@app.exception_handler(StarletteHTTPException)
async def _sign_in_redirect(request: Request, exc: StarletteHTTPException) -> Response:
    """A browser that is not signed in is sent to the login page, not shown a bare 401.

    Only for page loads (a browser asks for text/html). API-style callers, the helper
    and tests keep the plain 401.
    """
    wants_page = "text/html" in request.headers.get("accept", "")
    if (
        exc.status_code == 401
        and request.method == "GET"
        and wants_page
        and "authorization" not in request.headers
    ):
        return RedirectResponse("/login", status_code=303)
    return await http_exception_handler(request, exc)


@app.get("/health")
def health() -> JSONResponse:
    """Liveness plus database connectivity; the smoke check holds the old revision on 503."""
    if not os.environ.get("DATABASE_URL"):
        return JSONResponse({"status": "ok", "database": "unconfigured"})
    try:
        with _engine().connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception:  # any failure to reach the database is the same answer
        return JSONResponse({"status": "unavailable", "database": "unreachable"}, status_code=503)
    return JSONResponse({"status": "ok", "database": "ok"})


@app.post("/internal/tick")
def tick(x_tick_secret: str | None = Header(default=None)) -> dict[str, int]:
    """Called every minute by Cloud Scheduler.

    Fails closed: with no TICK_SECRET configured the endpoint is unavailable
    rather than open, because it runs privileged database work.
    """
    expected = os.environ.get("TICK_SECRET")
    if not expected:
        raise HTTPException(status_code=503, detail="tick is not configured")
    if x_tick_secret is None or not hmac.compare_digest(x_tick_secret, expected):
        raise HTTPException(status_code=401, detail="invalid tick secret")
    try:
        engine = _engine()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="database is not configured") from exc
    with engine.begin() as connection:
        result = run_tick(connection, datetime.now(UTC))
        reconcile(connection)
    return {"helper_jobs_requeued": result.helper_jobs_requeued}
