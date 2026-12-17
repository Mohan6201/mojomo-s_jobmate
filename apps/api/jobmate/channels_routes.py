from __future__ import annotations

import hmac
import logging
import os
import re
import secrets
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field, StringConstraints
import requests

from .auth import public_origin, require_owner, require_same_origin, session_digest
from .channels.gmail import (
    GMAIL_SCOPES,
    save_gmail_app_password,
    save_gmail_oauth,
    send_email_message,
    sync_gmail_job_alerts,
    sync_recruiter_inbox,
)
from .channels.india_feeds import (
    save_adzuna_config,
    save_serpapi_config,
    sync_adzuna_india_jobs,
    sync_serpapi_google_jobs,
)
from .channels.referral_parser import ingest_referral_messages
from .channels.telegram import (
    _tg_call,
    handle_telegram_callback,
    save_telegram_config,
    send_telegram_alert,
    sync_telegram_actions,
    sync_telegram_pair,
)
from .channels.whatsapp import save_whatsapp_config, send_whatsapp_alert, verify_meta_signature
from .db import connect
from .google_oidc import AUTH_URL, TOKEN_URL
from .llm import (
    DEFAULT_MODELS,
    complete_text,
    is_transient_gemini_error,
    normalize_gemini_model,
    resolve_llm_config,
    verify_gemini_api_key,
)
from .matches import current_inputs, rebuild_unscored
from .models import StrictModel
from .routes_store import rebuild_routes
from .security_routes import record_audit
from .vault import delete_secret, load_secret, mask_secret, save_secret

router = APIRouter(prefix="/api/channels", tags=["Channels & AI"])
LOG = logging.getLogger("jobmate.channels")
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]

GMAIL_OAUTH_CALLBACK = "/api/channels/gmail/oauth/callback"


class LlmConfigIn(StrictModel):
    provider: Literal["gemini", "openai", "groq", "openrouter", "anthropic", "ollama", "openai_compatible"]
    api_key: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] = ""
    model: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    base_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=250)] = ""
    skip_verify: bool = False


class TelegramConfigIn(StrictModel):
    bot_token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=200)]
    chat_id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] = ""
    enabled: bool = True


class WhatsAppConfigIn(StrictModel):
    mode: Literal["meta_cloud", "twilio"] = "meta_cloud"
    to_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=6, max_length=30)]
    phone_number_id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""
    access_token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)] = ""
    twilio_sid: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    twilio_token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    from_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    webhook_verify_token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    app_secret: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    enabled: bool = True


class GmailAppPasswordIn(StrictModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=200)]
    app_password: Annotated[str, StringConstraints(strip_whitespace=True, min_length=12, max_length=64)]
    enabled: bool = True


class TestAlertIn(StrictModel):
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)] = "Jobmate live channel verification"
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)] = (
        "Your Jobmate First-Applicant Radar alert channel is connected and working cleanly."
    )


class ReferralIngestIn(StrictModel):
    raw_text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=15, max_length=25000)]
    source_channel: Literal["telegram_referral", "whatsapp_referral", "channel_paste"] = "channel_paste"


class AdzunaConfigIn(StrictModel):
    app_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    app_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=160)]
    enabled: bool = True


class SerpApiConfigIn(StrictModel):
    api_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=12, max_length=160)]
    enabled: bool = True


# ---------------------------------------------------------------------------
# LLM AI Router Vault
# ---------------------------------------------------------------------------

@router.get("/llm")
def get_llm_status(owner: Owner):
    with connect() as db:
        _, meta = load_secret(db, owner, "llm")
        effective = resolve_llm_config(db, owner)
    return {
        "configured": effective is not None,
        "source": "vault" if meta else ("env" if effective else "fallback"),
        "provider": effective["provider"] if effective else None,
        "model": effective["model"] if effective else None,
        "masked_hint": meta.get("masked_hint", ""),
        "default_models": DEFAULT_MODELS,
    }


