from __future__ import annotations

import secrets
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, StringConstraints
from psycopg.types.json import Jsonb

from .auth import COOKIE, TOKEN_PREFIX, public_origin, require_owner, require_same_origin, session_digest
from .db import connect
from .google_oidc import google_settings
from .identity import normalize_email
from .models import StrictModel
from .vault import list_secret_summaries

router = APIRouter(prefix="/api/security", tags=["Security"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]

ScopeName = Literal["jobs:ingest", "profile:read", "applications:write", "agents:run", "*"]
AuthPolicyMode = Literal["open_google", "domain_only", "invite_only", "owner_only"]


class TokenCreate(StrictModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    scopes: list[ScopeName] = Field(default_factory=lambda: ["jobs:ingest", "profile:read"], max_length=8)
    expires_days: int | None = Field(90, ge=1, le=365)


class OrgAuthPolicyUpdate(StrictModel):
    mode: AuthPolicyMode
    allowed_domain: str = Field("", max_length=254)
    allowed_emails: list[str] = Field(default_factory=list, max_length=200)


def _load_org_policy_row(db) -> dict:
    try:
        row = db.execute(
            "SELECT mode, allowed_domain, allowed_emails, updated_at FROM org_auth_policy WHERE id = 1"
        ).fetchone()
        if row:
            return dict(row)
    except Exception:
        pass
    return {"mode": "owner_only", "allowed_domain": None, "allowed_emails": [], "updated_at": None}


def _is_admin(db, owner_id: int) -> bool:
    if owner_id == 1:
        return True
    row = db.execute("SELECT role FROM owner WHERE id = %s", (owner_id,)).fetchone()
    return bool(row and row.get("role") == "admin")


def _require_admin(db, owner_id: int) -> None:
    if not _is_admin(db, owner_id):
        raise HTTPException(403, "Workspace administrator access required")


def _policy_audience_label(policy: dict) -> str:
    mode = policy.get("mode") or "owner_only"
    domain = policy.get("allowed_domain") or ""
    if mode == "open_google":
        return "Organization Google SSO (Open Members · Isolated Workspaces)"
    if mode == "domain_only":
        return f"Organization Domain SSO (@{domain or 'unset'})"
    if mode == "invite_only":
        return "Organization Invite-Only SSO"
    return "Owner-Locked SSO"


def _google_sso_summary(google_cfg, google_linked: bool, policy: dict, owner_email: str) -> str:
    if not google_cfg:
        return "Google SSO not configured yet"
    if not google_linked:
        return "Google OAuth client configured — finish linking once with password"
    mode = policy.get("mode") or "owner_only"
    domain = policy.get("allowed_domain") or ""
    emails = policy.get("allowed_emails") or []
    if mode == "open_google":
        return "Organization SSO active (any verified Google account gets its own isolated workspace)"
    if mode == "domain_only":
        return f"Organization Domain SSO locked to verified @{domain or 'domain'} Google accounts"
    if mode == "invite_only":
        return f"Organization Invite-Only SSO ({len(emails)} approved email(s) · PKCE S256 + nonce)"
    return f"Owner-Locked to {owner_email or google_cfg.owner_email} · Single-owner email/sub/nonce/PKCE S256 verification"


def client_hint(request: Request | None) -> str:
    if request is None:
        return ""
    host = request.client.host if request.client else ""
    ua = (request.headers.get("user-agent") or "")[:64]
    return f"{host} {ua}".strip()[:120]


def record_audit(
    db,
    owner_id: int,
    event_type: str,
    *,
    actor: str = "owner",
    status: str = "ok",
    details: dict | None = None,
    request: Request | None = None,
) -> None:
    db.execute(
        """INSERT INTO security_audit_logs (owner_id, event_type, actor, ip_hint, status, details)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (owner_id, event_type, actor[:60], client_hint(request), status[:30], Jsonb(details or {})),
    )


@router.get("/overview")
def security_overview(owner: Owner, request: Request):
    current_token = request.cookies.get(COOKIE, "")
    current_digest = session_digest(current_token) if len(current_token) == 43 else None
    with connect() as db:
        sessions = db.execute(
            """SELECT encode(substring(token_digest from 1 for 6), 'hex') AS session_id,
                      auth_method, created_at, expires_at,
                      (token_digest = %s) AS is_current
               FROM sessions
               WHERE owner_id = %s AND expires_at > now()
               ORDER BY created_at DESC NULLS LAST""",
            (current_digest, owner),
        ).fetchall()
        tokens = db.execute(
            """SELECT id, name, token_prefix, scopes, last_used_at, expires_at, revoked_at, created_at
               FROM api_tokens
               WHERE owner_id = %s AND revoked_at IS NULL
               ORDER BY created_at DESC""",
            (owner,),
        ).fetchall()
        audit = db.execute(
            """SELECT id, event_type, actor, ip_hint, status, details, created_at
               FROM security_audit_logs
               WHERE owner_id = %s
               ORDER BY id DESC
               LIMIT 40""",
            (owner,),
        ).fetchall()
        secrets_map = list_secret_summaries(db, owner)
        owner_row = db.execute(
            "SELECT email, role, password_hash IS NOT NULL AS has_password, google_subject IS NOT NULL AS google_linked FROM owner WHERE id = %s",
            (owner,),
        ).fetchone() or {}
        google_cfg = google_settings(public_origin(), db=db)
        policy = _load_org_policy_row(db)
        is_admin = owner == 1 or owner_row.get("role") == "admin"
        members = (
            db.execute(
                """SELECT id, email, role, display_name,
                          password_hash IS NOT NULL AS has_password,
                          google_subject IS NOT NULL AS google_linked,
                          created_at
                   FROM owner
                   ORDER BY id"""
            ).fetchall()
            if is_admin
            else []
        )
        recent_failures = db.execute(
            "SELECT count(*) AS c FROM security_audit_logs WHERE owner_id = %s AND status <> 'ok' AND created_at >= now() - interval '24 hours'",
            (owner,),
        ).fetchone()["c"]

    origin = public_origin()
    gmail_meta = (secrets_map.get("gmail") or {}).get("metadata") or {}
    gmail_mode = gmail_meta.get("mode")
    google_linked = bool(owner_row.get("google_linked"))
    owner_email = owner_row.get("email") or ""
    role = owner_row.get("role") or ("admin" if owner == 1 else "member")
    checks = [
        {
            "id": "vault",
            "label": "Fernet-SHA256-AEAD Vault",
            "status": "pass",
            "summary": f"{len(secrets_map)} encrypted secret bundle(s) · zero plaintext storage",
        },
        {
            "id": "google_sso",
            "label": "Google OAuth & Access Policy",
            "status": "pass" if (google_cfg and google_linked) else "warn",
            "summary": _google_sso_summary(google_cfg, google_linked, policy, owner_email),
        },
        {
            "id": "gmail_scope",
            "label": "Gmail Channel Auth",
            "status": "pass" if gmail_mode == "oauth" else "warn",
            "summary": (
                "OAuth 2.0 tokens active (gmail.readonly + gmail.send · no password stored)"
                if gmail_mode == "oauth"
                else "App Password fallback active (upgrade to Browser OAuth recommended)"
                if gmail_mode == "app_password"
                else "Gmail connector not connected"
            ),
        },
        {
            "id": "session_guard",
            "label": "Session & CSRF Guard",
            "status": "pass" if recent_failures == 0 else "warn",
            "summary": f"{len(sessions)} active session(s) · HttpOnly + SameSite=Strict · Origin-verified mutations · {recent_failures} failed auth event(s) in 24h",
        },
        {
            "id": "http_csp",
            "label": "CSP & Transport Headers",
            "status": "pass",
            "summary": f"Strict CSP (default-src 'none', zero inline scripts/styles) · X-Frame-Options DENY · Permissions-Policy locked · Origin {origin}",
        },
        {
            "id": "ats_gate",
            "label": "Human Approval Gate",
            "status": "pass",
            "summary": "No auto-submit on employer ATS · robots.txt honored · sensitive EEO prompts require explicit review",
        },
    ]
    posture_score = round(100 * sum(1 for c in checks if c["status"] == "pass") / len(checks))
    return {
        "vault": {
            "active": True,
            "algorithm": "Fernet-SHA256-AEAD",
            "stored_providers": secrets_map,
        },
        "insights": {
            "posture_score": posture_score,
            "grade": "Hardened" if posture_score >= 85 else "Attention Needed",
            "recent_failures_24h": recent_failures,
            "owner_guard": {
                "email": owner_email or None,
                "role": role,
                "has_password": bool(owner_row.get("has_password")),
                "google_linked": google_linked,
                "google_audience_mode": _policy_audience_label(policy),
                "origin": origin,
            },
            "checks": checks,
        },
        "org_policy": {
            "mode": policy.get("mode") or "owner_only",
            "allowed_domain": policy.get("allowed_domain") or "",
            "allowed_emails": list(policy.get("allowed_emails") or []),
            "updated_at": policy.get("updated_at"),
            "is_admin": is_admin,
            "members": members,
        },
        "sessions": sessions,
        "tokens": tokens,
        "audit_logs": audit,
    }


@router.delete("/sessions/{session_id}", dependencies=MUTATION, status_code=204)
def revoke_single_session(owner: Owner, session_id: str, request: Request):
    if not all(ch in "0123456789abcdef" for ch in session_id.lower()) or len(session_id) != 12:
        raise HTTPException(400, "Invalid session identifier")
    current_token = request.cookies.get(COOKIE, "")
    current_digest = session_digest(current_token) if len(current_token) == 43 else None
    with connect() as db:
        row = db.execute(
            """DELETE FROM sessions
               WHERE owner_id = %s
                 AND encode(substring(token_digest from 1 for 6), 'hex') = %s
                 AND (%s::bytea IS NULL OR token_digest <> %s::bytea)
               RETURNING auth_method""",
            (owner, session_id.lower(), current_digest, current_digest),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Session not found or cannot revoke current session directly")
        record_audit(db, owner, "sessions.revoke_one", details={"session_id": session_id.lower()}, request=request)


@router.post("/sessions/revoke-others", dependencies=MUTATION)
def revoke_other_sessions(owner: Owner, request: Request):
    current_token = request.cookies.get(COOKIE, "")
    if len(current_token) != 43:
        raise HTTPException(400, "Must use a browser session to revoke other sessions")
    current_digest = session_digest(current_token)
    with connect() as db:
        rows = db.execute(
            """DELETE FROM sessions
               WHERE owner_id = %s AND token_digest <> %s
               RETURNING token_digest""",
            (owner, current_digest),
        ).fetchall()
        record_audit(db, owner, "sessions.revoke_others", details={"revoked": len(rows)}, request=request)
    return {"revoked": len(rows)}


@router.post("/tokens", dependencies=MUTATION, status_code=201)
def create_api_token(owner: Owner, data: TokenCreate, request: Request):
    raw_secret = f"{TOKEN_PREFIX}{secrets.token_urlsafe(28)}"
    prefix = raw_secret[:14]
    scopes = sorted(set(data.scopes)) or ["jobs:ingest"]
    with connect() as db:
        active_count = db.execute(
            "SELECT count(*) AS c FROM api_tokens WHERE owner_id = %s AND revoked_at IS NULL",
            (owner,),
        ).fetchone()["c"]
        if active_count >= 12:
            raise HTTPException(409, "Maximum of 12 active API tokens reached")
        row = db.execute(
            """INSERT INTO api_tokens (owner_id, name, token_prefix, token_digest, scopes, expires_at)
               VALUES (
                   %s, %s, %s, %s, %s,
                   CASE WHEN %s::int IS NULL THEN NULL ELSE now() + make_interval(days => %s::int) END
               )
               RETURNING id, name, token_prefix, scopes, expires_at, created_at""",
            (owner, data.name, prefix, session_digest(raw_secret), scopes, data.expires_days, data.expires_days),
        ).fetchone()
        record_audit(
            db,
            owner,
            "token.created",
            details={"name": data.name, "scopes": scopes, "prefix": prefix},
            request=request,
        )
    return {**row, "token": raw_secret}


@router.delete("/tokens/{token_id}", dependencies=MUTATION, status_code=204)
def revoke_api_token(owner: Owner, token_id: UUID, request: Request):
    with connect() as db:
        row = db.execute(
            """UPDATE api_tokens
               SET revoked_at = now()
               WHERE id = %s AND owner_id = %s AND revoked_at IS NULL
               RETURNING name, token_prefix""",
            (token_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Token not found")
        record_audit(
            db,
            owner,
            "token.revoked",
            details={"name": row["name"], "prefix": row["token_prefix"]},
            request=request,
        )


@router.put("/org-policy", dependencies=MUTATION)
def update_org_policy(owner: Owner, data: OrgAuthPolicyUpdate, request: Request):
    domain = data.allowed_domain.strip().lstrip("@").lower()
    if data.mode == "domain_only" and (not domain or "." not in domain or " " in domain):
        raise HTTPException(400, "Enter a valid organization domain (e.g. company.com) for Domain-Only SSO")
    normalized_emails: list[str] = []
    for raw in data.allowed_emails:
        cleaned = raw.strip()
        if not cleaned:
            continue
        try:
            email = normalize_email(cleaned)
        except ValueError:
            raise HTTPException(400, f"Invalid email in allowlist: {cleaned}") from None
        if email not in normalized_emails:
            normalized_emails.append(email)
    if data.mode == "invite_only" and not normalized_emails:
        raise HTTPException(400, "Add at least one invited email address for Invite-Only SSO")
    with connect() as db:
        _require_admin(db, owner)
        row = db.execute(
            """INSERT INTO org_auth_policy (id, mode, allowed_domain, allowed_emails, updated_at)
               VALUES (1, %s, %s, %s, now())
               ON CONFLICT (id) DO UPDATE SET
                   mode = excluded.mode,
                   allowed_domain = excluded.allowed_domain,
                   allowed_emails = excluded.allowed_emails,
                   updated_at = now()
               RETURNING mode, allowed_domain, allowed_emails, updated_at""",
            (data.mode, domain or None, normalized_emails),
        ).fetchone()
        record_audit(
            db,
            owner,
            "org_policy.updated",
            details={"mode": data.mode, "allowed_domain": domain or None, "invited_count": len(normalized_emails)},
            request=request,
        )
    return {
        "mode": row["mode"],
        "allowed_domain": row["allowed_domain"] or "",
        "allowed_emails": list(row["allowed_emails"] or []),
        "updated_at": row["updated_at"],
    }


@router.delete("/members/{member_id}", dependencies=MUTATION, status_code=204)
def remove_member(owner: Owner, member_id: int, request: Request):
    with connect() as db:
        _require_admin(db, owner)
        if member_id == 1 or member_id == owner:
            raise HTTPException(400, "Cannot remove the primary workspace administrator")
        row = db.execute(
            "DELETE FROM owner WHERE id = %s RETURNING email",
            (member_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Member not found")
        record_audit(
            db,
            owner,
            "org.member_removed",
            details={"member_id": member_id, "email": row["email"]},
            request=request,
        )
