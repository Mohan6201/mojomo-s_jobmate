from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from psycopg.types.json import Jsonb

from .auth import require_owner, require_same_origin
from .db import connect
from .matches import current_inputs, rankings, rebuild
from .review_agents import CHECKS, fit_agent, review_agent, route_agent
from .routes_store import rebuild_routes

router = APIRouter(prefix="/api", tags=["Job review"])
Owner = Annotated[int, Depends(require_owner)]
JobId = Annotated[int, Path(ge=1, le=2**63 - 1)]


@router.get("/job-reviews/{job_id}")
def last_review(owner: Owner, job_id: JobId):
    with connect() as db:
        record = db.execute(
            "SELECT report, updated_at FROM job_reviews WHERE owner_id = %s AND job_id = %s",
            (owner, job_id),
        ).fetchone()
        return record


@router.post("/job-reviews/{job_id}", dependencies=[Depends(require_same_origin)])
def run_review(owner: Owner, job_id: JobId):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        inputs = current_inputs(db, owner)
        if not inputs:
            raise HTTPException(409, "Approve profile facts before reviewing a listing.")
        job = db.execute("SELECT signature FROM matchable_jobs WHERE id = %s", (job_id,)).fetchone()
        if not job:
            raise HTTPException(404, "This listing is no longer active.")
        rebuild(db, inputs, job_id - 1, 1)
        rebuild_routes(db, owner, inputs, job_id - 1, 1, job_id)
        matches = rankings(db, inputs, 1, 0, job_id=job_id)
        if not matches:
            raise HTTPException(409, "The listing changed during review. Try again.")
        fit = fit_agent(matches[0])
        route = route_agent(matches[0])
    order = review_agent(fit, route)
    report = {"fit": fit, "route": route, "checklist": [CHECKS[key] for key in order], "mode": "rules"}
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        latest = current_inputs(db, owner)
        current_job = db.execute("SELECT signature FROM matchable_jobs WHERE id = %s", (job_id,)).fetchone()
        if not latest or (latest[0], latest[3]) != (inputs[0], inputs[3]) or current_job != job:
            raise HTTPException(409, "Your profile, preferences, or the listing changed. Run the review again.")
        return db.execute(
            """INSERT INTO job_reviews (owner_id, job_id, report) VALUES (%s, %s, %s)
               ON CONFLICT (owner_id, job_id) DO UPDATE SET report = excluded.report, updated_at = now()
               RETURNING report, updated_at""",
            (owner, job_id, Jsonb(report)),
        ).fetchone()
