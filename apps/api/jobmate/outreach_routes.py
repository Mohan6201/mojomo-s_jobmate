from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, StringConstraints

from .auth import require_owner, require_same_origin
from .channels.gmail import send_email_message
from .db import connect
from .llm import complete_json, resolve_llm_config
from .models import StrictModel
from .role_intelligence import infer_domain_profile
from .security_routes import record_audit

router = APIRouter(prefix="/api/outreach", tags=["Outreach"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]

Tone = Literal["warm", "concise", "formal", "confident"]
Channel = Literal["email", "linkedin", "other"]
Status = Literal["draft", "ready", "sent"]

TEMPLATES = {
    "warm": ("Warm", "I'd love to learn more about", "Would you be open to a quick conversation?"),
    "concise": ("Concise", "I'm interested in", "Could you share the next step?"),
    "formal": ("Professional", "I am writing to express my interest in",
               "I would welcome the opportunity to discuss the position."),
    "confident": ("Confident", "I'd like to discuss", "Let's discuss how I could contribute."),
}


class OutreachCreate(StrictModel):
    job_id: int | None = Field(None, ge=1)
    application_id: UUID | None = None
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)]
    role_title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)]
    recipient_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    recipient_channel: Channel = "email"
    tone: Tone = "formal"
    subject: Annotated[str, StringConstraints(strip_whitespace=True, max_length=220)] = ""
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)] | None = None


class OutreachUpdate(StrictModel):
    recipient_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None = None
    subject: Annotated[str, StringConstraints(strip_whitespace=True, max_length=220)] | None = None
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)] | None = None
    tone: Tone | None = None
    status: Status | None = None


def build_grounded_body(facts, company: str, role_title: str, recipient_name: str, tone: str) -> str:
    _, opening, closing = TEMPLATES[tone]
    greeting = f"Hello {recipient_name}," if recipient_name else "Hello,"
    skills = [fact["value"] for fact in facts if fact["kind"] == "skill"][:4]
    years = next((fact["value"] for fact in facts if fact["kind"] == "experience_years"), None)
    sender = next((fact["value"] for fact in facts if fact["kind"] == "name"), "")
    evidence = ""
    if years and skills:
        evidence = f"\n\nI bring {years} years of experience working with {', '.join(skills)}."
    elif skills:
        evidence = f"\n\nMy background includes hands-on work with {', '.join(skills)}."
    signoff = f"\n\nBest regards,\n{sender}" if sender else ""
    return f"{greeting}\n\n{opening} the {role_title} position at {company}.{evidence} {closing}{signoff}"


@router.get("")
def list_outreach(owner: Owner, limit: int = Query(50, ge=1, le=100)):
    with connect() as db:
        rows = db.execute(
            """SELECT id, job_id, application_id, company, role_title, recipient_name,
                      recipient_channel, tone, subject, body, status, sent_at, created_at, updated_at
               FROM outreach_drafts
               WHERE owner_id = %s
               ORDER BY updated_at DESC
               LIMIT %s""",
            (owner, limit),
        ).fetchall()
    return {"drafts": rows}


@router.post("", dependencies=MUTATION, status_code=201)
def create_outreach(owner: Owner, data: OutreachCreate):
    with connect() as db:
        profile = db.execute(
            "SELECT facts FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
            (owner,),
        ).fetchone()
        facts = profile["facts"] if profile else []
        if data.job_id and not db.execute("SELECT 1 FROM jobs WHERE id = %s", (data.job_id,)).fetchone():
            raise HTTPException(404, "Job not found")
        if data.application_id and not db.execute(
            "SELECT 1 FROM tracked_applications WHERE id = %s AND owner_id = %s",
            (data.application_id, owner),
        ).fetchone():
            raise HTTPException(404, "Application not found")
        subject = data.subject or f"{data.role_title} — {data.company}"
        body = data.body or build_grounded_body(facts, data.company, data.role_title, data.recipient_name, data.tone)
        row = db.execute(
            """INSERT INTO outreach_drafts
                   (owner_id, job_id, application_id, company, role_title, recipient_name,
                    recipient_channel, tone, subject, body)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, job_id, application_id, company, role_title, recipient_name,
                         recipient_channel, tone, subject, body, status, sent_at, created_at, updated_at""",
            (owner, data.job_id, data.application_id, data.company, data.role_title,
             data.recipient_name, data.recipient_channel, data.tone, subject, body),
        ).fetchone()
    return row