@router.put("/llm", dependencies=MUTATION)
def save_llm_config(owner: Owner, data: LlmConfigIn, request: Request):
    clean_key = data.api_key.strip().strip('"').strip("'")
    if data.provider != "ollama" and not clean_key:
        raise HTTPException(422, "API key is required for this provider")
    model = data.model or DEFAULT_MODELS[data.provider]
    if data.provider == "gemini":
        model = normalize_gemini_model(model)
    cfg = {
        "provider": data.provider,
        "api_key": clean_key,
        "model": model,
        "base_url": data.base_url,
    }
    if data.skip_verify:
        model_used = f"{data.provider}/{model} (saved directly without live probe)"
    elif data.provider == "gemini":
        key_valid = False
        key_err: ValueError | None = None
        try:
            verify_gemini_api_key(clean_key)
            key_valid = True
        except ValueError as exc:
            key_err = exc
            LOG.warning("Gemini key list check returned %s", str(exc)[:180])
            if "API_KEY_INVALID" in str(exc) or "API key not valid" in str(exc):
                raise HTTPException(422, f"Provider check failed: {exc}") from None

        try:
            _, model_used = complete_text(
                "Reply OK.",
                system="Verification check.",
                config={**cfg, "base_url": cfg["base_url"]},
                timeout=8,
                allow_fallback=True,
            )
        except ValueError as exc:
            msg = str(exc)
            LOG.warning("Gemini probe check returned (key_valid=%s): %s", key_valid, msg[:220])
            if "API_KEY_INVALID" in msg or "API key not valid" in msg:
                raise HTTPException(422, f"Provider check failed: {msg}") from None
            if is_transient_gemini_error(exc) or "timeout" in msg.lower() or "timed out" in msg.lower():
                model_used = f"gemini/{model} (key saved; Google API currently high demand)"
            elif key_valid:
                model_used = f"gemini/{model} (API key verified)"
            else:
                raise HTTPException(422, f"Provider check failed: {key_err or exc}") from None
    else:
        try:
            _, model_used = complete_text(
                "Reply with exactly OK.",
                system="Verification check.",
                config={**cfg, "base_url": cfg["base_url"]},
                timeout=12,
                allow_fallback=False,
            )
        except ValueError as exc:
            LOG.warning("LLM probe check failed for %s: %s", data.provider, str(exc)[:180])
            raise HTTPException(422, f"Provider check failed: {exc}") from None

    with connect() as db:
        hint = f"{data.provider}/{model}" + (f" ({mask_secret(clean_key)})" if clean_key else "")
        save_secret(
            db,
            owner,
            "llm",
            cfg,
            masked_hint=hint,
            metadata={"provider": data.provider, "model": model},
        )
        record_audit(db, owner, "llm.configured", details={"model": model_used}, request=request)
    LOG.info("Saved LLM configuration for owner=%s (%s)", owner, model_used)
    return {"configured": True, "provider": data.provider, "model": model, "verified_with": model_used}


@router.post("/llm/test", dependencies=MUTATION)
def test_saved_llm(owner: Owner):
    with connect() as db:
        cfg = resolve_llm_config(db, owner)
    if not cfg:
        raise HTTPException(422, "No LLM key saved yet")
    try:
        reply, model_used = complete_text(
            "Reply with exactly OK.",
            system="Connection check.",
            config=cfg,
            timeout=14,
            allow_fallback=True,
        )
    except ValueError as exc:
        raise HTTPException(422, f"LLM connection check failed: {exc}") from None
    return {"ok": True, "model_used": model_used, "reply": reply[:60]}


@router.delete("/llm", dependencies=MUTATION, status_code=204)
def remove_llm_config(owner: Owner, request: Request):
    with connect() as db:
        delete_secret(db, owner, "llm")
        record_audit(db, owner, "llm.removed", request=request)


