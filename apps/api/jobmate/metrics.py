from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from psycopg import OperationalError

from .db import connect
from .matches import current_inputs
from .scoring import ALGORITHM

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
PREVIEW_STATES = ("queued", "inspecting", "needs_approval", "approved", "rejected", "failed")


def snapshot(db):
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    ingestion = db.execute(
        """SELECT count(*) AS boards,
                  count(*) FILTER (WHERE failures > 0) AS failing,
                  count(*) FILTER (WHERE last_success_at IS NULL) AS never_succeeded
           FROM ingestion_status"""
    ).fetchone()
    active = db.execute("SELECT count(*) AS total FROM matchable_jobs").fetchone()["total"]
    inputs = current_inputs(db, 1)
    scored = 0
    if inputs:
        scored = db.execute(
            """SELECT count(*) AS total FROM job_matches AS match
               JOIN matchable_jobs AS job ON job.id = match.job_id AND job.signature = match.job_signature
               WHERE match.profile_revision_id = %s AND match.preferences_hash = %s AND match.algorithm = %s""",
            (inputs[0], inputs[3], ALGORITHM),
        ).fetchone()["total"]

    previews = {
        row["state"]: row["total"] for row in db.execute(
            "SELECT state, count(*) AS total FROM application_dry_runs GROUP BY state"
        ).fetchall()
    }
    receipts = db.execute(
        "SELECT count(*) AS total FROM tracked_applications WHERE receipt_ref IS NOT NULL"
    ).fetchone()["total"]
    paused = db.execute(
        "SELECT coalesce((SELECT previews_paused::int FROM owner WHERE id = 1), 0) AS paused"
    ).fetchone()["paused"]
    return (
        ("ingestion_boards", "Boards with ingestion attempts recorded.", {"": ingestion["boards"]}),
        ("ingestion_failing_boards", "Boards with a current failure streak.", {"": ingestion["failing"]}),
        ("ingestion_never_succeeded_boards", "Attempted boards with no successful snapshot.", {"": ingestion["never_succeeded"]}),
        ("active_jobs", "Postings with an active observation.", {"": active}),
        ("scored_active_jobs", "Active postings scored for the current profile and preferences.", {"": scored}),
        ("application_previews", "Current preview records by state.", {
            f'{{state="{state}"}}': previews.get(state, 0) for state in PREVIEW_STATES
        }),
        ("application_receipts", "Tracked applications with an employer receipt.", {"": receipts}),
        ("application_previews_paused", "Whether starting previews is paused.", {"": paused}),
    )


@app.get("/metrics")
def read_metrics():
    try:
        with connect() as db:
            groups = snapshot(db)
    except OperationalError as exc:
        raise HTTPException(503, "Metrics unavailable") from exc
    lines = []
    for suffix, description, values in groups:
        name = f"jobmate_{suffix}"
        lines.extend((f"# HELP {name} {description}", f"# TYPE {name} gauge"))
        lines.extend(f"{name}{labels} {value}" for labels, value in values.items())
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
