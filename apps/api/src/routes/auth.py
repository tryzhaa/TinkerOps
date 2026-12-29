"""Who is calling, from a Supabase-issued access token.

The token is verified here; the database then applies row-level security as that
user. A missing, forged or expired token is a 401 and never reaches the database.

Supabase signs tokens one of two ways, and a project can be on either:
- HS256, a shared secret (`SUPABASE_JWT_SECRET`, the "legacy" secret);
- ES256 or RS256, a key pair whose public half is published at
  `<SUPABASE_URL>/auth/v1/.well-known/jwks.json` (the newer "signing keys").
The algorithm is read from the token's header but the key is chosen by the
algorithm, never the other way round, so a token cannot talk the server into
treating a public key as a shared secret.
"""

import os
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request

COOKIE = "sb-access-token"
_ASYMMETRIC = {"ES256", "RS256"}


@dataclass(frozen=True)
class Caller:
    user_id: str
    email: str


@lru_cache(maxsize=1)
def _jwks(base_url: str) -> jwt.PyJWKClient:
    """Supabase's public keys, cached by PyJWT so most requests make no network call."""
    return jwt.PyJWKClient(
        f"{base_url.rstrip('/')}/auth/v1/.well-known/jwks.json", cache_keys=True, lifespan=600
    )


def _claims(token: str) -> dict[str, object]:
    secret = os.environ.get("SUPABASE_JWT_SECRET")
    base_url = os.environ.get("SUPABASE_URL")
    if not secret and not base_url:
        raise HTTPException(status_code=503, detail="sign-in is not configured")
    try:
        alg = jwt.get_unverified_header(token).get("alg")
        key: object
        if alg == "HS256" and secret:
            key = secret
        elif alg in _ASYMMETRIC and base_url:
            key = _jwks(base_url).get_signing_key_from_jwt(token).key
        else:
            raise HTTPException(status_code=401, detail="invalid or expired sign-in")
        return jwt.decode(token, key, algorithms=[str(alg)], audience="authenticated")  # type: ignore[arg-type]
    except jwt.PyJWKClientConnectionError as exc:
        raise HTTPException(status_code=503, detail="sign-in is temporarily unavailable") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="invalid or expired sign-in") from exc


def caller_from(request: Request) -> Caller:
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(COOKIE)
    if not token:
        if not os.environ.get("SUPABASE_JWT_SECRET") and not os.environ.get("SUPABASE_URL"):
            raise HTTPException(status_code=503, detail="sign-in is not configured")
        raise HTTPException(status_code=401, detail="sign in first")
    claims = _claims(token)
    sub, email = claims.get("sub"), claims.get("email")
    if not sub or not email:
        raise HTTPException(status_code=401, detail="invalid sign-in")
    return Caller(user_id=str(sub), email=str(email))