@router.patch("/{draft_id}", dependencies=MUTATION)
def update_outreach(owner: Owner, draft_id: UUID, data: OutreachUpdate):
    with connect() as db:
        existing = db.execute(
            "SELECT * FROM outreach_drafts WHERE id = %s AND owner_id = %s FOR UPDATE",
            (draft_id, owner),
        ).fetchone()
        if not existing:
            raise HTTPException(404, "Outreach draft not found")
        next_status = data.status or existing["status"]
        sent_at = existing["sent_at"]
        if next_status == "sent" and sent_at is None:
            row = db.execute(
                """UPDATE outreach_drafts
                   SET recipient_name = COALESCE(%s, recipient_name),
                       subject = COALESCE(%s, subject),
                       body = COALESCE(%s, body),
                       tone = COALESCE(%s, tone),
                       status = %s,
                       sent_at = now(),
                       updated_at = now()
                   WHERE id = %s
                   RETURNING id, job_id, application_id, company, role_title, recipient_name,
                             recipient_channel, tone, subject, body, status, sent_at, created_at, updated_at""",
                (data.recipient_name, data.subject, data.body, data.tone, next_status, draft_id),
            ).fetchone()
            if existing["job_id"] and existing["recipient_channel"] in {"email", "linkedin"}:
                db.execute(
                    """INSERT INTO job_action_receipts (owner_id, job_id, channel, action, receipt_ref, occurred_at)
                       VALUES (%s, %s, %s, 'outreach', %s, now())
                       ON CONFLICT DO NOTHING""",
                    (owner, existing["job_id"], existing["recipient_channel"], f"outreach:{draft_id}"),
                )
        else:
            row = db.execute(
                """UPDATE outreach_drafts
                   SET recipient_name = COALESCE(%s, recipient_name),
                       subject = COALESCE(%s, subject),
                       body = COALESCE(%s, body),
                       tone = COALESCE(%s, tone),
                       status = %s,
                       updated_at = now()
                   WHERE id = %s
                   RETURNING id, job_id, application_id, company, role_title, recipient_name,
                             recipient_channel, tone, subject, body, status, sent_at, created_at, updated_at""",
                (data.recipient_name, data.subject, data.body, data.tone, next_status, draft_id),
            ).fetchone()
    return row


class OutreachSend(StrictModel):
    recipient_email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=200)]


@router.post("/{draft_id}/send", dependencies=MUTATION)
def send_outreach_email(owner: Owner, draft_id: UUID, data: OutreachSend, request: Request):
    with connect() as db:
        draft = db.execute(
            "SELECT * FROM outreach_drafts WHERE id = %s AND owner_id = %s FOR UPDATE",
            (draft_id, owner),
        ).fetchone()
        if not draft:
            raise HTTPException(404, "Outreach draft not found")
        if draft["recipient_channel"] != "email":
            raise HTTPException(422, "Direct sending supports email drafts; use LinkedIn handoff for LinkedIn notes")
        try:
            delivery = send_email_message(
                db,
                owner,
                to_email=data.recipient_email,
                subject=draft["subject"] or f"{draft['role_title']} — {draft['company']}",
                body=draft["body"],
                job_id=draft["job_id"],
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        row = db.execute(
            """UPDATE outreach_drafts
               SET status = 'sent', sent_at = COALESCE(sent_at, now()), updated_at = now()
               WHERE id = %s
               RETURNING id, job_id, application_id, company, role_title, recipient_name,
                         recipient_channel, tone, subject, body, status, sent_at, created_at, updated_at""",
            (draft_id,),
        ).fetchone()
        if draft["job_id"]:
            db.execute(
                """INSERT INTO job_action_receipts (owner_id, job_id, channel, action, receipt_ref, occurred_at)
                   VALUES (%s, %s, 'email', 'outreach', %s, now())
                   ON CONFLICT DO NOTHING""",
                (owner, draft["job_id"], f"outreach:{draft_id}"),
            )
        record_audit(
            db,
            owner,
            "outreach.email_sent",
            details={"draft_id": str(draft_id), "company": draft["company"]},
            request=request,
        )
    return {"draft": row, "delivery": delivery}


class ConnectionPackIn(StrictModel):
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)]
    role_title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=220)] = ""
    recipient_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    recipient_role: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = "Technical Recruiter"
    purpose: Literal["recruiter_reply", "connection_request", "referral_ask", "follow_up"] = "recruiter_reply"
    incoming_message: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""
    tone: Tone = "formal"
    save_draft: bool = True


