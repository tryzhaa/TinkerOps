"""One engine, and the way a request becomes a database user.

Requests run as the `authenticated` role with the caller's claims, so row-level
security decides what they may read or write - the app does not re-implement it.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from routes.auth import Caller


@lru_cache(maxsize=1)
def engine() -> sa.Engine:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return sa.create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1), future=True)


@contextmanager
def signed_in(connection: Connection, caller: Caller) -> Iterator[sa.Row]:
    """Become the caller inside the open transaction and yield their profile.

    Turns the database's refusals into HTTP statuses: not signed in -> 401,
    not on the allowlist or not permitted -> 403.
    """
    connection.execute(sa.text("SET LOCAL ROLE authenticated"))
    connection.execute(
        sa.text("SELECT set_config('request.jwt.claim.sub', :s, true)"), {"s": caller.user_id}
    )
    connection.execute(
        sa.text("SELECT set_config('request.jwt.claim.email', :e, true)"), {"e": caller.email}
    )
    try:
        profile = connection.execute(
            sa.text("SELECT user_id, chapter_id, role::text AS role FROM sign_in_profile()")
        ).one()
        yield profile
    except DBAPIError as exc:
        code = getattr(exc.orig, "sqlstate", None)
        if code == "28000":
            raise HTTPException(status_code=401, detail="sign in first") from exc
        if code == "42501":
            raise HTTPException(status_code=403, detail="you are not allowed to do that") from exc
        raise


@contextmanager
def as_lead(caller: Caller) -> Iterator[tuple[Connection, sa.Row]]:
    """Sign in, require the lead, then act as the service for the state machine's writes.

    Only the lead decides approvals, so the check happens once, here, before any
    write; the writes themselves are scoped to the lead's chapter.
    """
    with engine().begin() as connection, signed_in(connection, caller) as profile:
        if profile.role != "lead":
            raise HTTPException(status_code=403, detail="only the lead can do that")
        connection.execute(sa.text("RESET ROLE"))
        yield connection, profile
