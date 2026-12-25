import hmac
import os
from datetime import UTC, datetime

import sentry_sdk
from fastapi import FastAPI, Header, HTTPException

from observability.redaction import sentry_before_send
from routes.brief_edit import router as brief_edit_router
from routes.checklist import router as checklist_router
from routes.command_box import router as command_box_router
from routes.db import engine as _engine
from routes.events import router as events_router
from routes.helper_api import router as helper_router
from routes.inbox import router as inbox_router
from routes.portal import router as portal_router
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
app.include_router(command_box_router)
app.include_router(events_router)
app.include_router(brief_edit_router)
app.include_router(inbox_router)
app.include_router(checklist_router)
app.include_router(helper_router)
app.include_router(portal_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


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
