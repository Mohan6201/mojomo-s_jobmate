import hashlib
import os
import secrets
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from .db import connect

COOKIE = "jobmate_session"
SESSION_SECONDS = 12 * 60 * 60


def session_digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def issue_session(db, request, owner_id: int, auth_method: str) -> str:
    previous = request.cookies.get(COOKIE, "")
    if len(previous) == 43:
        db.execute("DELETE FROM sessions WHERE token_digest = %s", (session_digest(previous),))
    db.execute("DELETE FROM sessions WHERE expires_at <= now()")
    token = secrets.token_urlsafe(32)
    db.execute(
        """INSERT INTO sessions (token_digest, owner_id, expires_at, created_at, auth_method)
           VALUES (%s, %s, now() + make_interval(secs => %s), now(), %s)""",
        (session_digest(token), owner_id, SESSION_SECONDS, auth_method),
    )
    return token


def set_session_cookie(response, token):
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS,
                        secure=public_origin().startswith("https:"), httponly=True, samesite="strict")


def clear_session_cookie(response):
    response.delete_cookie(COOKIE, secure=public_origin().startswith("https:"), httponly=True, samesite="strict")


def public_origin() -> str:
    origin = os.environ["JOBMATE_ORIGIN"]
    parsed = urlsplit(origin)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not parsed.hostname
        or parsed.username
        or origin != f"{parsed.scheme}://{parsed.netloc}"
        or (parsed.scheme != "https" and not (local and parsed.scheme == "http"))
    ):
        raise RuntimeError("JOBMATE_ORIGIN must be an HTTPS origin or a loopback HTTP origin")
    return origin


def require_same_origin(request: Request):
    if request.headers.get("origin") != public_origin():
        raise HTTPException(403, "Origin does not match this Jobmate instance")


def require_owner(request: Request) -> int:
    token = request.cookies.get(COOKIE, "")
    if len(token) != 43:
        raise HTTPException(401, "Sign in required")
    with connect() as db:
        row = db.execute(
            "SELECT owner_id FROM sessions WHERE token_digest = %s AND expires_at > now()",
            (session_digest(token),),
        ).fetchone()
    if not row:
        raise HTTPException(401, "Sign in required")
    return row["owner_id"]
