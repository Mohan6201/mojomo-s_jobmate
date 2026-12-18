import asyncio
import hashlib
import logging
import re
import os
from contextlib import aclosing, asynccontextmanager, suppress
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import AsyncConnection, OperationalError
from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from .auth import (COOKIE, clear_session_cookie, issue_session, public_origin,
                   require_owner, require_same_origin, session_digest, set_session_cookie)
from .agents_routes import router as agents_router
from .auth_routes import router as auth_router
from .boards_routes import router as boards_router
from .channels_routes import router as channels_router
from .discovery_routes import router as discovery_router
from .documents_routes import router as documents_router
from .dry_run_routes import router as dry_run_router
from .integrations_routes import router as integrations_router
from .interview_coach_routes import router as interview_coach_router
from .linkedin_routes import router as linkedin_router
from .network_routes import router as network_router
from .outreach_routes import router as outreach_router
from .profile_routes import router as profile_router
from .resume_routes import router as resume_router
from .resume_studio_routes import router as resume_studio_router
from .routing_routes import router as routing_router
from .security_routes import router as security_router
from .tracker_routes import router as tracker_router
from .summary_routes import router as summary_router
from .review_routes import router as review_router
from .updates_routes import router as updates_router
from .google_oidc import google_settings
from .db import connect
from .matches import current_inputs, profile_facets, rankings, rebuild, rebuild_unscored
from .roles import matching_targets
from .scoring import location_component
from .routes_store import rebuild_routes
from .identity import PASSWORD_VERSION, normalize_email, password_hash, password_matches
from .models import Credentials, Preferences, ProfileApproval, Short, StrictModel
from .resume import MAX_UPLOAD, ResumeError, extract_candidates, extract_text
from .user_intent import trigger_background_sync
from .workspace import mount_workspace
from .workspace_events import router as workspace_events_router, ws_router as workspace_ws_router

LOG = logging.getLogger("jobmate.api")


def score_unscored_jobs():
    from .agents.graph import run_job_agents
    from .vault import list_secret_summaries

    with connect() as db:
        owner_ids = [r["id"] for r in db.execute("SELECT id FROM owner ORDER BY id").fetchall()]
        for oid in owner_ids:
            inputs = current_inputs(db, oid)
            if inputs is None:
                continue
            total_scored = 0
            while True:
                batch = rebuild_unscored(db, oid, inputs, limit=500)
                total_scored += batch
                if batch < 500:
                    break
            if total_scored == 0:
                continue
            prefs = inputs[2]
            digest_on = bool((prefs.get("notifications") or {}).get("job_digest", True))
            if not digest_on:
                continue
            secrets_map = list_secret_summaries(db, oid)
            has_tg = bool(((secrets_map.get("telegram") or {}).get("metadata") or {}).get("paired"))
            has_wa = bool((secrets_map.get("whatsapp") or {}).get("configured"))
            if not (has_tg or has_wa):
                continue
            floor = max(60, int(prefs.get("min_match_score") or 70))
            fresh_hits = db.execute(
                """SELECT DISTINCT ON (m.job_id) m.job_id
                   FROM job_matches m
                   JOIN jobs j ON j.id = m.job_id
                   WHERE m.profile_revision_id = %s
                     AND m.preferences_hash = %s
                     AND m.score >= %s
                     AND j.first_seen_at >= now() - interval '90 minutes'
                     AND COALESCE(m.components #> '{title,evidence,matched_roles}', '[]'::jsonb) <> '[]'::jsonb
                     AND NOT EXISTS (
                         SELECT 1 FROM notification_deliveries n
                         WHERE n.owner_id = %s AND n.job_id = m.job_id AND n.status = 'sent'
                     )
                   ORDER BY m.job_id, m.score DESC
                   LIMIT 3""",
                (inputs[0], inputs[3], floor, oid),
            ).fetchall()
            for hit in fresh_hits:
                try:
                    run_job_agents(db, oid, hit["job_id"], notify=True, workflow_name="auto_radar")
                except Exception:
                    LOG.warning("Auto-radar dispatch skipped for owner %s job %s", oid, hit["job_id"])


