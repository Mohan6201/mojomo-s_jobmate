from __future__ import annotations

from pathlib import Path
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse

from .auth import (COOKIE, issue_session,
                   public_origin, require_same_origin, session_digest, set_session_cookie)
from .db import connect
from .google_oidc import CALLBACK_PATH, authorization_url, exchange_identity, google_settings
from .identity import normalize_email, password_hash
from .models import OwnerSetup

router = APIRouter()
SAME_ORIGIN = [Depends(require_same_origin)]
BROWSER_COOKIE = "jobmate_google_flow"
ASSETS = Path(__file__).with_name("auth_ui")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def cookie_digest(request, name=COOKIE):
    value = request.cookies.get(name, "")
    return session_digest(value) if TOKEN.fullmatch(value) else None


def owner_lock(db):
    db.execute("SELECT pg_advisory_xact_lock(713981043)")


def create_setup_token(db, email):
    owner_lock(db)
    if db.execute("SELECT 1 FROM owner WHERE id = 1").fetchone():
        raise ValueError("An owner is already enrolled")
    token = secrets.token_urlsafe(32)
    db.execute(
        """INSERT INTO owner_setup (id, email, token_digest, expires_at)
           VALUES (1, %s, %s, now() + interval '15 minutes')
           ON CONFLICT (id) DO UPDATE SET email=excluded.email,
           token_digest=excluded.token_digest, expires_at=excluded.expires_at""",
        (email, session_digest(token)),
    )
    return token


@router.get("/", include_in_schema=False)
def login_page():
    return FileResponse(ASSETS / "index.html", media_type="text/html")


@router.get("/auth/login.css", include_in_schema=False)
def login_css():
    return FileResponse(ASSETS / "login.css", media_type="text/css")


@router.get("/auth/login.js", include_in_schema=False)
def login_js():
    return FileResponse(ASSETS / "login.js", media_type="text/javascript")


@router.get("/api/auth/status")
def auth_status(request: Request):
    with connect() as db:
        owner = db.execute(
            """SELECT owner.email, owner.password_hash IS NOT NULL AS has_password,
                      owner.google_subject IS NOT NULL AS google_linked,
                      sessions.auth_method = 'password'
                       AND sessions.created_at >= now() - interval '5 minutes' AS fresh_password
               FROM sessions JOIN owner ON owner.id = sessions.owner_id
               WHERE token_digest = %s AND sessions.expires_at > now()""",
            (cookie_digest(request),),
        ).fetchone()
        account = db.execute("SELECT google_subject IS NOT NULL AS linked FROM owner WHERE id = 1").fetchone()
    enabled = google_settings(public_origin()) is not None
    return {"owner": owner, "setup_available": account is None,
            "google_enabled": enabled, "google_sign_in": enabled and (account is None or account["linked"]),
            "local_docs": public_origin().startswith("http:")}


@router.post("/api/auth/setup", dependencies=SAME_ORIGIN, status_code=204)
def create_owner(data: OwnerSetup, request: Request, response: Response):
    try:
        email = normalize_email(data.email)
    except ValueError:
        raise HTTPException(400, "Enter a valid email address") from None
    with connect() as db:
        owner_lock(db)
        code = db.execute(
            """DELETE FROM owner_setup WHERE id = 1 AND email = %s AND token_digest = %s
               AND expires_at > now() RETURNING id""",
            (email, session_digest(data.setup_token)),
        ).fetchone()
        if not code or db.execute("SELECT 1 FROM owner WHERE id = 1").fetchone():
            raise HTTPException(403, "The setup code is expired, invalid, or already used")
        db.execute("INSERT INTO owner (email, password_hash) VALUES (%s, %s)",
                   (email, password_hash(data.password)))
        token = issue_session(db, request, 1, "password")
    set_session_cookie(response, token)


