from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .matches import current_inputs
from .models import StrictModel
from .routes_store import BUDGET_TIMEZONE, rebuild_routes
from .routing import PORTAL_HOSTS, allowed_destination

router = APIRouter(prefix="/api", tags=["Job routing"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]


class RouteEvidenceInput(StrictModel):
    job_id: int = Field(ge=1)
    kind: Literal["referrer", "recruiter", "portal"]
    channel: Literal["email", "linkedin", "naukri", "internshala"]
    destination: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] | None = None
    contact_label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] | None = None


@router.get("/route-evidence")
def list_route_evidence(owner: Owner, job_id: int | None = Query(None, ge=1)):
    with connect() as db:
        rows = db.execute(
            """SELECT e.job_id, j.company, j.title, e.kind, e.channel, e.destination,
                      e.contact_label, e.verified_at
               FROM job_route_evidence AS e
               JOIN jobs AS j ON j.id = e.job_id
               WHERE e.owner_id = %s AND e.revoked_at IS NULL
                 AND (%s::bigint IS NULL OR e.job_id = %s)
               ORDER BY e.verified_at DESC""",
            (owner, job_id, job_id),
        ).fetchall()
    return {"evidence": rows}


@router.post("/route-evidence", dependencies=MUTATION, status_code=201)
def save_route_evidence(owner: Owner, data: RouteEvidenceInput):
    dest = (data.destination or "").strip() or None
    if data.kind == "portal":
        if data.channel not in {"linkedin", "naukri", "internshala"}:
            raise HTTPException(422, "Portal links require a portal channel")
        verified = allowed_destination(dest, PORTAL_HOSTS.get(data.channel, set()))
        if not verified:
            raise HTTPException(422, f"Enter a valid HTTPS {data.channel} job URL")
        dest = verified
    elif data.kind == "referrer":
        if data.channel not in {"email", "linkedin"}:
            raise HTTPException(422, "Referrers must use email or LinkedIn")
        dest = None
    else:
        if data.channel != "email":
            raise HTTPException(422, "Recruiter route evidence must use email")
        dest = None

    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        if not db.execute("SELECT 1 FROM jobs WHERE id = %s", (data.job_id,)).fetchone():
            raise HTTPException(404, "Job not found")
        row = db.execute(
            """INSERT INTO job_route_evidence
                   (owner_id, job_id, kind, channel, destination, contact_label, verified_at, revoked_at)
               VALUES (%s, %s, %s, %s, %s, %s, now(), NULL)
               ON CONFLICT (owner_id, job_id, kind, channel)
               DO UPDATE SET destination = excluded.destination,
                             contact_label = excluded.contact_label,
                             verified_at = now(), revoked_at = NULL
               RETURNING job_id, kind, channel, destination, contact_label, verified_at""",
            (owner, data.job_id, data.kind, data.channel, dest, data.contact_label),
        ).fetchone()
        inputs = current_inputs(db, owner)
        if inputs:
            rebuild_routes(db, owner, inputs, data.job_id - 1, 1, data.job_id)
    return row


@router.delete("/route-evidence", dependencies=MUTATION, status_code=204)
def revoke_route_evidence(
    owner: Owner,
    job_id: int = Query(ge=1),
    kind: Literal["referrer", "recruiter", "portal"] = Query(...),
    channel: Literal["email", "linkedin", "naukri", "internshala"] = Query(...),
):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        updated = db.execute(
            """UPDATE job_route_evidence SET revoked_at = now()
               WHERE owner_id = %s AND job_id = %s AND kind = %s AND channel = %s AND revoked_at IS NULL""",
            (owner, job_id, kind, channel),
        )
        if not updated.rowcount:
            raise HTTPException(404, "Route evidence not found")
        inputs = current_inputs(db, owner)
        if inputs:
            rebuild_routes(db, owner, inputs, job_id - 1, 1, job_id)


@router.get("/routes/budgets")
def read_route_budgets(owner: Owner):
    with connect() as db:
        inputs = current_inputs(db, owner)
        channels = inputs[2]["channels"] if inputs else {}
        counts = db.execute(
            """WITH local_day AS (
                   SELECT date_trunc('day', now() AT TIME ZONE %s) AS day
               )
               SELECT channel, action, count(*) AS count
               FROM job_action_receipts CROSS JOIN local_day
               WHERE owner_id = %s AND occurred_at >= (day AT TIME ZONE %s)
                   AND occurred_at < ((day + interval '1 day') AT TIME ZONE %s)
               GROUP BY channel, action""",
            (BUDGET_TIMEZONE, owner, BUDGET_TIMEZONE, BUDGET_TIMEZONE),
        ).fetchall()
    usage = {(row["channel"], row["action"]): row["count"] for row in counts}
    return {
        "timezone": BUDGET_TIMEZONE,
        "channels": {
            channel: {
                "enabled": cfg.get("enabled", False),
                "application_limit": cfg.get("daily_limit", 0),
                "application_used": usage.get((channel, "application"), 0),
                "outreach_limit": cfg.get("outreach_limit", 0),
                "outreach_used": usage.get((channel, "outreach"), 0),
            }
            for channel, cfg in sorted(channels.items())
        },
    }