def poll_gmail_alerts_if_configured():
    from .channels.gmail import sync_gmail_job_alerts, sync_recruiter_inbox
    from .vault import load_secret

    with connect() as db:
        owner_rows = db.execute("SELECT DISTINCT owner_id FROM owner_secrets WHERE provider = 'gmail' ORDER BY owner_id").fetchall()
        ingested_any = False
        for row in owner_rows:
            oid = row["owner_id"]
            secret, _ = load_secret(db, oid, "gmail")
            if not secret or not secret.get("enabled", True):
                continue
            try:
                res = sync_gmail_job_alerts(db, oid)
                if res.get("jobs_ingested", 0) > 0:
                    ingested_any = True
            except Exception:
                LOG.warning("Background Gmail alert sync failed for owner %s", oid)
            try:
                sync_recruiter_inbox(db, oid)
            except Exception:
                LOG.warning("Background recruiter inbox sync failed for owner %s", oid)
        if ingested_any:
            db.execute("SELECT pg_notify('jobmate_ingest', 'gmail_alert')")


async def watch_ingested_jobs():
    import time
    last_gmail_sync = 0.0
    while True:
        try:
            await run_in_threadpool(score_unscored_jobs)
            async with await AsyncConnection.connect(autocommit=True, connect_timeout=5) as listener:
                await listener.execute("LISTEN jobmate_ingest")
                while True:
                    async with aclosing(listener.notifies(timeout=30, stop_after=1)) as notifications:
                        notice = await anext(notifications, None)
                    if notice is not None:
                        await asyncio.sleep(2)
                        await run_in_threadpool(score_unscored_jobs)
                    now_mono = time.monotonic()
                    if now_mono - last_gmail_sync >= 600:
                        last_gmail_sync = now_mono
                        try:
                            await run_in_threadpool(poll_gmail_alerts_if_configured)
                        except Exception:
                            LOG.warning("Background Gmail alert sync failed")
        except asyncio.CancelledError:
            raise
        except Exception:
            LOG.warning("Ingest watcher interrupted; retrying in 5s")
            await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(_app):
    google_settings(public_origin())
    watcher = asyncio.create_task(watch_ingested_jobs())
    try:
        yield
    finally:
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher


local_docs = os.getenv("JOBMATE_ORIGIN", "").startswith("http:")
app = FastAPI(title="MOJOMO Jobmate API", version="0.1.0", lifespan=lifespan,
              openapi_url="/openapi.json" if local_docs else None)
app.include_router(agents_router)
app.include_router(auth_router)
app.include_router(boards_router)
app.include_router(channels_router)
app.include_router(discovery_router)
app.include_router(documents_router)
app.include_router(dry_run_router)
app.include_router(integrations_router)
app.include_router(interview_coach_router)
app.include_router(linkedin_router)
app.include_router(network_router)
app.include_router(outreach_router)
app.include_router(profile_router)
app.include_router(resume_router)
app.include_router(resume_studio_router)
app.include_router(routing_router)
app.include_router(security_router)
app.include_router(tracker_router)
app.include_router(summary_router)
app.include_router(review_router)
app.include_router(updates_router)
app.include_router(workspace_events_router)
app.include_router(workspace_ws_router)
mount_workspace(app, Path(__file__).resolve().parent.parent / "workspace")
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]


class RequestBudget:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}:
            await self.app(scope, receive, send)
            return

        limit = (
            MAX_UPLOAD + 64 * 1024
            if scope["path"] in {"/api/resumes", "/api/network/import-csv"}
            else 1024 * 1024
        )
        total = 0
        messages = []
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            total += len(message.get("body", b""))
            if total > limit:
                await JSONResponse({"detail": "Request exceeds the size limit"}, 413)(scope, receive, send)
                return
            messages.append(message.get("body", b""))
            if not message.get("more_body"):
                break

        remaining = len(messages)
        body = iter(messages)

        async def replay():
            nonlocal remaining
            if remaining:
                remaining -= 1
                return {"type": "http.request", "body": next(body), "more_body": remaining > 0}
            return await receive()
        await self.app(scope, replay, send)