# ---------------------------------------------------------------------------
# Telegram Bot
# ---------------------------------------------------------------------------

@router.put("/telegram", dependencies=MUTATION)
def configure_telegram(owner: Owner, data: TelegramConfigIn, request: Request):
    try:
        with connect() as db:
            meta = save_telegram_config(db, owner, data.bot_token, data.chat_id, data.enabled)
            record_audit(db, owner, "telegram.configured", details={"bot": meta.get("bot_username")}, request=request)
        return meta
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/telegram/sync-pair", dependencies=MUTATION)
def pair_telegram(owner: Owner, request: Request):
    try:
        with connect() as db:
            meta = sync_telegram_pair(db, owner)
            record_audit(db, owner, "telegram.paired", details={"chat_hint": meta.get("chat_id_hint")}, request=request)
        return meta
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/telegram/sync-actions", dependencies=MUTATION)
def sync_telegram_button_actions(owner: Owner, request: Request):
    try:
        with connect() as db:
            res = sync_telegram_actions(db, owner)
            record_audit(db, owner, "telegram.actions_synced", details=res, request=request)
        return res
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/telegram/test", dependencies=MUTATION)
def test_telegram(owner: Owner, data: TestAlertIn):
    with connect() as db:
        res = send_telegram_alert(db, owner, subject=data.subject, body=data.body)
    if res["status"] != "sent":
        raise HTTPException(422, res.get("reason") or res.get("error") or "Telegram send failed")
    return res


@router.delete("/telegram", dependencies=MUTATION, status_code=204)
def disconnect_telegram(owner: Owner, request: Request):
    with connect() as db:
        delete_secret(db, owner, "telegram")
        record_audit(db, owner, "telegram.disconnected", request=request)


@router.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    body = await request.json()
    with connect() as db:
        secret, meta = load_secret(db, 1, "telegram")
        if not secret or not secret.get("webhook_secret"):
            raise HTTPException(404, "Telegram webhook not configured")
        if x_telegram_bot_api_secret_token != secret["webhook_secret"]:
            raise HTTPException(403, "Invalid Telegram secret header")
        msg = body.get("message") or {}
        chat = msg.get("chat") or {}
        if chat.get("id") and (secret.get("pair_code", "") in (msg.get("text") or "")):
            secret["chat_id"] = str(chat["id"])
            save_secret(
                db,
                1,
                "telegram",
                secret,
                masked_hint=meta.get("masked_hint", ""),
                metadata={**meta.get("metadata", {}), "paired": True},
            )
            record_audit(db, 1, "telegram.webhook_paired", actor="telegram", request=request)
        elif body.get("callback_query"):
            outcome = handle_telegram_callback(
                db,
                1,
                body["callback_query"],
                bot_token=secret.get("bot_token", ""),
            )
            record_audit(db, 1, "telegram.callback_action", actor="telegram", details=outcome, request=request)
        else:
            inbound = body.get("message") or body.get("channel_post") or {}
            text = (inbound.get("text") or inbound.get("caption") or "").strip()
            if text and not text.startswith("/start"):
                res = ingest_referral_messages(db, 1, text, source_channel="telegram_referral")
                record_audit(db, 1, "telegram.referral_ingested", actor="telegram", details={"ingested": res["ingested"]}, request=request)
                chat_id = str((inbound.get("chat") or {}).get("id") or "")
                if chat_id and res["ingested"] > 0 and secret.get("bot_token"):
                    try:
                        _tg_call(
                            secret["bot_token"],
                            "sendMessage",
                            {"chat_id": chat_id, "text": f"Ingested {res['ingested']} referral job(s) into Jobmate & drafted outreach."},
                        )
                    except Exception:
                        pass
    return {"ok": True}


# ---------------------------------------------------------------------------
# WhatsApp Cloud API / Twilio
# ---------------------------------------------------------------------------

