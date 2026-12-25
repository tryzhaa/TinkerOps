"""Who is calling, from a Supabase-issued access token.

The token is verified here with the project's JWT secret; the database then
applies row-level security as that user. A missing, forged or expired token is a
401 and never reaches the database.
"""

import os
from dataclasses import dataclass

import jwt
from fastapi import HTTPException, Request

COOKIE = "sb-access-token"


@dataclass(frozen=True)
class Caller:
    user_id: str
    email: str


def caller_from(request: Request) -> Caller:
    secret = os.environ.get("SUPABASE_JWT_SECRET")
    if not secret:
        raise HTTPException(status_code=503, detail="sign-in is not configured")
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="sign in first")
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"], audience="authenticated")
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="invalid or expired sign-in") from exc
    sub, email = claims.get("sub"), claims.get("email")
    if not sub or not email:
        raise HTTPException(status_code=401, detail="invalid sign-in")
    return Caller(user_id=str(sub), email=str(email))