@router.post("/api/auth/google/start", dependencies=SAME_ORIGIN)
def begin_google(request: Request, response: Response):
    config = google_settings(public_origin())
    if config is None:
        raise HTTPException(503, "Google sign-in is not configured")
    state, browser_token, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    digest = cookie_digest(request)
    with connect() as db:
        owner_lock(db)
        db.execute("DELETE FROM google_login_flows WHERE expires_at <= now()")
        count = db.execute("SELECT count(*) AS count FROM google_login_flows").fetchone()["count"]
        if count >= 64:
            raise HTTPException(429, "Too many sign-in attempts. Try again in five minutes")
        owner = db.execute("SELECT email, google_subject FROM owner WHERE id = 1").fetchone()
        link_digest = None
        if owner and not owner["google_subject"]:
            if owner["email"] != config.owner_email or not recent_password_session(db, digest):
                raise HTTPException(403, "Sign in with your password before connecting Google")
            link_digest = digest
        db.execute(
            """INSERT INTO google_login_flows
               (state_digest, browser_digest, nonce, verifier, link_session_digest, expires_at)
               VALUES (%s, %s, %s, %s, %s, now() + interval '5 minutes')""",
            (session_digest(state), session_digest(browser_token), nonce, verifier, link_digest),
        )
    response.set_cookie(BROWSER_COOKIE, browser_token, max_age=300, path=CALLBACK_PATH,
                        secure=public_origin().startswith("https:"), httponly=True, samesite="lax")
    return {"url": authorization_url(config, state, nonce, verifier)}


def recent_password_session(db, digest):
    return db.execute(
        """SELECT 1 FROM sessions WHERE token_digest = %s AND owner_id = 1
           AND auth_method = 'password' AND expires_at > now()
           AND created_at >= now() - interval '5 minutes' FOR UPDATE""", (digest,),
    ).fetchone() is not None


def google_redirect(result):
    response = RedirectResponse("/?auth=" + result, status_code=303)
    response.delete_cookie(BROWSER_COOKIE, path=CALLBACK_PATH,
                           secure=public_origin().startswith("https:"), httponly=True, samesite="lax")
    return response


@router.get(CALLBACK_PATH, include_in_schema=False)
def google_callback(request: Request):
    config = google_settings(public_origin())
    state = request.query_params.get("state", "")
    browser_digest = cookie_digest(request, BROWSER_COOKIE)
    if config is None or not TOKEN.fullmatch(state) or browser_digest is None:
        return google_redirect("failed")
    with connect() as db:
        flow = db.execute(
            """DELETE FROM google_login_flows
               WHERE state_digest = %s AND browser_digest = %s AND expires_at > now()
               RETURNING nonce, verifier, link_session_digest""",
            (session_digest(state), browser_digest),
        ).fetchone()
    code = request.query_params.get("code", "")
    if not flow or "error" in request.query_params or not 1 <= len(code) <= 2048:
        return google_redirect("failed")
    try:
        email, subject = exchange_identity(config, code, flow)
    except ValueError:
        return google_redirect("failed")

    with connect() as db:
        owner_lock(db)
        owner = db.execute("SELECT email, google_subject FROM owner WHERE id = 1 FOR UPDATE").fetchone()
        link_digest = flow["link_session_digest"]
        if owner is None and link_digest is None:
            db.execute("INSERT INTO owner (email, google_subject) VALUES (%s, %s)", (email, subject))
            db.execute("DELETE FROM owner_setup WHERE id = 1")
        elif owner and owner["email"] == email and owner["google_subject"] == subject:
            pass
        elif (owner and owner["email"] == email and not owner["google_subject"] and link_digest is not None
              and recent_password_session(db, link_digest)):
            db.execute("UPDATE owner SET google_subject = %s WHERE id = 1", (subject,))
            db.execute("DELETE FROM sessions WHERE token_digest = %s", (link_digest,))
        else:
            return google_redirect("failed")
        token = issue_session(db, request, 1, "google")
    response = google_redirect("ok")
    set_session_cookie(response, token)
    return response
