from typing import Annotated

from fastapi import APIRouter, Depends

from .auth import require_owner
from .db import connect
from .matches import current_inputs
from .scoring import ALGORITHM, score_job

router = APIRouter(prefix="/api", tags=["Workspace"])


@router.get("/summary")
def read_summary(owner: Annotated[int, Depends(require_owner)]):
    with connect() as db:
        inputs = current_inputs(db, owner)
        summary = db.execute(
            """
            WITH latest_jobs AS (
                SELECT job.id, job.company, job.title, job.first_seen_at, job.description,
                       job.locations, job.workplace, job.signature
                FROM matchable_jobs AS job
                ORDER BY job.first_seen_at DESC, job.id DESC LIMIT 10
            ),
            recent_activity AS (
                SELECT app.id AS application_id, app.company, app.title, event.state,
                       event.occurred_at, event.id AS event_id
                FROM application_tracking_events AS event
                JOIN tracked_applications AS app ON app.id = event.application_id
                WHERE app.owner_id = %(owner)s AND event.occurred_at >= now() - interval '24 hours'
                ORDER BY event.occurred_at DESC, event.id DESC
                LIMIT 10
            )
            SELECT now() AS as_of,
                (SELECT count(*) FROM matchable_jobs
                 WHERE first_seen_at >= now() - interval '24 hours') AS new_listing_count,
                (SELECT count(*) FROM application_dry_runs
                 WHERE owner_id = %(owner)s AND state = 'needs_approval') AS awaiting_review_count,
                (SELECT count(*) FROM tracked_applications
                 WHERE owner_id = %(owner)s AND receipt_ref IS NOT NULL
                   AND applied_on = (now() AT TIME ZONE 'Asia/Kolkata')::date) AS submitted_today_count,
                (SELECT coalesce(jsonb_agg(to_jsonb(job) ORDER BY first_seen_at DESC, id DESC), '[]')
                 FROM (
                     SELECT recent.id, recent.company, recent.title, recent.first_seen_at,
                            recent.description, recent.locations, recent.workplace, scored.score,
                            scored.job_id IS NOT NULL AS has_score
                     FROM latest_jobs AS recent
                     LEFT JOIN job_matches AS scored ON scored.job_id = recent.id
                       AND scored.job_signature = recent.signature
                       AND scored.profile_revision_id = %(revision)s
                       AND scored.preferences_hash = %(digest)s AND scored.algorithm = %(algorithm)s
                     ORDER BY recent.first_seen_at DESC, recent.id DESC LIMIT 10
                 ) AS job) AS recent_listings,
                (SELECT coalesce(jsonb_agg(to_jsonb(activity) ORDER BY occurred_at DESC, event_id DESC), '[]')
                 FROM recent_activity AS activity) AS application_activity
            """,
            {"owner": owner, "revision": inputs[0] if inputs else None,
             "digest": inputs[3] if inputs else None, "algorithm": ALGORITHM},
        ).fetchone()
    for job in summary["recent_listings"]:
        has_score = job.pop("has_score")
        if inputs and not has_score:
            job["score"] = score_job(inputs[1], inputs[2], job)["score"]
        del job["description"]
    return summary
