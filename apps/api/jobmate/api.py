import hashlib
import re
import os
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from psycopg.types.json import Jsonb

from .auth import (COOKIE, clear_session_cookie, issue_session, public_origin,
                   require_owner, require_same_origin, session_digest, set_session_cookie)
from .auth_routes import router as auth_router
from .dry_run_routes import router as dry_run_router
from .tracker_routes import router as tracker_router
from .summary_routes import router as summary_router
from .review_routes import router as review_router
from .google_oidc import google_settings
from .db import connect
from .matches import current_inputs, rankings, rebuild
from .roles import matching_targets
from .scoring import location_component
from .routes_store import rebuild_routes
from .identity import PASSWORD_VERSION, normalize_email, password_hash, password_matches
from .models import Credentials, Preferences, ProfileApproval
from .resume import MAX_UPLOAD, ResumeError, extract_candidates, extract_text
from .workspace import mount_workspace
from .workspace_events import router as workspace_events_router


@asynccontextmanager
async def lifespan(_app):
    google_settings(public_origin())
    yield


local_docs = os.getenv("JOBMATE_ORIGIN", "").startswith("http:")
app = FastAPI(title="MOJOMO Jobmate API", version="0.1.0", lifespan=lifespan,
              openapi_url="/openapi.json" if local_docs else None)
app.include_router(auth_router)
app.include_router(dry_run_router)
app.include_router(tracker_router)
app.include_router(summary_router)
app.include_router(review_router)
app.include_router(workspace_events_router)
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

        limit = (MAX_UPLOAD + 64 * 1024 if scope["path"] == "/api/resumes" else 1024 * 1024)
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
               FROM owner WHERE id = 1 FOR UPDATE"""
        ).fetchone()
        if row is None or row["email"] != email or not row["password_hash"]:
            error = HTTPException(401, "Invalid credentials")
        elif row["locked"]:
            error = HTTPException(429, "Too many attempts. Try again in 15 minutes")
        elif not password_matches(credentials.password, row["password_hash"]):
            attempts = (row["failed_attempts"] if row["recent_failure"] else 0) + 1
            db.execute(
                """UPDATE owner SET failed_attempts = %s, last_failure_at = now(),
                   locked_until = CASE WHEN %s >= 8 THEN now() + interval '15 minutes' END
                   WHERE id = 1""",
                (attempts, attempts),
            )
            error = HTTPException(401, "Invalid credentials")
        else:
            if not row["password_hash"].startswith(PASSWORD_VERSION + ":"):
                db.execute("UPDATE owner SET password_hash = %s WHERE id = 1",
                           (password_hash(credentials.password),))
            db.execute("UPDATE owner SET failed_attempts = 0, locked_until = NULL WHERE id = 1")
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


@app.post("/api/resumes", dependencies=MUTATION, status_code=201)
def upload_resume(owner: Owner, file: Annotated[UploadFile, File()]):
    filename = PurePosixPath((file.filename or "").replace(chr(92), "/")).name
    if not re.fullmatch(r"[^\x00-\x1f\x7f]{1,200}", filename):
        raise HTTPException(422, "Invalid résumé filename")
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Résumé file exceeds 5 MiB")
    try:
        candidates = extract_candidates(extract_text(filename, data))
    except ResumeError as exc:
        raise HTTPException(422, str(exc)) from exc
    with connect() as db:
        row = db.execute(
            """INSERT INTO resume_uploads (owner_id, filename, sha256, candidates)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            (owner, filename, hashlib.sha256(data).hexdigest(), Jsonb(candidates)),
        ).fetchone()
    return {"id": row["id"], "candidates": candidates}


@app.get("/api/resumes/{resume_id}")
def get_resume(resume_id: UUID, owner: Owner):
    with connect() as db:
        row = db.execute(
            """SELECT id, filename, candidates, uploaded_at FROM resume_uploads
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
        return db.execute(
            """INSERT INTO profile_revisions (owner_id, resume_id, facts) VALUES (%s, %s, %s)
               RETURNING id AS revision, resume_id, facts, created_at""",
            (owner, approval.resume_id, Jsonb(facts)),
        ).fetchone()


@app.get("/api/preferences")
def get_preferences(owner: Owner) -> Preferences:
    with connect() as db:
        row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
    return Preferences.model_validate(row["settings"]) if row else Preferences()


@app.put("/api/preferences", dependencies=MUTATION)
def update_preferences(owner: Owner, settings: Preferences) -> Preferences:
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        db.execute(
            """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
               ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
            (owner, Jsonb(settings.model_dump(mode="json"))),
        )
    return settings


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
def list_matches(owner: Owner, limit: int = Query(50, ge=1, le=100),
                 offset: int = Query(0, ge=0, le=10000), preferred: bool = False,
                 role: str | None = Query(None, min_length=1, max_length=160),
                 q: str = Query("", max_length=160)):
    with connect() as db:
        inputs = current_inputs(db, owner)
        if not inputs:
            return {"matches": [], "target_roles": [], "has_more": False}
        roles = inputs[2]["target_roles"]
        rows = rankings(db, inputs, limit + 1, offset, preferred=preferred and bool(roles), role=role, query=q.strip())
        return {"matches": rows[:limit], "target_roles": roles, "has_more": len(rows) > limit}