@router.get("/follow-ups")
def list_stale_follow_ups(owner: Owner):
    with connect() as db:
        stale_apps = db.execute(
            """SELECT id, company, title, state, posting_url, updated_at
               FROM tracked_applications
               WHERE owner_id = %s
                 AND state IN ('applied', 'referral_requested')
                 AND updated_at <= now() - interval '72 hours'
               ORDER BY updated_at ASC
               LIMIT 15""",
            (owner,),
        ).fetchall()
        stale_drafts = db.execute(
            """SELECT id, company, role_title, recipient_name, recipient_channel, sent_at
               FROM outreach_drafts
               WHERE owner_id = %s AND status = 'sent' AND sent_at <= now() - interval '72 hours'
               ORDER BY sent_at ASC
               LIMIT 15""",
            (owner,),
        ).fetchall()
    return {"stale_applications": stale_apps, "stale_outreach": stale_drafts}


@router.post("/connection-pack", dependencies=MUTATION, status_code=201)
def generate_connection_pack(owner: Owner, data: ConnectionPackIn, request: Request):
    """Generate a LinkedIn ≤300-char connection invite + recruiter DM reply using the user's configured LLM model."""
    with connect() as db:
        rev = db.execute(
            "SELECT facts FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
            (owner,),
        ).fetchone()
        facts = (rev or {}).get("facts") or []
        details = db.execute("SELECT * FROM profile_details WHERE owner_id = %s", (owner,)).fetchone() or {}
        llm_cfg = resolve_llm_config(db, owner)

        skills = [f["value"] for f in facts if f.get("kind") == "skill"]
        exp_years = next((f["value"] for f in facts if f.get("kind") == "experience_years"), "")
        sender = details.get("full_name") or next((f["value"] for f in facts if f.get("kind") == "name"), "Candidate")
        headline = details.get("headline") or ""
        domain = infer_domain_profile([data.role_title] if data.role_title else [], headline, skills)

        greeting = f"Hi {data.recipient_name}," if data.recipient_name else "Hi,"
        role_phrase = data.role_title or domain["domain_label"]
        top_skills = ", ".join(skills[:4]) or domain["domain_label"]

        connection_note = (
            f"{greeting} I'm {sender.split()[0]}, {headline or role_phrase} "
            f"({exp_years + 'y ' if exp_years else ''}{', '.join(skills[:3])}). "
            f"Following {data.company}'s work closely—would value connecting!"
        )[:298]

        if data.purpose == "recruiter_reply" and data.incoming_message:
            dm_reply = (
                f"{greeting}\n\nThank you for reaching out regarding {role_phrase} at {data.company}. "
                f"With {exp_years or 'hands-on'} years across {top_skills}, this aligns closely with what I'm targeting.\n\n"
                f"I'd be glad to connect on a brief call this week—what times work best?\n\nBest,\n{sender}"
            )
        elif data.purpose == "referral_ask":
            dm_reply = (
                f"{greeting}\n\nI saw {data.company} is hiring for {role_phrase} and noticed your work there as {data.recipient_role}. "
                f"I bring {exp_years + ' years of ' if exp_years else ''}experience with {top_skills}. "
                f"If you're open, I'd appreciate a quick perspective or referral consideration.\n\nBest,\n{sender}"
            )
        elif data.purpose == "follow_up":
            dm_reply = (
                f"{greeting}\n\nFollowing up briefly on my note about the {role_phrase} opening at {data.company}. "
                f"Happy to share my tailored résumé highlighting {top_skills} if helpful.\n\nBest,\n{sender}"
            )
        else:
            dm_reply = (
                f"{greeting}\n\nI'm exploring {role_phrase} opportunities and admire what your team at {data.company} is shipping. "
                f"My background centers on {top_skills}. Would love to stay connected.\n\nBest,\n{sender}"
            )

        follow_up = (
            f"{greeting} Checking in gently on my earlier note regarding {role_phrase} at {data.company}—still very interested whenever you have a moment."
        )
        model_used = "deterministic"

        if llm_cfg:
            prompt = (
                f"Candidate: {sender} | Headline: {headline} | Experience: {exp_years} yrs | Skills: {', '.join(skills[:10])}\n"
                f"Target Company: {data.company} | Role: {role_phrase} | Recipient: {data.recipient_name or 'Hiring Team'} ({data.recipient_role})\n"
                f"Purpose: {data.purpose} | Tone: {data.tone}\n"
                + (f"Incoming LinkedIn message from recruiter:\n{data.incoming_message[:1500]}\n\n" if data.incoming_message else "\n")
                + "Return valid JSON with keys:\n"
                "- connection_note: strict <= 290 character personalized LinkedIn connection invite note\n"
                "- dm_reply: direct, concise, authentic LinkedIn DM / recruiter reply (no placeholders, no fabricated employers)\n"
                "- follow_up: polite 2-sentence 72-hour follow-up message."
            )
            try:
                ai_out, model_used = complete_json(
                    prompt,
                    system="You write high-signal LinkedIn replies and connection notes strictly grounded in verified candidate facts.",
                    config=llm_cfg,
                )
                if isinstance(ai_out.get("connection_note"), str) and ai_out["connection_note"].strip():
                    connection_note = ai_out["connection_note"].strip()[:298]
                if isinstance(ai_out.get("dm_reply"), str) and ai_out["dm_reply"].strip():
                    dm_reply = ai_out["dm_reply"].strip()[:3800]
                if isinstance(ai_out.get("follow_up"), str) and ai_out["follow_up"].strip():
                    follow_up = ai_out["follow_up"].strip()[:1200]
            except Exception:
                pass

        saved_row = None
        if data.save_draft:
            subject = f"LinkedIn ({label_purpose(data.purpose)}): {role_phrase} — {data.company}"
            saved_row = db.execute(
                """INSERT INTO outreach_drafts
                       (owner_id, company, role_title, recipient_name, recipient_channel, tone, subject, body, status)
                   VALUES (%s, %s, %s, %s, 'linkedin', %s, %s, %s, 'ready')
                   RETURNING id, job_id, application_id, company, role_title, recipient_name,
                             recipient_channel, tone, subject, body, status, sent_at, created_at, updated_at""",
                (owner, data.company, role_phrase[:220], data.recipient_name, data.tone, subject[:220], dm_reply),
            ).fetchone()
        record_audit(
            db,
            owner,
            "outreach.connection_pack",
            details={"company": data.company, "purpose": data.purpose, "model": model_used},
            request=request,
        )

    return {
        "model": model_used,
        "connection_note": connection_note,
        "connection_note_chars": len(connection_note),
        "dm_reply": dm_reply,
        "follow_up": follow_up,
        "draft": saved_row,
    }


def label_purpose(purpose: str) -> str:
    return {
        "recruiter_reply": "Recruiter Reply",
        "connection_request": "Connection Note",
        "referral_ask": "Referral Ask",
        "follow_up": "Follow-up",
    }.get(purpose, purpose)


@router.delete("/{draft_id}", dependencies=MUTATION, status_code=204)
def delete_outreach(owner: Owner, draft_id: UUID):
    with connect() as db:
        deleted = db.execute(
            "DELETE FROM outreach_drafts WHERE id = %s AND owner_id = %s RETURNING id",
            (draft_id, owner),
        ).fetchone()
        if not deleted:
            raise HTTPException(404, "Outreach draft not found")
