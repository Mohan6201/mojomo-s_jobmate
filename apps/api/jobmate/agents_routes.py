from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, StringConstraints

from .agents.graph import run_job_agents
from .auth import require_owner, require_same_origin, require_scope
from .db import connect
from .matches import current_inputs, rebuild_unscored
from .models import StrictModel
from .routes_store import rebuild_routes
from .security_routes import record_audit

router = APIRouter(prefix="/api", tags=["Agents & Capture"])
Owner = Annotated[int, Depends(require_owner)]
CaptureOwner = Annotated[int, Depends(require_scope("jobs:ingest"))]
MUTATION = [Depends(require_same_origin)]

CaptureSource = Literal[
    "greenhouse", "lever", "ashby", "workday", "smartrecruiters",
    "recruitee", "remotive", "linkedin", "naukri", "external"
]


class CaptureJobIn(StrictModel):
    apply_url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1200)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=300)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30000)] = ""
    locations: list[Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]] = Field(default_factory=list, max_length=10)
    workplace: Literal["remote", "hybrid", "onsite"] | None = None
    source: CaptureSource | None = None
    run_agents: bool = True
    notify: bool = False


class AgentRunRequest(StrictModel):
    notify: bool = False


def _infer_ats(url: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    host = (urlsplit(url).hostname or "").lower()
    if "linkedin.com" in host:
        return "linkedin"
    if "naukri.com" in host:
        return "naukri"
    if "greenhouse.io" in host:
        return "greenhouse"
    if "lever.co" in host:
        return "lever"
    if "ashbyhq.com" in host:
        return "ashby"
    if "myworkdayjobs.com" in host:
        return "workday"
    if "smartrecruiters.com" in host:
        return "smartrecruiters"
    if "recruitee.com" in host:
        return "recruitee"
    if "remotive.com" in host:
        return "remotive"
    return "external"


@router.post("/jobs/capture", dependencies=MUTATION, status_code=201)
def capture_job(owner: CaptureOwner, data: CaptureJobIn, request: Request):
    parsed = urlsplit(data.apply_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise HTTPException(422, "Job URL must start with https://")
    ats_type = _infer_ats(data.apply_url, data.source)
    comp_hash = hashlib.sha256(
        "\0".join([" ".join(data.company.casefold().split()), " ".join(data.title.casefold().split())]).encode()
    ).hexdigest()
    ext_id = hashlib.sha256(data.apply_url.encode()).hexdigest()[:32]
    desc = data.description or f"{data.title} at {data.company}"

    with connect() as db:
        row = db.execute(
            """INSERT INTO jobs (apply_url, company, title, company_title_hash, locations, workplace, description, ats_type)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (apply_url) DO UPDATE
                 SET title = excluded.title,
                     company = excluded.company,
                     description = CASE WHEN length(excluded.description) > length(jobs.description)
                                        THEN excluded.description ELSE jobs.description END,
                     last_seen_at = now()
               RETURNING id, apply_url, company, title, ats_type""",
            (data.apply_url, data.company, data.title, comp_hash, data.locations, data.workplace, desc, ats_type),
        ).fetchone()
        db.execute(
            """INSERT INTO job_observations
                   (source, board, external_id, job_id, listing_url, source_timestamp, source_timestamp_kind)
               VALUES ('capture', %s, %s, %s, %s, %s, 'captured')
               ON CONFLICT (source, board, external_id) DO UPDATE SET last_seen_at = now(), expired_at = NULL""",
            (ats_type, ext_id, row["id"], data.apply_url, datetime.now(timezone.utc)),
        )
        inputs = current_inputs(db, owner)
        if inputs is not None:
            rebuild_unscored(db, owner, inputs, limit=100)
        rebuild_routes(db, owner)
        agent_run = (
            run_job_agents(db, owner, row["id"], notify=data.notify, workflow_name="live_capture")
            if data.run_agents
            else None
        )
        record_audit(
            db,
            owner,
            "job.captured",
            details={"job_id": row["id"], "ats_type": ats_type, "company": data.company},
            request=request,
        )
    return {"job": row, "agent_run": agent_run}


@router.post("/agents/jobs/{job_id}/run", dependencies=MUTATION)
def execute_job_agents(owner: Owner, job_id: int, body: AgentRunRequest | None = None):
    notify = bool(body and body.notify)
    with connect() as db:
        run = run_job_agents(db, owner, job_id, notify=notify, workflow_name="job_copilot")
    if run["status"] == "failed":
        raise HTTPException(404, run["summary"])
    return run


@router.post("/agents/radar-sweep", dependencies=MUTATION)
def run_radar_sweep(owner: Owner, limit: int = Query(5, ge=1, le=15)):
    """Evaluate top newly discovered high-fit matches not yet pushed via Telegram/WhatsApp."""
    with connect() as db:
        pref_row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
        min_score = int(((pref_row or {}).get("settings") or {}).get("min_match_score") or 50)
        candidates = db.execute(
            """SELECT DISTINCT ON (m.job_id) m.job_id, m.score, j.first_seen_at
               FROM job_matches m
               JOIN jobs j ON j.id = m.job_id
               WHERE m.score >= %s
                 AND EXISTS (SELECT 1 FROM job_observations o WHERE o.job_id = j.id AND o.expired_at IS NULL)
                 AND NOT EXISTS (
                     SELECT 1 FROM notification_deliveries n
                     WHERE n.owner_id = %s AND n.job_id = m.job_id AND n.status = 'sent'
                 )
               ORDER BY m.job_id, m.scored_at DESC
               LIMIT %s""",
            (min_score, owner, limit),
        ).fetchall()
        runs = [
            run_job_agents(db, owner, c["job_id"], notify=True, workflow_name="radar_sweep")
            for c in candidates
        ]
    return {"evaluated": len(runs), "runs": runs}


@router.get("/agents/runs")
def list_agent_runs(owner: Owner, job_id: int | None = Query(default=None, ge=1), limit: int = Query(25, ge=1, le=100)):
    with connect() as db:
        if job_id is not None:
            rows = db.execute(
                """SELECT id, job_id, workflow_name, status, summary, steps, blockers,
                          tailored_kit, interview_prep, started_at, finished_at
                   FROM agent_runs
                   WHERE owner_id = %s AND job_id = %s
                   ORDER BY started_at DESC
                   LIMIT %s""",
                (owner, job_id, limit),
            ).fetchall()
        else:
            rows = db.execute(
                """SELECT r.id, r.job_id, j.company, j.title, r.workflow_name, r.status, r.summary,
                          r.steps, r.blockers, r.tailored_kit, r.interview_prep, r.started_at, r.finished_at
                   FROM agent_runs r
                   LEFT JOIN jobs j ON j.id = r.job_id
                   WHERE r.owner_id = %s
                   ORDER BY r.started_at DESC
                   LIMIT %s""",
                (owner, limit),
            ).fetchall()
    return {"runs": rows}