app.add_middleware(RequestBudget)


@app.middleware("http")
async def prevent_api_caching(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    if public_origin().startswith("https:"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if path == "/" or path.startswith(("/api/", "/auth/")):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )
    return response


@app.exception_handler(RequestValidationError)
def invalid_request(_request, exc):
    errors = [{"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
              for item in exc.errors()]
    return JSONResponse({"detail": errors}, 422)


@app.exception_handler(OperationalError)
def database_unavailable(_request, _exc):
    return JSONResponse({"detail": "Database unavailable"}, 503)


@app.get("/healthz", include_in_schema=False)
def health():
    with connect() as db:
        db.execute("SELECT 1 FROM profile_revisions LIMIT 1")
    return {"status": "ready"}


@app.post("/api/session", dependencies=MUTATION, status_code=204)
def sign_in(credentials: Credentials, request: Request, response: Response):
    try:
        email = normalize_email(credentials.email)
    except ValueError:
        raise HTTPException(401, "Invalid credentials") from None

    error = None
    with connect() as db:
        row = db.execute(
            """SELECT id, email, password_hash, failed_attempts,
                      locked_until > now() AS locked,
                      last_failure_at > now() - interval '15 minutes' AS recent_failure
               FROM owner WHERE email = %s FOR UPDATE""",
            (email,),
        ).fetchone()
        if row is None or not row["password_hash"]:
            error = HTTPException(401, "Invalid credentials")
        elif row["locked"]:
            error = HTTPException(429, "Too many attempts. Try again in 15 minutes")
        elif not password_matches(credentials.password, row["password_hash"]):
            attempts = (row["failed_attempts"] if row["recent_failure"] else 0) + 1
            db.execute(
                """UPDATE owner SET failed_attempts = %s, last_failure_at = now(),
                   locked_until = CASE WHEN %s >= 8 THEN now() + interval '15 minutes' END
                   WHERE id = %s""",
                (attempts, attempts, row["id"]),
            )
            error = HTTPException(401, "Invalid credentials")
        else:
            if not row["password_hash"].startswith(PASSWORD_VERSION + ":"):
                db.execute("UPDATE owner SET password_hash = %s WHERE id = %s",
                           (password_hash(credentials.password), row["id"]))
            db.execute("UPDATE owner SET failed_attempts = 0, locked_until = NULL WHERE id = %s", (row["id"],))
            token = issue_session(db, request, row["id"], "password")
    if error is not None:
        raise error
    set_session_cookie(response, token)


@app.delete("/api/session", dependencies=MUTATION, status_code=204)
def sign_out(request: Request, response: Response):
    token = request.cookies.get(COOKIE, "")
    if len(token) == 43:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_digest = %s", (session_digest(token),))
    clear_session_cookie(response)


@app.delete("/api/session/others", dependencies=MUTATION)
def sign_out_other_sessions(owner: Owner, request: Request):
    digest = session_digest(request.cookies[COOKIE])
    with connect() as db:
        return {"revoked": db.execute(
            "DELETE FROM sessions WHERE owner_id = %s AND token_digest <> %s AND expires_at > now()",
            (owner, digest),
        ).rowcount}


def _resume_content_type(filename: str) -> str:
    low = filename.lower()
    if low.endswith(".pdf"):
        return "application/pdf"
    if low.endswith(".docx"):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if low.endswith(".txt"):
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


@app.post("/api/resumes", dependencies=MUTATION, status_code=201)
def upload_resume(owner: Owner, file: Annotated[UploadFile, File()]):
    filename = PurePosixPath((file.filename or "").replace(chr(92), "/")).name
    if not re.fullmatch(r"[^\x00-\x1f\x7f]{1,200}", filename):
        raise HTTPException(422, "Invalid résumé filename")
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Résumé file exceeds 5 MiB")
    try:
        text = extract_text(filename, data)
        candidates = extract_candidates(text)
    except ResumeError as exc:
        raise HTTPException(422, str(exc)) from exc
    ctype = _resume_content_type(filename)
    with connect() as db:
        row = db.execute(
            """INSERT INTO resume_uploads
                   (owner_id, filename, sha256, candidates, extracted_text, char_count, file_bytes, content_type)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (owner, filename, hashlib.sha256(data).hexdigest(), Jsonb(candidates), text, len(text), data, ctype),
        ).fetchone()
        # Keep any awaiting-review dry runs using uploaded mode in sync with the freshly stored PDF binary.
        active_runs = db.execute(
            """SELECT id, fields FROM application_dry_runs
               WHERE owner_id = %s AND state = 'needs_approval' AND COALESCE(resume_mode, 'uploaded') = 'uploaded'""",
            (owner,),
        ).fetchall()
        for dr in active_runs:
            fields = list(dr.get("fields") or [])
            changed = False
            for f in fields:
                if f.get("type") == "file" and any(w in (f.get("label") or "").casefold() for w in ("resume", "résumé", "cv")):
                    f["source"] = "uploaded_resume"
                    f["attachment_filename"] = filename
                    f["attachment_ready"] = True
                    changed = True
            if changed:
                db.execute(
                    """UPDATE application_dry_runs
                       SET fields = %s, updated_at = now(),
                           audit = audit || jsonb_build_array(jsonb_build_object(
                               'event', 'resume_attached', 'detail', %s::text, 'at', now()))
                       WHERE id = %s""",
                    (Jsonb(fields), f"Synced {filename}", dr["id"]),
                )
    return {
        "id": row["id"],
        "filename": filename,
        "content_type": ctype,
        "has_file": True,
        "char_count": len(text),
        "extracted_text": text,
        "candidates": candidates,
    }


@app.get("/api/resumes/current")
def get_current_resume(owner: Owner):
    with connect() as db:
        row = db.execute(
            """SELECT id, filename, content_type, char_count, uploaded_at,
                      (file_bytes IS NOT NULL) AS has_file,
                      octet_length(file_bytes) AS file_size
               FROM resume_uploads
               WHERE owner_id = %s
               ORDER BY uploaded_at DESC LIMIT 1""",
            (owner,),
        ).fetchone()
    return row or {"id": None, "filename": None, "has_file": False}


@app.get("/api/resumes/current/file")
def download_current_resume_file(owner: Owner):
    with connect() as db:
        row = db.execute(
            """SELECT filename, content_type, file_bytes FROM resume_uploads
               WHERE owner_id = %s AND file_bytes IS NOT NULL
               ORDER BY uploaded_at DESC LIMIT 1""",
            (owner,),
        ).fetchone()
    if not row or not row.get("file_bytes"):
        raise HTTPException(404, "No uploaded original résumé binary stored yet. Re-upload your résumé once.")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", row["filename"]).strip("_") or "Resume.pdf"
    return Response(
        content=bytes(row["file_bytes"]),
        media_type=row.get("content_type") or "application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.get("/api/resumes/{resume_id}/file")
def download_resume_file(resume_id: UUID, owner: Owner):
    with connect() as db:
        row = db.execute(
            """SELECT filename, content_type, file_bytes FROM resume_uploads
               WHERE id = %s AND owner_id = %s""",
            (resume_id, owner),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Résumé upload not found")
    if not row.get("file_bytes"):
        raise HTTPException(404, "Original file bytes were not stored for this older upload. Re-upload your résumé.")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", row["filename"]).strip("_") or "Resume.pdf"
    return Response(
        content=bytes(row["file_bytes"]),
        media_type=row.get("content_type") or "application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.get("/api/resumes/{resume_id}")
def get_resume(resume_id: UUID, owner: Owner):
    with connect() as db:
        row = db.execute(
            """SELECT id, filename, content_type, (file_bytes IS NOT NULL) AS has_file,
                      candidates, char_count, extracted_text, uploaded_at
               FROM resume_uploads
               WHERE id = %s AND owner_id = %s""",
            (resume_id, owner),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Résumé upload not found")
    return row


def latest_profile(db, owner):
    return db.execute(
        """SELECT id AS revision, resume_id, facts, created_at FROM profile_revisions
           WHERE owner_id = %s ORDER BY id DESC LIMIT 1""",
        (owner,),
    ).fetchone()


@app.get("/api/profile")
def get_profile(owner: Owner):
    with connect() as db:
        return latest_profile(db, owner) or {"revision": None, "resume_id": None, "facts": []}


@app.put("/api/profile", dependencies=MUTATION)
def approve_profile(owner: Owner, approval: ProfileApproval):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        current = latest_profile(db, owner)
        if (current["revision"] if current else None) != approval.expected_revision:
            raise HTTPException(409, "Profile was updated. Reload the current revision")
        candidates = []
        if approval.resume_id:
            row = db.execute(
                "SELECT candidates FROM resume_uploads WHERE owner_id = %s AND id = %s",
                (owner, approval.resume_id),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Résumé upload not found")
            candidates = row["candidates"]
        requested = set(approval.approved_candidate_ids)
        accepted = [candidate for candidate in candidates if candidate["id"] in requested]
        if len(accepted) != len(requested):
            raise HTTPException(422, "Candidate IDs must belong to the selected résumé")

        facts = [{**candidate, "source": "resume"} for candidate in accepted]
        facts.extend({**fact.model_dump(), "source": "manual"} for fact in approval.manual_facts)
        keys = [(fact["kind"], fact["value"].casefold()) for fact in facts]
        if len(keys) != len(set(keys)):
            raise HTTPException(422, "Remove duplicate profile facts")
        if sum(fact["kind"] == "experience_years" for fact in facts) > 1:
            raise HTTPException(422, "Enter at most one confirmed total experience value")
        created_rev = db.execute(
            """INSERT INTO profile_revisions (owner_id, resume_id, facts) VALUES (%s, %s, %s)
               RETURNING id AS revision, resume_id, facts, created_at""",
            (owner, approval.resume_id, Jsonb(facts)),
        ).fetchone()
    trigger_background_sync(owner, full_rebuild=True)
    return created_rev


@app.get("/api/preferences")
def get_preferences(owner: Owner) -> Preferences:
    with connect() as db:
        row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
    return Preferences.model_validate(row["settings"]) if row else Preferences()


@app.put("/api/preferences", dependencies=MUTATION)
def update_preferences(owner: Owner, settings: Preferences) -> Preferences:
    dumped = settings.model_dump(mode="json")
    expected = dumped.get("expected_salary")
    if expected and expected.get("confirmed") and expected.get("currency") in {"INR", "USD", "EUR", "GBP", "CAD", "AUD", "SGD"}:
        factor = 12 if expected["period"] == "month" else 2080 if expected["period"] == "hour" else 1
        dumped["minimum_salary"] = {
            "annual_amount": min(100_000_000, expected["amount"] * factor),
            "currency": expected["currency"],
        }
    auth_details = dumped.get("work_authorization_details") or []
    if auth_details:
        mapped = []
        for entry in auth_details:
            if entry["sponsorship_now"] == "yes" or entry["sponsorship_later"] == "yes":
                status = "requires_sponsorship"
            elif entry["authorized"] == "yes" and entry["sponsorship_now"] == "no":
                status = "authorized"
            else:
                status = "unknown"
            mapped.append({"country": entry["country"], "status": status})
        dumped["work_authorization"] = mapped
    validated = Preferences.model_validate(dumped)
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        db.execute(
            """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
               ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
            (owner, Jsonb(validated.model_dump(mode="json"))),
        )
    trigger_background_sync(owner, full_rebuild=True)
    return validated


class IntentUpdateIn(StrictModel):
    target_seniorities: list[Literal["entry", "mid", "senior", "staff", "management"]] = Field(default_factory=list, max_length=5)
    target_categories: list[Short] = Field(default_factory=list, max_length=8)
    must_have_skills: list[Short] = Field(default_factory=list, max_length=15)
    avoid_keywords: list[Short] = Field(default_factory=list, max_length=25)
    blocked_employers: list[Short] | None = Field(default=None, max_length=100)


class JobFeedbackIn(StrictModel):
    signal: Literal["interested", "dismissed", "not_relevant"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""


@app.post("/api/preferences/intent", dependencies=MUTATION)
def update_user_intent(owner: Owner, data: IntentUpdateIn) -> Preferences:
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
        current = Preferences.model_validate(row["settings"]) if row else Preferences()
        merged = current.model_dump(mode="json")
        merged["target_seniorities"] = data.target_seniorities
        merged["target_categories"] = data.target_categories
        merged["must_have_skills"] = data.must_have_skills
        merged["avoid_keywords"] = data.avoid_keywords
        if data.blocked_employers is not None:
            merged["blocked_employers"] = data.blocked_employers
        validated = Preferences.model_validate(merged)
        db.execute(
            """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
               ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
            (owner, Jsonb(validated.model_dump(mode="json"))),
        )
    trigger_background_sync(owner, full_rebuild=True)
    return validated


@app.post("/api/preferences/location-preview", dependencies=MUTATION)
def preview_location_priorities(owner: Owner, settings: Preferences):
    prefs = settings.model_dump(mode="json")
    groups = [{"priority": index, "count": 0, "examples": []}
              for index, _ in enumerate(settings.location_priorities, 1)]
    with connect() as db:
        for job in db.execute("SELECT title, company, locations, workplace FROM matchable_jobs ORDER BY id DESC"):
            if prefs["target_roles"] and not matching_targets(job["title"], prefs["target_roles"]):
                continue
            rank = location_component(job, prefs)["evidence"].get("priority")
            if rank:
                group = groups[rank - 1]
                group["count"] += 1
                if len(group["examples"]) < 3:
                    group["examples"].append(job["title"] + " · " + job["company"])
    return {"groups": groups}


@app.post("/api/matches/rebuild", dependencies=MUTATION)
def rebuild_matches(owner: Owner, after_id: int = Query(0, ge=0),
                    limit: int = Query(500, ge=1, le=500)):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        inputs = current_inputs(db, owner)
        if inputs is None:
            raise HTTPException(409, "Approve a profile before scoring jobs")
        matches = rebuild(db, inputs, after_id, limit)
        through_id = matches.pop("last_evaluated_id")
        routes = rebuild_routes(db, owner, inputs, after_id, matches["evaluated"], through_id) if through_id else None
        matches["routes_evaluated"] = routes["evaluated"] if routes else 0
        return matches


@app.post("/api/routes/rebuild", dependencies=MUTATION)
def refresh_routes(owner: Owner, after_id: int = Query(0, ge=0),
                   limit: int = Query(500, ge=1, le=500)):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        inputs = current_inputs(db, owner)
        if inputs is None:
            raise HTTPException(409, "Approve a profile before evaluating application routes")
        return rebuild_routes(db, owner, inputs, after_id, limit)


@app.get("/api/matches")
def list_matches(
    owner: Owner,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10000),
    preferred: bool = False,
    role: str | None = Query(None, min_length=1, max_length=160),
    skill: str | None = Query(None, min_length=1, max_length=160),
    category: str | None = Query(None, min_length=1, max_length=120),
    seniority: str | None = Query(None, pattern=r"^(all|entry|mid|senior|staff|management)$"),
    show_dismissed: bool = False,
    location_fit: str | None = Query(None, pattern=r"^(all|matched|no_blockers|resume_skills)$"),
    strategy: str | None = Query(None, pattern=r"^(all|actionable|DIRECT_ATS|REFERRAL_FIRST|EMAIL_RECRUITER|PORTAL_APPLY|SKIP)$"),
    min_score: int | None = Query(None, ge=0, le=100),
    sort: str = Query("fit", pattern=r"^(fit|skills|recent)$"),
    q: str = Query("", max_length=160),
):
    with connect() as db:
        inputs = current_inputs(db, owner)
        if not inputs:
            return {"matches": [], "target_roles": [], "has_more": False, "facets": None}
        roles = inputs[2]["target_roles"]
        rows = rankings(
            db,
            inputs,
            limit + 1,
            offset,
            preferred=preferred and bool(roles),
            role=role,
            skill=skill,
            category=category,
            seniority=seniority,
            show_dismissed=show_dismissed,
            location_fit=location_fit,
            strategy=strategy,
            min_score=min_score,
            sort=sort,
            query=q.strip(),
        )
        facets = profile_facets(db, inputs)
        return {
            "matches": rows[:limit],
            "target_roles": roles,
            "has_more": len(rows) > limit,
            "facets": facets,
        }


@app.post("/api/matches/{job_id}/feedback", dependencies=MUTATION)
def record_match_feedback(owner: Owner, job_id: int, data: JobFeedbackIn):
    learned_rule = None
    with connect() as db:
        job = db.execute("SELECT id, company, seniority FROM jobs WHERE id = %s", (job_id,)).fetchone()
        if not job:
            raise HTTPException(404, "Job not found")
        db.execute(
            """INSERT INTO job_feedback (owner_id, job_id, signal, reason, created_at)
               VALUES (%s, %s, %s, %s, now())
               ON CONFLICT (owner_id, job_id) DO UPDATE SET
                   signal = excluded.signal,
                   reason = excluded.reason,
                   created_at = now()""",
            (owner, job_id, data.signal, data.reason),
        )
        if data.signal in {"dismissed", "not_relevant"} and data.reason in {"avoid_company", "too_senior"}:
            row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
            prefs = Preferences.model_validate(row["settings"]) if row else Preferences()
            merged = prefs.model_dump(mode="json")
            changed = False
            if data.reason == "avoid_company" and job["company"]:
                blocked = list(merged.get("blocked_employers") or [])
                if job["company"] not in blocked and len(blocked) < 100:
                    blocked.append(job["company"])
                    merged["blocked_employers"] = blocked
                    changed = True
                    learned_rule = f"Added {job['company']} to excluded employers"
            elif data.reason == "too_senior" and (job.get("seniority") in {"staff", "management"} or not merged.get("target_seniorities")):
                cur_sen = list(merged.get("target_seniorities") or ["entry", "mid", "senior", "staff", "management"])
                narrowed = [s for s in cur_sen if s not in {"staff", "management"}]
                if not narrowed:
                    narrowed = ["mid", "senior"]
                if narrowed != merged.get("target_seniorities"):
                    merged["target_seniorities"] = narrowed
                    changed = True
                    learned_rule = "Narrowed seniority target to Entry / Mid / Senior"
            if changed:
                validated = Preferences.model_validate(merged)
                db.execute(
                    """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
                       ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
                    (owner, Jsonb(validated.model_dump(mode="json"))),
                )
    if learned_rule:
        trigger_background_sync(owner, full_rebuild=True)
    return {"ok": True, "job_id": job_id, "signal": data.signal, "reason": data.reason, "learned_rule": learned_rule}


@app.delete("/api/matches/{job_id}/feedback", dependencies=MUTATION, status_code=204)
def undo_match_feedback(owner: Owner, job_id: int):
    with connect() as db:
        db.execute("DELETE FROM job_feedback WHERE owner_id = %s AND job_id = %s", (owner, job_id))
