from __future__ import annotations

from pathlib import Path
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
import logging

from .auth import (COOKIE, issue_session,
                   public_origin, require_same_origin, session_digest, set_session_cookie)
from .db import connect
from .google_oidc import CALLBACK_PATH, authorization_url, exchange_identity, google_settings
from .identity import normalize_email, password_hash
from .models import MemberRegister, OwnerSetup

router = APIRouter()
LOG = logging.getLogger("jobmate.auth")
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


@router.get("/auth/login", include_in_schema=False)
def login_redirect():
    return RedirectResponse("/", status_code=303)


@router.get("/auth/tokens.css", include_in_schema=False)
def tokens_css():
    return FileResponse(ASSETS / "tokens.css", media_type="text/css")


@router.get("/auth/login.css", include_in_schema=False)
def login_css():
    return FileResponse(ASSETS / "login.css", media_type="text/css")


@router.get("/auth/login.js", include_in_schema=False)
def login_js():
    return FileResponse(ASSETS / "login.js", media_type="text/javascript")


@router.get("/auth/radar-hero.jpg", include_in_schema=False)
def radar_hero_jpg():
    return FileResponse(ASSETS / "radar-hero.jpg", media_type="image/jpeg")


def _load_org_policy(db) -> dict:
    try:
        row = db.execute(
            "SELECT mode, allowed_domain, allowed_emails FROM org_auth_policy WHERE id = 1"
        ).fetchone()
        if row:
            return dict(row)
    except Exception:
        pass
    return {"mode": "owner_only", "allowed_domain": None, "allowed_emails": []}


@router.get("/api/auth/status")
def auth_status(request: Request):
    with connect() as db:
        owner = db.execute(
            """SELECT owner.id, owner.email, owner.role,
                      owner.password_hash IS NOT NULL AS has_password,
                      owner.google_subject IS NOT NULL AS google_linked,
                      sessions.auth_method = 'password'
                       AND sessions.created_at >= now() - interval '5 minutes' AS fresh_password
               FROM sessions JOIN owner ON owner.id = sessions.owner_id
               WHERE token_digest = %s AND sessions.expires_at > now()""",
            (cookie_digest(request),),
        ).fetchone()
        has_owner = db.execute("SELECT 1 FROM owner LIMIT 1").fetchone() is not None
        enabled = google_settings(public_origin(), db=db) is not None
        policy = _load_org_policy(db)
        primary_row = db.execute(
            "SELECT google_subject IS NOT NULL AS linked FROM owner WHERE id = 1"
        ).fetchone()
        stats = db.execute(
            """SELECT (SELECT count(*) FILTER (WHERE enabled) FROM job_boards)::int AS boards_enabled,
                      (SELECT count(*) FROM matchable_jobs)::int AS live_jobs"""
        ).fetchone() or {}
    mode = policy.get("mode") or "owner_only"
    primary_linked = bool(primary_row and primary_row["linked"])
    return {
        "owner": owner,
        "setup_available": not has_owner,
        "registration_enabled": (not has_owner) or mode != "owner_only",
        "google_enabled": enabled,
        "google_sign_in": enabled and (
            mode != "owner_only"
            or not has_owner
            or primary_linked
            or bool(owner and owner["google_linked"])
        ),
        "auth_policy": {
            "mode": mode,
            "allowed_domain": policy.get("allowed_domain") or "",
        },
        "telemetry": {
            "live_jobs": int(stats.get("live_jobs") or 0),
            "boards_enabled": int(stats.get("boards_enabled") or 0),
            "ws_ready": True,
        },
        "local_docs": public_origin().startswith("http:"),
    }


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