@router.put("/whatsapp", dependencies=MUTATION)
def configure_whatsapp(owner: Owner, data: WhatsAppConfigIn, request: Request):
    try:
        with connect() as db:
            meta = save_whatsapp_config(db, owner, **data.model_dump())
            record_audit(db, owner, "whatsapp.configured", details={"mode": data.mode}, request=request)
        return meta
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/whatsapp/test", dependencies=MUTATION)
def test_whatsapp(owner: Owner, data: TestAlertIn):
    with connect() as db:
        res = send_whatsapp_alert(db, owner, subject=data.subject, body=data.body)
    if res["status"] != "sent":
        raise HTTPException(422, res.get("reason") or res.get("error") or "WhatsApp send failed")
    return res


@router.delete("/whatsapp", dependencies=MUTATION, status_code=204)
def disconnect_whatsapp(owner: Owner, request: Request):
    with connect() as db:
        delete_secret(db, owner, "whatsapp")
        record_audit(db, owner, "whatsapp.disconnected", request=request)


@router.get("/whatsapp/webhook")
def whatsapp_verify(request: Request):
    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token", "")
    challenge = request.query_params.get("hub.challenge", "")
    with connect() as db:
        secret, _ = load_secret(db, 1, "whatsapp")
    if mode == "subscribe" and secret and token and token == secret.get("webhook_verify_token"):
        return int(challenge) if challenge.isdigit() else challenge
    raise HTTPException(403, "Invalid WhatsApp verification token")


@router.post("/whatsapp/webhook")
async def whatsapp_webhook(request: Request, x_hub_signature_256: str | None = Header(default=None)):
    raw = await request.body()
    ctype = (request.headers.get("content-type") or "").casefold()
    texts: list[str] = []
    if "application/json" in ctype:
        import json as _json
        try:
            payload = _json.loads(raw.decode("utf-8", "ignore") or "{}")
            for entry in payload.get("entry") or []:
                for chg in entry.get("changes") or []:
                    for msg in (chg.get("value") or {}).get("messages") or []:
                        t = ((msg.get("text") or {}).get("body") or "").strip()
                        if t:
                            texts.append(t)
        except Exception:
            pass
    elif "application/x-www-form-urlencoded" in ctype:
        from urllib.parse import parse_qs
        form = parse_qs(raw.decode("utf-8", "ignore"))
        t = (form.get("Body") or [""])[0].strip()
        if t:
            texts.append(t)

    with connect() as db:
        secret, _ = load_secret(db, 1, "whatsapp")
        if secret and secret.get("app_secret"):
            if not verify_meta_signature(secret["app_secret"], raw, x_hub_signature_256 or ""):
                raise HTTPException(403, "Invalid Meta webhook signature")
        ingested_total = 0
        for msg_text in texts[:5]:
            res = ingest_referral_messages(db, 1, msg_text, source_channel="whatsapp_referral")
            ingested_total += res["ingested"]
        if ingested_total > 0 and secret:
            try:
                send_whatsapp_alert(
                    db,
                    1,
                    subject=f"Ingested {ingested_total} WhatsApp referral role(s)",
                    body="Scored against your Chennai Hybrid/Onsite & Remote rules and prepared referral outreach drafts in Jobmate.",
                )
            except Exception:
                pass
        record_audit(db, 1, "whatsapp.webhook_event", actor="meta_whatsapp", details={"ingested": ingested_total}, request=request)
    return {"ok": True, "ingested": ingested_total}


# ---------------------------------------------------------------------------
# Gmail OAuth + App Password + Real-Time Job Alert Watcher
# ---------------------------------------------------------------------------

class GoogleOAuthClientIn(StrictModel):
    client_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=12, max_length=256)]
    client_secret: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=256)]


