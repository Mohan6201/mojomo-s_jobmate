from __future__ import annotations

import hashlib
import hmac
from typing import Any

import requests
from psycopg.types.json import Jsonb

from ..vault import load_secret, mask_secret, save_secret


def save_whatsapp_config(
    db,
    owner_id: int,
    *,
    mode: str,
    to_number: str,
    phone_number_id: str = "",
    access_token: str = "",
    twilio_sid: str = "",
    twilio_token: str = "",
    from_number: str = "",
    webhook_verify_token: str = "",
    app_secret: str = "",
    enabled: bool = True,
) -> dict[str, Any]:
    clean_to = to_number.strip()
    if not clean_to:
        raise ValueError("Recipient WhatsApp phone number (E.164 format, e.g. +91...) is required")

    if mode == "meta_cloud":
        if not phone_number_id.strip() or not access_token.strip():
            raise ValueError("Meta Phone Number ID and Access Token are required")
        hint = f"Meta · {mask_secret(phone_number_id, 4, 3)} -> {mask_secret(clean_to, 4, 2)}"
    elif mode == "twilio":
        if not twilio_sid.strip() or not twilio_token.strip() or not from_number.strip():
            raise ValueError("Twilio Account SID, Auth Token, and From number are required")
        hint = f"Twilio · {mask_secret(from_number, 4, 2)} -> {mask_secret(clean_to, 4, 2)}"
    else:
        raise ValueError("Mode must be 'meta_cloud' or 'twilio'")

    payload = {
        "mode": mode,
        "to_number": clean_to,
        "phone_number_id": phone_number_id.strip(),
        "access_token": access_token.strip(),
        "twilio_sid": twilio_sid.strip(),
        "twilio_token": twilio_token.strip(),
        "from_number": from_number.strip(),
        "webhook_verify_token": webhook_verify_token.strip(),
        "app_secret": app_secret.strip(),
        "enabled": enabled,
    }
    metadata = {
        "mode": mode,
        "to_hint": mask_secret(clean_to, 4, 2),
        "enabled": enabled,
    }
    save_secret(db, owner_id, "whatsapp", payload, masked_hint=hint, metadata=metadata)
    return metadata


def verify_meta_signature(app_secret: str, raw_body: bytes, signature_header: str) -> bool:
    if not app_secret or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def send_whatsapp_alert(
    db,
    owner_id: int,
    *,
    subject: str,
    body: str,
    job_id: int | None = None,
) -> dict[str, Any]:
    secret, _ = load_secret(db, owner_id, "whatsapp")
    if not secret or not secret.get("enabled", True):
        return {"status": "skipped", "reason": "WhatsApp disabled or not configured"}

    mode = secret.get("mode", "meta_cloud")
    text = f"*{subject[:180]}*\n\n{body[:1400]}"
    try:
        if mode == "twilio":
            sid = secret["twilio_sid"]
            token = secret["twilio_token"]
            from_num = secret["from_number"]
            to_num = secret["to_number"]
            if not from_num.startswith("whatsapp:"):
                from_num = f"whatsapp:{from_num}"
            if not to_num.startswith("whatsapp:"):
                to_num = f"whatsapp:{to_num}"
            res = requests.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                auth=(sid, token),
                data={"From": from_num, "To": to_num, "Body": text},
                timeout=12,
            )
            if res.status_code not in {200, 201}:
                raise ValueError(f"Twilio API error ({res.status_code}): {res.text[:200]}")
            ext_id = str(res.json().get("sid", ""))
        else:
            phone_id = secret["phone_number_id"]
            token = secret["access_token"]
            to_digits = secret["to_number"].lstrip("+").replace(" ", "")
            res = requests.post(
                f"https://graph.facebook.com/v21.0/{phone_id}/messages",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={
                    "messaging_product": "whatsapp",
                    "to": to_digits,
                    "type": "text",
                    "text": {"preview_url": False, "body": text},
                },
                timeout=12,
            )
            if res.status_code not in {200, 201}:
                raise ValueError(f"Meta WhatsApp error ({res.status_code}): {res.text[:200]}")
            msgs = res.json().get("messages") or [{}]
            ext_id = str(msgs[0].get("id", ""))

        row = db.execute(
            """INSERT INTO notification_deliveries
                   (owner_id, channel, job_id, subject, payload, status, external_id)
               VALUES (%s, 'whatsapp', %s, %s, %s, 'sent', %s)
               RETURNING id, status, external_id, created_at""",
            (owner_id, job_id, subject[:200], Jsonb({"mode": mode}), ext_id),
        ).fetchone()
        return {"status": "sent", **row}
    except Exception as exc:
        db.execute(
            """INSERT INTO notification_deliveries
                   (owner_id, channel, job_id, subject, payload, status, error_message)
               VALUES (%s, 'whatsapp', %s, %s, %s, 'failed', %s)""",
            (owner_id, job_id, subject[:200], Jsonb({"mode": mode}), str(exc)[:300]),
        )
        return {"status": "failed", "error": str(exc)}
