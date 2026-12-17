from __future__ import annotations

from datetime import datetime, timezone
import html
import secrets
from typing import Any

import requests
from psycopg.types.json import Jsonb

from ..dry_run_plan import inspection_target
from ..matches import current_inputs
from ..tracking import application_key, public_posting_url
from ..vault import load_secret, mask_secret, save_secret

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"


def _tg_call(bot_token: str, method: str, payload: dict[str, Any] | None = None, timeout: int = 10) -> dict[str, Any]:
    url = TELEGRAM_API.format(token=bot_token, method=method)
    res = requests.post(url, json=payload or {}, timeout=timeout)
    data = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
    if res.status_code != 200 or not data.get("ok"):
        desc = data.get("description") or f"HTTP {res.status_code}"
        raise ValueError(f"Telegram API error: {desc}")
    return data.get("result") or {}


def verify_bot_token(bot_token: str) -> dict[str, Any]:
    me = _tg_call(bot_token, "getMe")
    return {
        "bot_id": me.get("id"),
        "bot_username": me.get("username", ""),
        "first_name": me.get("first_name", ""),
    }


def save_telegram_config(db, owner_id: int, bot_token: str, chat_id: str = "", enabled: bool = True) -> dict[str, Any]:
    existing, _ = load_secret(db, owner_id, "telegram")
    info = verify_bot_token(bot_token)
    pair_code = secrets.token_urlsafe(12)
    webhook_secret = (existing or {}).get("webhook_secret") or secrets.token_urlsafe(24)
    final_chat_id = chat_id.strip() or (existing or {}).get("chat_id", "")
    payload = {
        "bot_token": bot_token.strip(),
        "chat_id": final_chat_id,
        "bot_username": info["bot_username"],
        "pair_code": pair_code,
        "webhook_secret": webhook_secret,
        "enabled": enabled,
    }
    metadata = {
        "bot_username": info["bot_username"],
        "paired": bool(final_chat_id),
        "chat_id_hint": mask_secret(final_chat_id, 3, 2) if final_chat_id else "",
        "enabled": enabled,
        "pair_code": pair_code,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    save_secret(
        db,
        owner_id,
        "telegram",
        payload,
        masked_hint=f"@{info['bot_username']} · {mask_secret(bot_token, 5, 4)}",
        metadata=metadata,
    )
    return metadata


def sync_telegram_pair(db, owner_id: int) -> dict[str, Any]:
    secret, meta = load_secret(db, owner_id, "telegram")
    if not secret or not secret.get("bot_token"):
        raise ValueError("Configure your Telegram bot token first")
    updates = _tg_call(secret["bot_token"], "getUpdates", {"limit": 25, "timeout": 1})
    pair_code = secret.get("pair_code", "")
    matched_chat = ""
    matched_user = ""
    for item in reversed(updates):
        msg = item.get("message") or item.get("edited_message") or {}
        text = (msg.get("text") or "").strip()
        chat = msg.get("chat") or {}
        if chat.get("id") and (not pair_code or pair_code in text or text.startswith("/start")):
            matched_chat = str(chat["id"])
            matched_user = chat.get("username") or chat.get("first_name") or ""
            break
    if not matched_chat:
        raise ValueError(
            f"No matching /start message found yet. Open @{secret.get('bot_username')} in Telegram and send /start {pair_code}"
        )
    secret["chat_id"] = matched_chat
    metadata = {
        **meta.get("metadata", {}),
        "paired": True,
        "chat_id_hint": mask_secret(matched_chat, 3, 2),
        "chat_label": matched_user,
    }
    save_secret(
        db,
        owner_id,
        "telegram",
        secret,
        masked_hint=meta.get("masked_hint", ""),
        metadata=metadata,
    )
    return metadata


def send_telegram_alert(
    db,
    owner_id: int,
    *,
    subject: str,
    body: str,
    job_id: int | None = None,
    apply_url: str = "",
) -> dict[str, Any]:
    secret, _ = load_secret(db, owner_id, "telegram")
    if not secret or not secret.get("enabled", True):
        return {"status": "skipped", "reason": "Telegram disabled or not configured"}
    token = secret.get("bot_token", "")
    chat_id = secret.get("chat_id", "")
    if not token or not chat_id:
        return {"status": "skipped", "reason": "Telegram chat not paired yet"}

    safe_subject = html.escape(subject[:200])
    safe_body = html.escape(body[:2800])
    text = f"<b>{safe_subject}</b>\n\n{safe_body}"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    keyboard: list[list[dict[str, str]]] = []
    if apply_url.startswith("https://"):
        keyboard.append([{"text": "Open & Apply Now", "url": apply_url}])
    if job_id is not None:
        keyboard.append([
            {"text": "Save Role", "callback_data": f"save:{job_id}"},
            {"text": "Prep Copilot", "callback_data": f"copilot:{job_id}"},
        ])
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    try:
        result = _tg_call(token, "sendMessage", payload)
        ext_id = str(result.get("message_id", ""))
        row = db.execute(
            """INSERT INTO notification_deliveries
                   (owner_id, channel, job_id, subject, payload, status, external_id)
               VALUES (%s, 'telegram', %s, %s, %s, 'sent', %s)
               RETURNING id, status, external_id, created_at""",
            (owner_id, job_id, subject[:200], Jsonb({"apply_url": apply_url}), ext_id),
        ).fetchone()
        return {"status": "sent", **row}
    except Exception as exc:
        db.execute(
            """INSERT INTO notification_deliveries
                   (owner_id, channel, job_id, subject, payload, status, error_message)
               VALUES (%s, 'telegram', %s, %s, %s, 'failed', %s)""",
            (owner_id, job_id, subject[:200], Jsonb({"apply_url": apply_url}), str(exc)[:300]),
        )
        return {"status": "failed", "error": str(exc)}


def _answer_callback(bot_token: str, callback_id: str, text: str) -> None:
    if not bot_token or not callback_id:
        return
    try:
        _tg_call(
            bot_token,
            "answerCallbackQuery",
            {"callback_query_id": callback_id, "text": text[:190], "show_alert": False},
        )
    except Exception:
        pass


def handle_telegram_callback(
    db,
    owner_id: int,
    callback_query: dict[str, Any],
    bot_token: str = "",
) -> dict[str, Any]:
    """Process Save Role / Prep Copilot inline button taps from Telegram."""
    cb_id = str(callback_query.get("id") or "")
    raw_data = (callback_query.get("data") or "").strip()
    if ":" not in raw_data:
        _answer_callback(bot_token, cb_id, "Unsupported button action")
        return {"action": "ignored"}

    action, raw_job_id = raw_data.split(":", 1)
    try:
        job_id = int(raw_job_id)
    except ValueError:
        _answer_callback(bot_token, cb_id, "Invalid job reference")
        return {"action": "ignored"}

    job = db.execute(
        "SELECT id, company, title, apply_url, ats_type, signature FROM jobs WHERE id = %s",
        (job_id,),
    ).fetchone()
    if not job:
        _answer_callback(bot_token, cb_id, "Opening no longer exists")
        return {"action": "missing"}

    if action == "save":
        key = application_key(job["company"], job["title"])
        prior = db.execute(
            "SELECT id, state FROM tracked_applications WHERE owner_id = %s AND company_title_hash = %s",
            (owner_id, key),
        ).fetchone()
        if not prior:
            try:
                safe_url = public_posting_url(job["apply_url"])
            except ValueError:
                safe_url = job["apply_url"]
            row = db.execute(
                """INSERT INTO tracked_applications
                       (owner_id, job_id, company, title, company_title_hash, posting_url, state)
                   VALUES (%s, %s, %s, %s, %s, %s, 'saved')
                   RETURNING id, state""",
                (owner_id, job["id"], job["company"], job["title"], key, safe_url),
            ).fetchone()
            db.execute(
                "INSERT INTO application_tracking_events (application_id, state, note) VALUES (%s, %s, %s)",
                (row["id"], row["state"], "Saved from Telegram action"),
            )
        _answer_callback(bot_token, cb_id, f"Saved {job['company']} — {job['title'][:60]}")
        return {"action": "saved", "job_id": job_id}

    if action == "copilot":
        inputs = current_inputs(db, owner_id)
        if inputs is None:
            _answer_callback(bot_token, cb_id, "Approve your profile in Workspace first")
            return {"action": "blocked", "reason": "profile_unapproved"}
        revision, _, _, digest = inputs
        try:
            destination = inspection_target(job["ats_type"], job["apply_url"])
        except ValueError as exc:
            _answer_callback(bot_token, cb_id, str(exc)[:180])
            return {"action": "unsupported", "reason": str(exc)}
        row = db.execute(
            """INSERT INTO application_dry_runs
                   (owner_id, profile_revision_id, job_id, preferences_hash, job_signature, ats_type,
                    destination, audit)
               VALUES (%s, %s, %s, %s, %s, %s, %s,
                       jsonb_build_array(jsonb_build_object('event','queued','at',now(),'source','telegram')))
               ON CONFLICT (owner_id, job_id) WHERE state IN ('queued', 'inspecting', 'needs_approval')
               DO NOTHING RETURNING id, state""",
            (owner_id, revision, job_id, digest, job["signature"], job["ats_type"], destination),
        ).fetchone()
        msg = (
            f"Queued Copilot preview for {job['company']}"
            if row
            else f"Copilot preview already active for {job['company']}"
        )
        _answer_callback(bot_token, cb_id, msg)
        return {"action": "copilot", "job_id": job_id, "queued": bool(row)}

    _answer_callback(bot_token, cb_id, "Unsupported button action")
    return {"action": "ignored"}


def sync_telegram_actions(db, owner_id: int) -> dict[str, Any]:
    """Poll Telegram callbacks AND forwarded referral-channel messages."""
    from .referral_parser import ingest_referral_messages

    secret, meta = load_secret(db, owner_id, "telegram")
    if not secret or not secret.get("bot_token"):
        raise ValueError("Configure your Telegram bot token first")
    token = secret["bot_token"]
    last_offset = int(secret.get("last_update_id") or 0)
    payload: dict[str, Any] = {
        "limit": 30,
        "timeout": 1,
        "allowed_updates": ["callback_query", "message", "channel_post"],
    }
    if last_offset:
        payload["offset"] = last_offset + 1
    updates = _tg_call(token, "getUpdates", payload)
    saved = 0
    copilot_queued = 0
    referrals_ingested = 0
    processed = 0
    max_update_id = last_offset
    for item in updates:
        uid = int(item.get("update_id") or 0)
        if uid > max_update_id:
            max_update_id = uid
        cb = item.get("callback_query")
        if cb:
            processed += 1
            outcome = handle_telegram_callback(db, owner_id, cb, bot_token=token)
            if outcome.get("action") == "saved":
                saved += 1
            elif outcome.get("action") == "copilot":
                copilot_queued += 1
            continue
        msg = item.get("message") or item.get("channel_post") or {}
        text = (msg.get("text") or msg.get("caption") or "").strip()
        if not text or text.startswith("/start"):
            continue
        processed += 1
        res = ingest_referral_messages(db, owner_id, text, source_channel="telegram_referral")
        referrals_ingested += res["ingested"]
        chat_id = str((msg.get("chat") or {}).get("id") or "")
        if chat_id and res["ingested"] > 0:
            summary_lines = [
                f"Ingested {res['ingested']} referral role(s) & drafted outreach:"
            ] + [
                f"• {it['company']} — {it['title']} ({', '.join(it['locations'])}{' · ' + it['workplace'] if it.get('workplace') else ''})"
                for it in res["items"][:5]
            ]
            try:
                _tg_call(token, "sendMessage", {"chat_id": chat_id, "text": "\n".join(summary_lines)[:3500]})
            except Exception:
                pass
    if max_update_id > last_offset:
        secret["last_update_id"] = max_update_id
        save_secret(
            db,
            owner_id,
            "telegram",
            secret,
            masked_hint=meta.get("masked_hint", ""),
            metadata=meta.get("metadata", {}),
        )
    return {
        "processed": processed,
        "saved": saved,
        "copilot_queued": copilot_queued,
        "referrals_ingested": referrals_ingested,
    }