@router.post("/api/auth/register", dependencies=SAME_ORIGIN, status_code=201)
def register_member(data: MemberRegister, request: Request, response: Response):
    try:
        email = normalize_email(data.email)
    except ValueError:
        raise HTTPException(400, "Enter a valid email address") from None
    with connect() as db:
        owner_lock(db)
        total = db.execute("SELECT count(*) AS c FROM owner").fetchone()["c"]
        if total > 0:
            policy = _load_org_policy(db)
            mode = policy.get("mode") or "owner_only"
            allowed_emails = {str(e).strip().lower() for e in (policy.get("allowed_emails") or []) if str(e).strip()}
            if mode == "owner_only":
                raise HTTPException(403, "Workspace sign-up is restricted by the administrator.")
            if mode == "invite_only" and email not in allowed_emails:
                raise HTTPException(403, "Your email is not on this organization's invite list.")
            if mode == "domain_only":
                domain = (policy.get("allowed_domain") or "").strip().lower().lstrip("@")
                if email not in allowed_emails and (not domain or email.rsplit("@", 1)[-1] != domain):
                    raise HTTPException(403, f"Registration is restricted to @{domain or 'organization'} emails.")
        if db.execute("SELECT 1 FROM owner WHERE email = %s", (email,)).fetchone():
            raise HTTPException(409, "An account with this email already exists. Sign in instead.")
        role = "admin" if total == 0 else "member"
        display_name = (data.display_name or "").strip() or None
        created = db.execute(
            "INSERT INTO owner (email, password_hash, role, display_name) VALUES (%s, %s, %s, %s) RETURNING id",
            (email, password_hash(data.password), role, display_name),
        ).fetchone()
        member_id = created["id"]
        from psycopg.types.json import Jsonb
        db.execute(
            "INSERT INTO preferences (owner_id, settings) VALUES (%s, %s) ON CONFLICT (owner_id) DO NOTHING",
            (member_id, Jsonb({"min_match_score": 60, "automation_mode": "review"})),
        )
        db.execute(
            """INSERT INTO security_audit_logs (owner_id, event_type, actor, status, details)
               VALUES (%s, 'auth.member_registered', %s, 'ok', %s)""",
            (member_id, email, Jsonb({"email": email, "role": role, "method": "password"})),
        )
        token = issue_session(db, request, member_id, "password")
    set_session_cookie(response, token)
    return {"id": member_id, "email": email, "role": role}


@router.post("/api/auth/google/start", dependencies=SAME_ORIGIN)
def begin_google(request: Request, response: Response):
    state, browser_token, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    digest = cookie_digest(request)
    with connect() as db:
        config = google_settings(public_origin(), db=db)
        if config is None:
            raise HTTPException(503, "Google sign-in is not configured")
        owner_lock(db)
        db.execute("DELETE FROM google_login_flows WHERE expires_at <= now()")
        count = db.execute("SELECT count(*) AS count FROM google_login_flows").fetchone()["count"]
        if count >= 64:
            raise HTTPException(429, "Too many sign-in attempts. Try again in five minutes")
        owner = None
        if digest is not None:
            sess = db.execute(
                "SELECT owner_id FROM sessions WHERE token_digest = %s AND expires_at > now()",
                (digest,),
            ).fetchone()
            if sess:
                owner = db.execute("SELECT id, email, google_subject FROM owner WHERE id = %s", (sess["owner_id"],)).fetchone()
        link_digest = None
        if owner and not owner["google_subject"]:
            if not recent_password_session(db, digest, owner_id=owner["id"]):
                raise HTTPException(403, "Sign in with your password before connecting Google")
            link_digest = digest
        db.execute(
            """INSERT INTO google_login_flows
               (state_digest, browser_digest, nonce, verifier, link_session_digest, expires_at)
               VALUES (%s, %s, %s, %s, %s, now() + interval '5 minutes')""",
            (session_digest(state), session_digest(browser_token), nonce, verifier, link_digest),
        )
    response.set_cookie(BROWSER_COOKIE, browser_token, max_age=300, path="/",
                        secure=public_origin().startswith("https:"), httponly=True, samesite="lax")
    return {"url": authorization_url(config, state, nonce, verifier)}


def recent_password_session(db, digest, owner_id: int | None = None):
    if owner_id is None:
        return db.execute(
            """SELECT 1 FROM sessions WHERE token_digest = %s
               AND auth_method = 'password' AND expires_at > now()
               AND created_at >= now() - interval '5 minutes' FOR UPDATE""",
            (digest,),
        ).fetchone() is not None
    return db.execute(
        """SELECT 1 FROM sessions WHERE token_digest = %s AND owner_id = %s
           AND auth_method = 'password' AND expires_at > now()
           AND created_at >= now() - interval '5 minutes' FOR UPDATE""",
        (digest, owner_id),
    ).fetchone() is not None


def google_redirect(result, detail: str = ""):
    if result == "ok":
        target = "/workspace/"
    else:
        suffix = f"&reason={detail}" if detail else ""
        target = f"/?auth={result}{suffix}"
    response = RedirectResponse(target, status_code=303)
    response.delete_cookie(BROWSER_COOKIE, path="/",
                           secure=public_origin().startswith("https:"), httponly=True, samesite="lax")
    response.delete_cookie(BROWSER_COOKIE, path=CALLBACK_PATH,
                           secure=public_origin().startswith("https:"), httponly=True, samesite="lax")
    return response