def _resolve_google_oauth_client(db, owner_id: int) -> tuple[str, str]:
    env_id = os.getenv("JOBMATE_GOOGLE_CLIENT_ID", "").strip()
    env_secret = os.getenv("JOBMATE_GOOGLE_CLIENT_SECRET", "").strip()
    if env_id and env_secret:
        return env_id, env_secret
    saved, _ = load_secret(db, owner_id, "google_oauth_app")
    if saved and saved.get("client_id") and saved.get("client_secret"):
        return saved["client_id"].strip(), saved["client_secret"].strip()
    if owner_id != 1:
        shared, _ = load_secret(db, 1, "google_oauth_app")
        if shared and shared.get("client_id") and shared.get("client_secret"):
            return shared["client_id"].strip(), shared["client_secret"].strip()
    return "", ""


def _clean_oauth_field(value: str, kind: str) -> str:
    raw = (value or "").strip().strip('",')
    if kind == "id":
        m = re.search(r'([0-9]+-[A-Za-z0-9_]+\.apps\.googleusercontent\.com)', raw)
        return m.group(1) if m else raw
    m = re.search(r'(GOCSPX-[A-Za-z0-9_-]+)', raw)
    if m:
        return m.group(1)
    if '":"' in raw:
        raw = raw.rsplit('":"', 1)[-1].strip('", ')
    return raw


def _verify_google_oauth_client(client_id: str, client_secret: str) -> None:
    try:
        res = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": "jobmate-preflight-check",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": public_origin() + GMAIL_OAUTH_CALLBACK,
            },
            timeout=6,
        )
        payload = res.json() if res.content else {}
    except Exception:
        return
    err = str(payload.get("error") or "")
    if err in {"invalid_client", "unauthorized_client"}:
        desc = payload.get("error_description") or err
        raise HTTPException(422, f"Google rejected OAuth Client ID / Secret: {desc}")


@router.put("/gmail/oauth/client", dependencies=MUTATION)
def configure_google_oauth_client(owner: Owner, data: GoogleOAuthClientIn, request: Request):
    with connect() as db:
        role_row = db.execute("SELECT role FROM owner WHERE id = %s", (owner,)).fetchone()
        if owner != 1 and (not role_row or role_row.get("role") != "admin"):
            raise HTTPException(403, "Only workspace administrators can update the shared Google OAuth client")
    clean_id = _clean_oauth_field(data.client_id, "id")
    clean_secret = _clean_oauth_field(data.client_secret, "secret")
    _verify_google_oauth_client(clean_id, clean_secret)
    with connect() as db:
        save_secret(
            db,
            owner,
            "google_oauth_app",
            {"client_id": clean_id, "client_secret": clean_secret},
            masked_hint=mask_secret(clean_id, 8, 6),
            metadata={"configured": True},
        )
        record_audit(db, owner, "gmail.oauth_client_saved", request=request)
    return {"oauth_ready": True, "redirect_uri": public_origin() + GMAIL_OAUTH_CALLBACK}


@router.put("/gmail/app-password", dependencies=MUTATION)
def configure_gmail_app_password(owner: Owner, data: GmailAppPasswordIn, request: Request):
    try:
        with connect() as db:
            meta = save_gmail_app_password(db, owner, data.email, data.app_password, data.enabled)
            record_audit(db, owner, "gmail.configured_app_password", details={"email": meta["email"]}, request=request)
        return meta
    except Exception as exc:
        raise HTTPException(422, f"Gmail login check failed: {exc}") from None


