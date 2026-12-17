from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from .auth import require_owner, require_same_origin
from .channels.gmail import send_email_message
from .channels.telegram import send_telegram_alert
from .channels.whatsapp import send_whatsapp_alert
from .db import connect
from .matches import current_inputs
from .models import StrictModel
from .vault import list_secret_summaries

router = APIRouter(prefix="/api/updates", tags=["Updates, Inbox & Morning Digest"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]

PLACEHOLDER_PATTERN = re.compile(r"^(?:n/?a|tbd|todo|none|null|placeholder|na|-+)$", re.I)
INBOX_TAG_PATTERN = re.compile(r"^\[([a-z_]+)(?::\s*([A-Za-z0-9-]+))?\]\s*(.*)$")


def _parse_inbox_row(row: dict[str, Any]) -> dict[str, Any]:
    """Extract category, optional OTP code, and clean subject from job_alerts_inbox."""
    raw_subject = str(row.get("subject") or "")
    provider = str(row.get("provider") or "gmail")
    category = "job_alert"
    otp_code = None
    clean_subject = raw_subject or "Inbound Email"
    if provider == "gmail_inbox":
        category = "inbox_email"
        match = INBOX_TAG_PATTERN.match(raw_subject)
        if match:
            category = match.group(1) or "inbox_email"
            otp_code = match.group(2) or None
            clean_subject = (match.group(3) or "").strip() or raw_subject
    parsed_count = int(row.get("parsed_count") or 0)
    if otp_code:
        body = f"Verification OTP detected: {otp_code} (from {row.get('sender') or 'unknown sender'})."
    elif provider == "gmail_inbox":
        body = f"Synced {category.replace('_', ' ')} from {row.get('sender') or 'unknown sender'}."
    else:
        body = f"Parsed {parsed_count} job posting link(s) from {row.get('sender') or 'alert sender'}."
    return {
        "category": category,
        "otp_code": otp_code,
        "title": clean_subject,
        "body": body,
        "timestamp": row.get("received_at") or row.get("created_at"),
    }


class MorningDigestIn(StrictModel):
    dispatch: bool = False


def find_placeholder_guards(db, owner_id: int) -> list[dict[str, str]]:
    """Surface N/A or blank critical screening answers before Autopilot runs use them."""
    issues: list[dict[str, str]] = []
    inputs = current_inputs(db, owner_id)
    prefs = inputs[2] if inputs else {}
    for key, label in (
        ("discovery_answer", "Saved answer: How did you hear about us?"),
        ("career_goal_answer", "Saved answer: What are your career goals?"),
    ):
        val = (prefs.get(key) or "").strip()
        if val and PLACEHOLDER_PATTERN.match(val):
            issues.append(
                {
                    "id": f"pref:{key}",
                    "surface": "profile",
                    "label": label,
                    "value": val,
                    "hint": "Replace placeholder with a real grounded answer before Autopilot reuse.",
                }
            )
    runs = db.execute(
        """SELECT r.id, j.company, j.title, r.fields, r.answers
           FROM application_dry_runs r
           JOIN jobs j ON j.id = r.job_id
           WHERE r.owner_id = %s AND r.state = 'needs_approval'
           ORDER BY r.updated_at DESC
           LIMIT 5""",
        (owner_id,),
    ).fetchall()
    for run in runs:
        answers = run.get("answers") or {}
        for field in run.get("fields") or []:
            fid = str(field.get("id") or "")
            val = str(answers.get(fid) or "").strip()
            if val and PLACEHOLDER_PATTERN.match(val):
                issues.append(
                    {
                        "id": f"run:{run['id']}:{fid}",
                        "surface": "dry-runs",
                        "label": f"{run['company']} — {field.get('label', 'Field')}",
                        "value": val,
                        "hint": "Replace placeholder answer in Preview Review.",
                    }
                )
    return issues[:12]


@router.get("/feed")
def read_updates_feed(
    owner: Owner,
    days: int = Query(30, ge=1, le=90),
    kind: Literal["all", "replies", "applications", "outreach", "dispatches"] = "all",
    q: str = Query("", max_length=120),
):
    with connect() as db:
        inbox = db.execute(
            """SELECT id, provider, subject, sender, parsed_count, received_at, created_at
               FROM job_alerts_inbox
               WHERE owner_id = %s AND COALESCE(received_at, created_at) >= now() - make_interval(days => %s)
               ORDER BY COALESCE(received_at, created_at) DESC
               LIMIT 40""",
            (owner, days),
        ).fetchall()
        deliveries = db.execute(
            """SELECT id, channel, job_id, subject, payload, status, error_message, created_at
               FROM notification_deliveries
               WHERE owner_id = %s AND created_at >= now() - make_interval(days => %s)
               ORDER BY created_at DESC
               LIMIT 40""",
            (owner, days),
        ).fetchall()
        events = db.execute(
            """SELECT e.id, e.application_id, e.state, e.note, e.occurred_at,
                      a.company, a.title, a.posting_url, a.revision
               FROM application_tracking_events e
               JOIN tracked_applications a ON a.id = e.application_id
               WHERE a.owner_id = %s AND e.occurred_at >= now() - make_interval(days => %s)
               ORDER BY e.occurred_at DESC
               LIMIT 40""",
            (owner, days),
        ).fetchall()
        outreach = db.execute(
            """SELECT id, company, role_title, recipient_name, recipient_channel, status, subject, body, sent_at, updated_at
               FROM outreach_drafts
               WHERE owner_id = %s AND updated_at >= now() - make_interval(days => %s)
               ORDER BY updated_at DESC
               LIMIT 40""",
            (owner, days),
        ).fetchall()
        checkin_apps = db.execute(
            """SELECT id, company, title, state, revision, posting_url, updated_at
               FROM tracked_applications
               WHERE owner_id = %s
                 AND state IN ('applied', 'referral_requested', 'replied', 'interview')
               ORDER BY updated_at DESC
               LIMIT 12""",
            (owner,),
        ).fetchall()
        guards = find_placeholder_guards(db, owner)

    parsed_inbox = [(row, _parse_inbox_row(row)) for row in inbox]
    items: list[dict[str, Any]] = []
    if kind in {"all", "replies"}:
        for row, meta in parsed_inbox:
            items.append(
                {
                    "id": f"inbox-{row['id']}",
                    "kind": "replies",
                    "category": meta["category"],
                    "title": meta["title"],
                    "subtitle": row["sender"],
                    "body": meta["body"],
                    "otp_code": meta["otp_code"],
                    "status": meta["category"],
                    "timestamp": meta["timestamp"],
                }
            )
    if kind in {"all", "applications"}:
        for row in events:
            items.append(
                {
                    "id": f"app-{row['id']}",
                    "kind": "applications",
                    "category": row["state"],
                    "title": f"{row['company']} — {row['title']}",
                    "subtitle": f"Pipeline moved to {row['state']}",
                    "body": row["note"] or f"Application state updated to {row['state']}.",
                    "url": row["posting_url"],
                    "status": row["state"],
                    "timestamp": row["occurred_at"],
                }
            )
    if kind in {"all", "outreach"}:
        for row in outreach:
            items.append(
                {
                    "id": f"outreach-{row['id']}",
                    "kind": "outreach",
                    "category": row["recipient_channel"],
                    "title": f"{row['recipient_name'] or 'Recruiter'} @ {row['company']}",
                    "subtitle": f"{row['role_title']} · {row['recipient_channel']} ({row['status']})",
                    "body": f"{row['subject']}\n\n{row['body']}" if row["subject"] else row["body"],
                    "status": row["status"],
                    "timestamp": row["sent_at"] or row["updated_at"],
                }
            )
    if kind in {"all", "dispatches"}:
        for row in deliveries:
            items.append(
                {
                    "id": f"delivery-{row['id']}",
                    "kind": "dispatches",
                    "category": row["channel"],
                    "title": row["subject"] or f"{row['channel']} notification",
                    "subtitle": f"{row['channel']} · {row['status']}",
                    "body": row["error_message"] or str((row.get("payload") or {}).get("apply_url") or "Dispatched alert."),
                    "url": (row.get("payload") or {}).get("apply_url"),
                    "status": row["status"],
                    "timestamp": row["created_at"],
                }
            )

    clean_q = q.strip().lower()
    if clean_q:
        items = [
            it
            for it in items
            if clean_q in " ".join(str(it.get(k) or "") for k in ("title", "subtitle", "body", "category")).lower()
        ]
    items.sort(key=lambda x: str(x["timestamp"]), reverse=True)

    return {
        "kpis": {
            "applications": len(checkin_apps),
            "replies_and_otps": len([1 for _, meta in parsed_inbox if meta["category"] != "job_alert"]),
            "outreach_items": len(outreach),
            "dispatches": len(deliveries),
            "placeholder_alerts": len(guards),
        },
        "placeholder_guards": guards,
        "weekly_checkin_apps": checkin_apps,
        "items": items[:60],
    }


@router.post("/morning-digest", dependencies=MUTATION)
def build_or_send_morning_digest(owner: Owner, data: MorningDigestIn):
    with connect() as db:
        inputs = current_inputs(db, owner)
        top_matches: list[dict[str, Any]] = []
        if inputs is not None:
            rev, _, prefs, digest = inputs
            floor = max(60, int(prefs.get("min_match_score") or 70))
            top_matches = db.execute(
                """SELECT j.company, j.title, m.score, j.apply_url
                   FROM job_matches m
                   JOIN matchable_jobs j ON j.id = m.job_id
                   WHERE m.profile_revision_id = %s AND m.preferences_hash = %s AND m.score >= %s
                   ORDER BY j.first_seen_at DESC, m.score DESC
                   LIMIT 5""",
                (rev, digest, floor),
            ).fetchall()

        pending_reviews = db.execute(
            "SELECT count(*) AS c FROM application_dry_runs WHERE owner_id = %s AND state = 'needs_approval'",
            (owner,),
        ).fetchone()["c"]
        replies_24h = db.execute(
            """SELECT count(*) AS c FROM job_alerts_inbox
               WHERE owner_id = %s AND provider = 'gmail_inbox'
                 AND COALESCE(received_at, created_at) >= now() - interval '24 hours'""",
            (owner,),
        ).fetchone()["c"]

        lines = [
            "Good morning — here is your Jobmate Progress Brief:",
            f"• Top fresh matches ready: {len(top_matches)}",
            f"• Copilot previews awaiting review: {pending_reviews}",
            f"• Recruiter replies / OTPs (24h): {replies_24h}",
        ]
        for m in top_matches[:3]:
            lines.append(f"  - {m['company']}: {m['title']} ({m['score']}% fit)")
        body = "\n".join(lines)
        subject = f"Jobmate 7:00 AM Digest · {len(top_matches)} fits · {pending_reviews} awaiting review"

        dispatched: list[dict[str, Any]] = []
        if data.dispatch:
            secrets = list_secret_summaries(db, owner)
            if ((secrets.get("telegram") or {}).get("metadata") or {}).get("paired"):
                res = send_telegram_alert(db, owner, subject=subject, body=body)
                dispatched.append({"channel": "telegram", **res})
            if (secrets.get("whatsapp") or {}).get("configured"):
                res = send_whatsapp_alert(db, owner, subject=subject, body=body)
                dispatched.append({"channel": "whatsapp", **res})
            if (secrets.get("gmail") or {}).get("configured"):
                gm_email = ((secrets.get("gmail") or {}).get("metadata") or {}).get("email")
                if gm_email:
                    try:
                        res = send_email_message(db, owner, to_email=gm_email, subject=subject, body=body)
                        dispatched.append({"channel": "email", **res})
                    except Exception as exc:
                        dispatched.append({"channel": "email", "status": "failed", "error": str(exc)})

    return {
        "subject": subject,
        "body": body,
        "top_matches": top_matches,
        "pending_reviews": pending_reviews,
        "replies_24h": replies_24h,
        "dispatched": dispatched,
    }
