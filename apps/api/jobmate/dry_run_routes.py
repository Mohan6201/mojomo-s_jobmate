import time
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .dry_run_plan import MAX_FIELDS, inspection_target, reviewed_answers
from .matches import current_inputs
from .models import StrictModel
from .routing import REVISION
from .scoring import ALGORITHM

router = APIRouter(prefix="/api/dry-runs", tags=["Application dry runs"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    approved: bool
    answers: dict[Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]?$")],
                  Annotated[str, StringConstraints(max_length=2000)]] = Field(default_factory=dict, max_length=60)


class PreviewControl(StrictModel):
    paused: bool = Field(strict=True)


@router.get("/control", response_model=PreviewControl)
def read_preview_control(owner: Owner):
    with connect() as db:
        return db.execute(
            "SELECT previews_paused AS paused FROM owner WHERE id = %s", (owner,),
        ).fetchone()


@router.put("/control", response_model=PreviewControl, dependencies=MUTATION)
def set_preview_control(owner: Owner, data: PreviewControl):
    with connect() as db:
        return db.execute(
            "UPDATE owner SET previews_paused = %s WHERE id = %s RETURNING previews_paused AS paused",
            (data.paused, owner),
        ).fetchone()


@router.post("", dependencies=MUTATION, status_code=201)
def enqueue(owner: Owner, job_id: int = Query(ge=1)):
    with connect() as db:
        control = db.execute(
            "SELECT previews_paused FROM owner WHERE id = %s FOR UPDATE", (owner,),
        ).fetchone()
        if control["previews_paused"]:
            raise HTTPException(409, "Application previews are paused. Resume them from the workspace.")
        inputs = current_inputs(db, owner)
        if inputs is None:
            raise HTTPException(409, "Approve a profile before starting a dry run")
        revision, _, preferences, digest = inputs
        if not preferences.get("channels", {}).get("employer_ats", {}).get("enabled"):
            raise HTTPException(409, "Enable the employer ATS channel before starting a dry run")
        job = db.execute(
            """SELECT job.signature, job.ats_type, route.destination
               FROM matchable_jobs AS job JOIN job_routes AS route ON route.job_id = job.id
               WHERE job.id = %s AND route.profile_revision_id = %s AND route.preferences_hash = %s
                 AND route.algorithm = %s AND route.strategy_revision = %s
                 AND route.strategy = 'DIRECT_ATS' AND route.job_signature = job.signature
                 AND route.destination = job.apply_url
                 AND (route.decided_at AT TIME ZONE 'Asia/Kolkata')::date =
                     (now() AT TIME ZONE 'Asia/Kolkata')::date""",
            (job_id, revision, digest, ALGORITHM, REVISION),
        ).fetchone()
        if not job:
            raise HTTPException(409, "A current direct ATS recommendation is required")
        try:
            destination = inspection_target(job["ats_type"], job["destination"])
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if db.execute(
            """SELECT 1 FROM job_action_receipts AS receipt JOIN jobs AS applied ON applied.id = receipt.job_id
               WHERE receipt.owner_id = %s AND receipt.action = 'application'
                 AND applied.company_title_hash = (SELECT company_title_hash FROM jobs WHERE id = %s)
               UNION ALL
               SELECT 1 FROM tracked_applications WHERE owner_id = %s AND receipt_ref IS NOT NULL
                 AND company_title_hash = (SELECT company_title_hash FROM jobs WHERE id = %s)
               LIMIT 1""",
            (owner, job_id, owner, job_id),
        ).fetchone():
            raise HTTPException(409, "A confirmed application already exists for this company and role")
        row = db.execute(
            """INSERT INTO application_dry_runs
                   (owner_id, profile_revision_id, job_id, preferences_hash, job_signature, ats_type,
                    destination, audit)
               VALUES (%s, %s, %s, %s, %s, %s, %s,
                       jsonb_build_array(jsonb_build_object('event','queued','at',now())))
               ON CONFLICT (owner_id, job_id) WHERE state IN ('queued', 'inspecting', 'needs_approval')
               DO NOTHING RETURNING id, job_id, state""",
            (owner, revision, job_id, digest, job["signature"], job["ats_type"], destination),
        ).fetchone()
        if not row:
            raise HTTPException(409, "A dry run is already active for this job")
        return row


@router.get("")
def list_runs(owner: Owner, limit: int = Query(50, ge=1, le=100)):
    with connect() as db:
        rows = db.execute(
            """SELECT run.id, run.job_id, job.title, job.company, run.state, run.reason, run.updated_at
               FROM application_dry_runs AS run JOIN jobs AS job ON run.job_id = job.id
               WHERE run.owner_id = %s ORDER BY run.created_at DESC LIMIT %s""", (owner, limit),
        ).fetchall()
    return {"runs": rows}


@router.get("/{run_id}")
def read_run(owner: Owner, run_id: UUID):
    with connect() as db:
        run = db.execute(
            """SELECT id, job_id, destination, state, draft, fields, answers, reason, review_version,
                      audit, created_at, updated_at
               FROM application_dry_runs WHERE id = %s AND owner_id = %s""", (run_id, owner),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Dry run not found")
        run["artifacts"] = [row["kind"] for row in db.execute(
            "SELECT kind FROM dry_run_artifacts WHERE run_id = %s ORDER BY kind", (run_id,)
        ).fetchall()]
        return run


@router.get("/{run_id}/artifacts/{kind}")
def read_artifact(owner: Owner, run_id: UUID, kind: Literal["fields", "preview"]):
    with connect() as db:
        artifact = db.execute(
            """SELECT artifact.image FROM dry_run_artifacts AS artifact
               JOIN application_dry_runs AS run ON run.id = artifact.run_id
               WHERE run.owner_id = %s AND run.id = %s AND artifact.kind = %s""",
            (owner, run_id, kind),
        ).fetchone()
        if not artifact:
            raise HTTPException(404, "Artifact not found")
        return Response(bytes(artifact["image"]), media_type="image/png")


@router.post("/{run_id}/fill", dependencies=MUTATION)
def prepare_fill(owner: Owner, run_id: UUID):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR SHARE", (owner,))
        inputs = current_inputs(db, owner)
        run = db.execute(
            """SELECT run.destination, run.state, run.profile_revision_id, run.preferences_hash,
                      run.job_signature, run.fields, run.answers, job.signature AS live_signature
               FROM application_dry_runs AS run
               LEFT JOIN matchable_jobs AS job ON job.id = run.job_id
               WHERE run.id = %s AND run.owner_id = %s""",
            (run_id, owner),
        ).fetchone()
        if run is None:
            raise HTTPException(404, "Dry run not found")
        if (run["state"] != "approved" or inputs is None or inputs[0] != run["profile_revision_id"]
                or inputs[3] != run["preferences_hash"] or run["job_signature"] != run["live_signature"]):
            raise HTTPException(409, "Approve a current preview before preparing autofill.")
        answers = [
            {"label": field["label"], "type": field["type"], "value": run["answers"][field["id"]]}
            for field in run["fields"]
            if (field["type"] in {"text", "email", "tel", "url", "textarea"}
                and field["label"] != "Unlabeled field" and run["answers"].get(field["id"]))
        ]
        if not answers:
            raise HTTPException(409, "There are no approved text answers that can be filled.")
        return {"kind": "jobmate-reviews-v1", "destination": run["destination"], "answers": answers,
                "created_at": time.time_ns() // 1_000_000}


@router.post("/{run_id}/review", dependencies=MUTATION)
def review_run(owner: Owner, run_id: UUID, review: Review):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        inputs = current_inputs(db, owner)
        run = db.execute(
            """SELECT run.profile_revision_id, run.preferences_hash, run.job_signature, run.state,
                      run.fields, run.answers, run.review_version, live.signature AS live_signature
               FROM application_dry_runs AS run LEFT JOIN matchable_jobs AS live ON live.id = run.job_id
               WHERE run.id = %s AND run.owner_id = %s FOR UPDATE OF run""", (run_id, owner),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Dry run not found")
        if run["state"] != "needs_approval" or run["review_version"] != review.version:
            raise HTTPException(409, "The review is no longer current")
        if review.approved and (inputs is None or inputs[0] != run["profile_revision_id"]
              or inputs[3] != run["preferences_hash"] or run["job_signature"] != run["live_signature"]):
            raise HTTPException(409, "The profile, preferences, or posting changed. Reject and rebuild the dry run.")
        if len(review.answers) > MAX_FIELDS:
            raise HTTPException(422, "Too many review answers")
        try:
            answers = reviewed_answers(run["fields"], run["answers"], review.answers, review.approved)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        state = "approved" if review.approved else "rejected"
        return db.execute(
            """UPDATE application_dry_runs SET state = %s, answers = %s, review_version = review_version + 1,
                   updated_at = now(), audit = audit || jsonb_build_array(jsonb_build_object('event', %s::text, 'at', now()))
               WHERE id = %s RETURNING id, state, review_version""",
            (state, Jsonb(answers), state, run_id),
        ).fetchone()
