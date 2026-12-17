import hashlib
import os
import secrets
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from .db import connect

COOKIE = "jobmate_session"
SESSION_SECONDS = 12 * 60 * 60
TOKEN_PREFIX = "jm_pat_"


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
    # Scoped Bearer API tokens bypass browser-Origin restrictions intentionally
    # because Chrome extension background workers / webhooks authenticate by secret token.
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith(f"Bearer {TOKEN_PREFIX}"):
        return
    if request.headers.get("origin") != public_origin():
        raise HTTPException(403, "Origin does not match this Jobmate instance")


def _bearer_owner(db, request: Request, required_scope: str | None = None) -> int | None:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith(f"Bearer {TOKEN_PREFIX}"):
        return None
    raw_token = auth_header[7:].strip()
    if len(raw_token) < 20 or len(raw_token) > 128:
        raise HTTPException(401, "Invalid API token")
    row = db.execute(
        """SELECT id, owner_id, scopes, expires_at, revoked_at
           FROM api_tokens
           WHERE token_digest = %s""",
        (session_digest(raw_token),),
    ).fetchone()
    if not row or row["revoked_at"] is not None:
        raise HTTPException(401, "API token is revoked or invalid")
    db.execute(
        """UPDATE api_tokens
           SET last_used_at = now()
           WHERE id = %s AND (expires_at IS NULL OR expires_at > now())""",
        (row["id"],),
    )
    if row["expires_at"] is not None:
        valid = db.execute(
            "SELECT expires_at > now() AS ok FROM api_tokens WHERE id = %s",
            (row["id"],),
        ).fetchone()
        if not valid or not valid["ok"]:
            raise HTTPException(401, "API token has expired")
    if required_scope and required_scope not in (row["scopes"] or []) and "*" not in (row["scopes"] or []):
        raise HTTPException(403, f"API token lacks scope '{required_scope}'")
    return row["owner_id"]


def require_owner(request: Request) -> int:
    with connect() as db:
        bearer_owner = _bearer_owner(db, request)
        if bearer_owner is not None:
            return bearer_owner
        token = request.cookies.get(COOKIE, "")
        if len(token) != 43:
            raise HTTPException(401, "Sign in required")
        row = db.execute(
            "SELECT owner_id FROM sessions WHERE token_digest = %s AND expires_at > now()",
            (session_digest(token),),
        ).fetchone()
    if not row:
        raise HTTPException(401, "Sign in required")
    return row["owner_id"]


def require_scope(scope: str):
    def _dep(request: Request) -> int:
        with connect() as db:
            bearer_owner = _bearer_owner(db, request, required_scope=scope)
            if bearer_owner is not None:
                return bearer_owner
            token = request.cookies.get(COOKIE, "")
            if len(token) != 43:
                raise HTTPException(401, "Sign in required")
            row = db.execute(
                "SELECT owner_id FROM sessions WHERE token_digest = %s AND expires_at > now()",
                (session_digest(token),),
            ).fetchone()
        if not row:
            raise HTTPException(401, "Sign in required")
        return row["owner_id"]

    return _dep
