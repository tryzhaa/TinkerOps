"""Endpoints the laptop helper calls (docs/architecture.md, Cloud-to-helper handoff).

The helper polls outbound with a bearer token and never holds database credentials.
Interim authentication: one shared secret in `HELPER_TOKEN`. The documented device
flow through the lead's Google account needs OAuth that is not wired yet; this keeps
the same shape (a token the lead issues, revocable by changing it) and fails closed.
"""

import hmac
import os
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, HTTPException, Request

from routes.db import engine
from routes.storage_dep import get_storage
from workflow import helper_service
from workflow.storage import Storage

router = APIRouter(prefix="/helper")


def helper_chapter(
    authorization: Annotated[str | None, Header()] = None,
    x_helper_version: Annotated[str | None, Header()] = None,
) -> uuid.UUID:
    expected = os.environ.get("HELPER_TOKEN")
    if not expected:
        raise HTTPException(status_code=503, detail="the helper is not configured")
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="invalid helper token")
    if not helper_service.is_compatible(x_helper_version or ""):
        raise HTTPException(status_code=426, detail="the helper needs updating")
    configured = os.environ.get("HELPER_CHAPTER_ID")
    with engine().connect() as connection:
        if configured:
            return uuid.UUID(configured)
        ids = connection.execute(sa.text("SELECT id FROM chapters LIMIT 2")).scalars().all()
    if len(ids) != 1:
        raise HTTPException(status_code=503, detail="set HELPER_CHAPTER_ID")
    return ids[0]


Chapter = Annotated[uuid.UUID, Depends(helper_chapter)]


@router.post("/heartbeat")
def heartbeat(chapter_id: Chapter, x_helper_version: Annotated[str, Header()]) -> dict[str, str]:
    with engine().begin() as connection:
        helper_service.heartbeat(connection, chapter_id, x_helper_version, datetime.now(UTC))
    return {"status": "ok"}


@router.post("/claim")
def claim(chapter_id: Chapter, x_helper_version: Annotated[str, Header()]) -> dict[str, Any]:
    now = datetime.now(UTC)
    with engine().begin() as connection:
        helper_service.heartbeat(connection, chapter_id, x_helper_version, now)
        job = helper_service.claim(connection, chapter_id, now)
    return {"job": job}


@router.post("/jobs/{job_id}/result")
async def result(
    job_id: uuid.UUID,
    request: Request,
    chapter_id: Chapter,
    storage: Annotated[Storage, Depends(get_storage)],
) -> dict[str, str]:
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="empty file")
    try:
        with engine().begin() as connection:
            artifact_id = helper_service.complete(
                connection, chapter_id, job_id, data, storage, datetime.now(UTC)
            )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"artifact_id": str(artifact_id)}


@router.post("/jobs/{job_id}/fail")
async def fail(job_id: uuid.UUID, request: Request, chapter_id: Chapter) -> dict[str, str]:
    body = await request.json()
    try:
        with engine().begin() as connection:
            outcome = helper_service.fail(
                connection, chapter_id, job_id, str(body.get("error", "failed")), datetime.now(UTC)
            )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"outcome": outcome}


@router.post("/jobs/{job_id}/heartbeat")
def job_heartbeat(job_id: uuid.UUID, chapter_id: Chapter) -> dict[str, str]:
    try:
        with engine().begin() as connection:
            helper_service.touch(connection, chapter_id, job_id, datetime.now(UTC))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/jobs/{job_id}/done")
async def portal_done(job_id: uuid.UUID, request: Request, chapter_id: Chapter) -> dict[str, str]:
    body = await request.json()
    try:
        with engine().begin() as connection:
            outcome = helper_service.complete_portal(
                connection, chapter_id, job_id, dict(body), datetime.now(UTC)
            )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"outcome": outcome}