@router.post("/gmail/oauth/start", dependencies=MUTATION)
def start_gmail_oauth(owner: Owner, request: Request):
    with connect() as db:
        client_id, client_secret = _resolve_google_oauth_client(db, owner)
        if not client_id or not client_secret:
            raise HTTPException(
                422,
                "Save your Google OAuth Client ID & Secret in the Gmail card (or set JOBMATE_GOOGLE_CLIENT_ID in .env) first.",
            )
        state = secrets.token_urlsafe(24)
        save_secret(
            db,
            owner,
            "gmail_oauth_pending",
            {"state_hash": session_digest(state).hex(), "owner_id": owner},
            masked_hint="pending",
        )
    params = {
        "client_id": client_id,
        "redirect_uri": public_origin() + GMAIL_OAUTH_CALLBACK,
        "response_type": "code",
        "scope": GMAIL_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return {"url": f"{AUTH_URL}?{urlencode(params)}"}


@router.get("/gmail/oauth/callback", include_in_schema=False)
def gmail_oauth_callback(request: Request):
    code = request.query_params.get("code", "")
    state = request.query_params.get("state", "")
    if not code or not state:
        return RedirectResponse("/workspace/?view=settings&gmail=failed", status_code=303)
    state_hex = session_digest(state).hex()
    with connect() as db:
        pending_owners = db.execute(
            "SELECT owner_id FROM owner_secrets WHERE provider = 'gmail_oauth_pending' ORDER BY updated_at DESC"
        ).fetchall()
        matched_owner = None
        for cand in pending_owners:
            oid = cand["owner_id"]
            pending, _ = load_secret(db, oid, "gmail_oauth_pending")
            if pending and hmac.compare_digest(pending.get("state_hash", ""), state_hex):
                matched_owner = int(pending.get("owner_id") or oid)
                delete_secret(db, oid, "gmail_oauth_pending")
                break
        if matched_owner is None:
            return RedirectResponse("/workspace/?view=settings&gmail=failed", status_code=303)
        owner = matched_owner
        client_id, client_secret = _resolve_google_oauth_client(db, owner)
    if not client_id or not client_secret:
        return RedirectResponse("/workspace/?view=settings&gmail=failed", status_code=303)
    token_res = requests.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": public_origin() + GMAIL_OAUTH_CALLBACK,
            "grant_type": "authorization_code",
        },
        timeout=10,
    )
    if token_res.status_code != 200 or not token_res.json().get("refresh_token"):
        return RedirectResponse("/workspace/?view=settings&gmail=failed", status_code=303)
    token_data = token_res.json()
    profile_res = requests.get(
        "https://gmail.googleapis.com/gmail/v1/users/me/profile",
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
        timeout=8,
    )
    email_addr = (profile_res.json().get("emailAddress") if profile_res.status_code == 200 else "") or (
        os.getenv("JOBMATE_GOOGLE_OWNER_EMAIL", "") or "gmail@owner"
    )
    with connect() as db:
        save_gmail_oauth(
            db,
            owner,
            email_addr=email_addr,
            refresh_token=token_data["refresh_token"],
            client_id=client_id,
            client_secret=client_secret,
        )
        record_audit(db, owner, "gmail.oauth_connected", details={"email": email_addr}, request=request)
    return RedirectResponse("/workspace/?view=settings&gmail=connected", status_code=303)


@router.post("/gmail/sync-alerts", dependencies=MUTATION)
def sync_gmail_alerts_route(owner: Owner, request: Request):
    try:
        with connect() as db:
            summary = sync_gmail_job_alerts(db, owner)
            if summary["jobs_ingested"] > 0:
                inputs = current_inputs(db, owner)
                if inputs is not None:
                    while rebuild_unscored(db, owner, inputs, limit=250) == 250:
                        pass
                rebuild_routes(db, owner)
            record_audit(db, owner, "gmail.alerts_synced", details=summary, request=request)
        return summary
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except Exception as exc:
        raise HTTPException(502, f"Gmail sync failed: {exc}") from None