@router.get(CALLBACK_PATH, include_in_schema=False)
def google_callback(request: Request):
    state = request.query_params.get("state", "")
    browser_digest = cookie_digest(request, BROWSER_COOKIE)
    if not TOKEN.fullmatch(state):
        LOG.warning("Google callback rejected: invalid state token")
        return google_redirect("failed", "bad_state")
    with connect() as db:
        config = google_settings(public_origin(), db=db)
        if config is None:
            LOG.warning("Google callback rejected: OAuth settings unavailable")
            return google_redirect("failed", "not_configured")
        policy = _load_org_policy(db)
        flow = db.execute(
            """DELETE FROM google_login_flows
               WHERE state_digest = %s
                 AND (%s::bytea IS NULL OR browser_digest = %s::bytea)
                 AND expires_at > now()
               RETURNING nonce, verifier, link_session_digest""",
            (session_digest(state), browser_digest, browser_digest),
        ).fetchone()
    code = request.query_params.get("code", "")
    if not flow:
        LOG.warning("Google callback rejected: flow missing, expired, or browser cookie mismatch")
        return google_redirect("failed", "flow_expired")
    if "error" in request.query_params or not 1 <= len(code) <= 2048:
        LOG.warning("Google callback rejected: provider error=%s", request.query_params.get("error"))
        return google_redirect("failed", "provider_error")
    try:
        email, subject = exchange_identity(config, code, flow, policy=policy)
    except ValueError as exc:
        msg = str(exc)
        LOG.warning("Google callback token verification failed: %s", msg)
        code_reason = "policy_blocked" if ("policy" in msg.lower() or "invite" in msg.lower() or "workspace" in msg.lower() or "@" in msg) else "exchange_failed"
        return google_redirect("failed", code_reason)

    with connect() as db:
        owner_lock(db)
        existing = db.execute(
            "SELECT id, email, google_subject FROM owner WHERE google_subject = %s OR email = %s FOR UPDATE",
            (subject, email),
        ).fetchone()
        link_digest = flow["link_session_digest"]
        if existing is None:
            total_owners = db.execute("SELECT count(*) AS c FROM owner").fetchone()["c"]
            role = "admin" if total_owners == 0 else "member"
            created = db.execute(
                "INSERT INTO owner (email, google_subject, role) VALUES (%s, %s, %s) RETURNING id",
                (email, subject, role),
            ).fetchone()
            target_owner_id = created["id"]
            db.execute("DELETE FROM owner_setup WHERE id = 1 AND email = %s", (email,))
            from psycopg.types.json import Jsonb
            db.execute(
                """INSERT INTO preferences (owner_id, settings)
                   VALUES (%s, %s) ON CONFLICT (owner_id) DO NOTHING""",
                (target_owner_id, Jsonb({"min_match_score": 60, "automation_mode": "review"})),
            )
            db.execute(
                """INSERT INTO security_audit_logs (owner_id, event_type, actor, status, details)
                   VALUES (%s, 'auth.member_provisioned', %s, 'ok', %s)""",
                (target_owner_id, email, Jsonb({"email": email, "role": role, "method": "google_sso"})),
            )
        elif existing["google_subject"] == subject:
            target_owner_id = existing["id"]
            if existing["email"] != email:
                db.execute("UPDATE owner SET email = %s WHERE id = %s", (email, target_owner_id))
        elif not existing["google_subject"] and existing["email"] == email:
            if link_digest is None or not recent_password_session(db, link_digest, owner_id=existing["id"]):
                LOG.warning("Google callback rejected: password session older than 5 minutes")
                return google_redirect("failed", "password_window_expired")
            target_owner_id = existing["id"]
            db.execute("UPDATE owner SET google_subject = %s WHERE id = %s", (subject, target_owner_id))
            db.execute("DELETE FROM sessions WHERE token_digest = %s", (link_digest,))
        else:
            LOG.warning("Google callback rejected: account/subject mismatch")
            return google_redirect("failed", "account_mismatch")
        token = issue_session(db, request, target_owner_id, "google")
    response = google_redirect("ok")
    set_session_cookie(response, token)
    return response
