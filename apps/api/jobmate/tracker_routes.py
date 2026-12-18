from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .dry_run_plan import compute_run_progress
from .models import StrictModel
from .tracking import TRANSITIONS, application_key, public_posting_url, validate_receipt, validate_transition
from .user_intent import ensure_outreach_draft_for_job, record_implicit_interest

router = APIRouter(prefix="/api/applications", tags=["Application tracker"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
State = Literal["saved", "queued", "needs_approval", "applied", "referral_requested", "replied",
                "interview", "offer", "rejected", "failed"]


class Receipt(StrictModel):
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
    source: Literal["confirmation_page", "confirmation_email"]
    excerpt: Note
    submitted_at: datetime | None = None
    submitted_on: date | None = None


class ApplicationInput(StrictModel):
    job_id: int | None = Field(None, ge=1, le=9_223_372_036_854_775_807)
    company: ShortText | None = None
    title: ShortText | None = None
    posting_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] | None = None
    receipt: Receipt | None = None


class StatusUpdate(StrictModel):
    revision: int = Field(ge=1)
    state: State
    note: Note | None = None


SUMMARY = """id, job_id, company, title, posting_url, state, revision, receipt_ref,
             receipt_source, receipt_excerpt, applied_at, applied_on, created_at, updated_at"""


def record_event(db, row, note=None):
    db.execute(
        "INSERT INTO application_tracking_events (application_id, state, note) VALUES (%s, %s, %s)",
        (row["id"], row["state"], note),
    )


def suppress_duplicate_routes(db, owner, key):
    db.execute(
        """UPDATE job_routes AS route
           SET strategy = 'SKIP', channel = NULL, destination = NULL, fallback = NULL,
               reason = 'A confirmed application already exists for this company and role.',
               evidence = jsonb_set(route.evidence, '{already_applied}', 'true'::jsonb),
               decided_at = now()
           FROM jobs AS job, profile_revisions AS profile
           WHERE route.job_id = job.id AND job.company_title_hash = %s
             AND route.profile_revision_id = profile.id AND profile.owner_id = %s""",
        (key, owner),
    )


def get_job_info(db, data):
    if data.job_id:
        if any((data.company, data.title, data.posting_url)):
            raise HTTPException(422, "Use the job ID or supply external posting details")
        job = db.execute("SELECT company, title, apply_url FROM jobs WHERE id = %s", (data.job_id,)).fetchone()
        if not job:
            raise HTTPException(404, "Job not found")
        return job["company"], job["title"], job["apply_url"]
    if not all((data.company, data.title, data.posting_url)):
        raise HTTPException(422, "The external posting needs a company, title and public HTTPS URL")
    return data.company, data.title, data.posting_url


@router.get("")
def list_applications(owner: Owner, state: State | None = None, limit: int = Query(50, ge=1, le=100)):
    with connect() as db:
        rows = db.execute(
            f"""SELECT {SUMMARY} FROM tracked_applications WHERE owner_id = %s
                AND (%s::text IS NULL OR state = %s) ORDER BY updated_at DESC LIMIT %s""",
            (owner, state, state, limit),
        ).fetchall()
        for r in rows:
            dr = None
            if r.get("job_id"):
                dr = db.execute(
                    """SELECT id, ats_type, state, fields, answers, audit, updated_at
                       FROM application_dry_runs
                       WHERE owner_id = %s AND job_id = %s
                       ORDER BY updated_at DESC LIMIT 1""",
                    (owner, r["job_id"]),
                ).fetchone()
            if dr:
                prog = compute_run_progress(
                    state=dr["state"],
                    audit=dr.get("audit"),
                    fields=dr.get("fields"),
                    answers=dr.get("answers"),
                    tracked_state=r["state"],
                    receipt_ref=r.get("receipt_ref"),
                )
                r["dry_run"] = {"id": dr["id"], "ats_type": dr["ats_type"], "state": dr["state"], **prog}
            elif r.get("receipt_ref") or r["state"] in {"applied", "replied", "interview", "offer"}:
                r["dry_run"] = {"id": None, "progress_pct": 100, "form_pct": 100, "current_stage": "Submitted & receipt verified"}
            else:
                r["dry_run"] = {"id": None, "progress_pct": 10 if r["state"] == "saved" else 20, "form_pct": 0, "current_stage": f"Tracked ({r['state'].replace('_', ' ')})"}
    return {"applications": rows}


@router.get("/{application_id}")
def read_application(owner: Owner, application_id: UUID):
    with connect() as db:
        row = db.execute(
            f"SELECT {SUMMARY} FROM tracked_applications WHERE id = %s AND owner_id = %s",
            (application_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Application not found")
        row["allowed_transitions"] = sorted(TRANSITIONS[row["state"]])
        row["history"] = db.execute(
            """SELECT state, note, occurred_at FROM application_tracking_events
               WHERE application_id = %s ORDER BY id""", (application_id,),
        ).fetchall()
        dr = None
        if row.get("job_id"):
            dr = db.execute(
                """SELECT id, ats_type, state, reason, fields, answers, audit, updated_at
                   FROM application_dry_runs
                   WHERE owner_id = %s AND job_id = %s
                   ORDER BY updated_at DESC LIMIT 1""",
                (owner, row["job_id"]),
            ).fetchone()
        if dr:
            prog = compute_run_progress(
                state=dr["state"],
                audit=dr.get("audit"),
                fields=dr.get("fields"),
                answers=dr.get("answers"),
                tracked_state=row["state"],
                receipt_ref=row.get("receipt_ref"),
            )
            row["dry_run"] = {
                "id": dr["id"],
                "ats_type": dr["ats_type"],
                "state": dr["state"],
                "reason": dr.get("reason"),
                "audit": dr.get("audit") or [],
                **prog,
            }
    return row


@router.post("", dependencies=MUTATION)
def record_application(owner: Owner, data: ApplicationInput):
    receipt = data.receipt
    applied_on = None
    try:
        if receipt:
            applied_on = validate_receipt(receipt.reference, receipt.excerpt, receipt.submitted_at, receipt.submitted_on)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        company, title, url = get_job_info(db, data)
        try:
            url = public_posting_url(url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        key = application_key(company, title)
        prior = db.execute(
            f"""SELECT {SUMMARY} FROM tracked_applications
                WHERE owner_id = %s AND company_title_hash = %s""", (owner, key),
        ).fetchone()
        if prior and (not receipt or prior["receipt_ref"] == receipt.reference):
            return prior
        if prior and prior["receipt_ref"]:
            raise HTTPException(409, "This employer and role already have a receipt")

        if receipt:
            if db.execute(
                """SELECT 1 FROM tracked_applications WHERE owner_id = %s AND lower(company) = lower(%s)
                   AND receipt_ref = %s""", (owner, company, receipt.reference),
            ).fetchone():
                raise HTTPException(409, "This employer receipt is already recorded for another role")
            if prior:
                row = db.execute(
                    f"""UPDATE tracked_applications
                        SET state = CASE WHEN state IN ('saved', 'queued', 'needs_approval', 'referral_requested', 'failed')
                                         THEN 'applied' ELSE state END,
                            receipt_ref = %s, receipt_source = %s, receipt_excerpt = %s, applied_at = %s, applied_on = %s,
                            revision = revision + 1, updated_at = now()
                        WHERE id = %s RETURNING {SUMMARY}""",
                    (receipt.reference, receipt.source, receipt.excerpt, receipt.submitted_at, applied_on, prior["id"]),
                ).fetchone()
                record_event(db, row, "Employer confirmation recorded")
                suppress_duplicate_routes(db, owner, key)
                ensure_outreach_draft_for_job(db, owner, data.job_id, company=company, role_title=title, application_id=row["id"])
                return row

        row = db.execute(
            f"""INSERT INTO tracked_applications
                    (owner_id, job_id, company, title, company_title_hash, posting_url, state,
                     receipt_ref, receipt_source, receipt_excerpt, applied_at, applied_on)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {SUMMARY}""",
            (owner, data.job_id, company, title, key, url, "applied" if receipt else "saved",
             receipt.reference if receipt else None, receipt.source if receipt else None,
             receipt.excerpt if receipt else None, receipt.submitted_at if receipt else None, applied_on),
        ).fetchone()
        record_event(db, row, "Employer confirmation recorded" if receipt else None)
        if data.job_id:
            record_implicit_interest(db, owner, data.job_id)
        if receipt:
            suppress_duplicate_routes(db, owner, key)
            ensure_outreach_draft_for_job(db, owner, data.job_id, company=company, role_title=title, application_id=row["id"])
        return row


@router.patch("/{application_id}/status", dependencies=MUTATION)
def update_state(owner: Owner, application_id: UUID, change: StatusUpdate):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        row = db.execute(
            f"SELECT {SUMMARY} FROM tracked_applications WHERE id = %s AND owner_id = %s",
            (application_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Application not found")
        if change.revision != row["revision"]:
            raise HTTPException(409, "Refresh the application before changing status")
        if change.state == "applied":
            raise HTTPException(422, "Record an employer confirmation to mark an application applied")
        if change.state == row["state"]:
            return row
        try:
            validate_transition(row["state"], change.state)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        changed = db.execute(
            f"""UPDATE tracked_applications SET state = %s, revision = revision + 1, updated_at = now()
                WHERE id = %s RETURNING {SUMMARY}""", (change.state, application_id),
        ).fetchone()
        record_event(db, changed, change.note)
        return changed