@router.post("/gmail/test", dependencies=MUTATION)
def test_gmail_send(owner: Owner, data: TestAlertIn):
    try:
        with connect() as db:
            secret, _ = load_secret(db, owner, "gmail")
            if not secret or not secret.get("email"):
                raise ValueError("Gmail is not connected")
            return send_email_message(db, owner, to_email=secret["email"], subject=data.subject, body=data.body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/gmail/sync-inbox", dependencies=MUTATION)
def sync_gmail_recruiter_inbox(owner: Owner, request: Request):
    try:
        with connect() as db:
            summary = sync_recruiter_inbox(db, owner)
            record_audit(db, owner, "gmail.inbox_synced", details={"count": summary["count"]}, request=request)
        return summary
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except Exception as exc:
        raise HTTPException(502, f"Gmail inbox sync failed: {exc}") from None


@router.delete("/gmail", dependencies=MUTATION, status_code=204)
def disconnect_gmail(owner: Owner, request: Request):
    with connect() as db:
        delete_secret(db, owner, "gmail")
        record_audit(db, owner, "gmail.disconnected", request=request)


# ---------------------------------------------------------------------------
# Notification Delivery History
# ---------------------------------------------------------------------------

@router.get("/deliveries")
def list_deliveries(owner: Owner):
    with connect() as db:
        rows = db.execute(
            """SELECT id, channel, job_id, subject, status, external_id, error_message, created_at
               FROM notification_deliveries
               WHERE owner_id = %s
               ORDER BY created_at DESC
               LIMIT 40""",
            (owner,),
        ).fetchall()
        alerts = db.execute(
            """SELECT id, provider, sender, subject, parsed_count, received_at, created_at
               FROM job_alerts_inbox
               WHERE owner_id = %s
               ORDER BY created_at DESC
               LIMIT 25""",
            (owner,),
        ).fetchall()
    return {"deliveries": rows, "alert_emails": alerts}


# ---------------------------------------------------------------------------
# Referral-Channel Bulk/Forward Ingestion & Adzuna India Live Feed
# ---------------------------------------------------------------------------

@router.post("/referral-ingest", dependencies=MUTATION)
def import_referral_posts(owner: Owner, data: ReferralIngestIn, request: Request):
    with connect() as db:
        res = ingest_referral_messages(db, owner, data.raw_text, source_channel=data.source_channel)
        record_audit(
            db,
            owner,
            "channels.referral_ingested",
            details={"source": data.source_channel, "ingested": res["ingested"]},
            request=request,
        )
    return res


@router.put("/adzuna", dependencies=MUTATION)
def configure_adzuna_india(owner: Owner, data: AdzunaConfigIn, request: Request):
    try:
        with connect() as db:
            meta = save_adzuna_config(db, owner, data.app_id, data.app_key, data.enabled)
            record_audit(db, owner, "adzuna.configured", request=request)
        return meta
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/adzuna/sync", dependencies=MUTATION)
def sync_adzuna_india(owner: Owner, request: Request):
    try:
        with connect() as db:
            res = sync_adzuna_india_jobs(db, owner)
            record_audit(db, owner, "adzuna.synced", details=res, request=request)
        return res
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.delete("/adzuna", dependencies=MUTATION, status_code=204)
def disconnect_adzuna_india(owner: Owner, request: Request):
    with connect() as db:
        delete_secret(db, owner, "adzuna_in")
        record_audit(db, owner, "adzuna.disconnected", request=request)


@router.put("/serpapi", dependencies=MUTATION)
def configure_serpapi_jobs(owner: Owner, data: SerpApiConfigIn, request: Request):
    try:
        with connect() as db:
            meta = save_serpapi_config(db, owner, data.api_key, data.enabled)
            record_audit(db, owner, "serpapi.configured", request=request)
        return meta
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/serpapi/sync", dependencies=MUTATION)
def sync_serpapi_jobs(owner: Owner, request: Request):
    try:
        with connect() as db:
            res = sync_serpapi_google_jobs(db, owner)
            record_audit(db, owner, "serpapi.synced", details=res, request=request)
        return res
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.delete("/serpapi", dependencies=MUTATION, status_code=204)
def disconnect_serpapi_jobs(owner: Owner, request: Request):
    with connect() as db:
        delete_secret(db, owner, "serpapi_jobs")
        record_audit(db, owner, "serpapi.disconnected", request=request)
