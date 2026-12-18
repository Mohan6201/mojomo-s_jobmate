import time
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .dry_run_plan import (
    MAX_FIELDS,
    SENSITIVE_LABELS,
    compute_run_progress,
    find_missing_required_fields,
    inspection_target,
    is_autopilot_eligible,
    is_reusable_screening_question,
    normalize_question_key,
    propose,
    reviewed_answers,
    validate_run_preferences,
)
from .llm import complete_json, resolve_llm_config
from .matches import current_inputs
from .models import StrictModel
from .profile_routes import load_effective_details
from .resume_pdf import build_tailored_pdf
from .routing import REVISION
from .scoring import ALGORITHM
from .security_routes import record_audit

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


class ResumeChoiceIn(StrictModel):
    resume_mode: Literal["uploaded", "studio_pdf", "tailored_pdf"]
    resume_document_id: UUID | None = None


class SavedAnswerIn(StrictModel):
    question_label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=220)]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ExploreRunIn(StrictModel):
    job_id: int | None = Field(default=None, ge=1)


class WatchRunIn(StrictModel):
    job_id: int = Field(ge=1)
    force: bool = False


def _image_media_type(data: bytes) -> str:
    return "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png"


def _load_saved_answers(db, owner_id: int) -> dict[str, str]:
    rows = db.execute(
        "SELECT question_key, answer FROM owner_saved_answers WHERE owner_id = %s",
        (owner_id,),
    ).fetchall()
    return {r["question_key"]: r["answer"] for r in rows}


def _persist_reusable_answers(db, owner_id: int, fields: list[dict], answers: dict[str, str], source: str = "owner_saved") -> int:
    saved = 0
    for field in fields or []:
        fid = str(field.get("id") or "")
        ans = str((answers or {}).get(fid) or "").strip()
        if not ans or not is_reusable_screening_question(field):
            continue
        q_label = str(field.get("label") or "").strip().rstrip("*:").strip()
        q_key = normalize_question_key(q_label)
        if not q_key:
            continue
        db.execute(
            """INSERT INTO owner_saved_answers (owner_id, question_key, question_label, answer, source, updated_at)
               VALUES (%s, %s, %s, %s, %s, now())
               ON CONFLICT (owner_id, question_key) DO UPDATE SET
                   question_label = excluded.question_label,
                   answer = excluded.answer,
                   source = excluded.source,
                   updated_at = now()""",
            (owner_id, q_key, q_label[:220], ans[:2000], source[:40]),
        )
        saved += 1
    return saved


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


@router.get("/saved-answers")
def list_saved_answers(owner: Owner):
    with connect() as db:
        rows = db.execute(
            """SELECT question_key, question_label, answer, source, updated_at
               FROM owner_saved_answers
               WHERE owner_id = %s
               ORDER BY updated_at DESC""",
            (owner,),
        ).fetchall()
    return {"answers": rows}


@router.put("/saved-answers", dependencies=MUTATION)
def upsert_saved_answer(owner: Owner, data: SavedAnswerIn):
    q_key = normalize_question_key(data.question_label)
    if len(q_key) < 2:
        raise HTTPException(400, "Enter a valid screening question label")
    with connect() as db:
        row = db.execute(
            """INSERT INTO owner_saved_answers (owner_id, question_key, question_label, answer, source, updated_at)
               VALUES (%s, %s, %s, %s, 'owner_saved', now())
               ON CONFLICT (owner_id, question_key) DO UPDATE SET
                   question_label = excluded.question_label,
                   answer = excluded.answer,
                   source = 'owner_saved',
                   updated_at = now()
               RETURNING question_key, question_label, answer, source, updated_at""",
            (owner, q_key, data.question_label[:220], data.answer[:2000]),
        ).fetchone()
    return row


@router.delete("/saved-answers/{question_key}", dependencies=MUTATION, status_code=204)
def delete_saved_answer(owner: Owner, question_key: str):
    with connect() as db:
        row = db.execute(
            "DELETE FROM owner_saved_answers WHERE owner_id = %s AND question_key = %s RETURNING question_key",
            (owner, question_key),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Saved answer not found")


@router.post("/recheck-paused", dependencies=MUTATION)
def recheck_paused_runs(owner: Owner):
    """Re-evaluate all paused (needs_approval) dry runs with updated profile facts, sponsorship rules, prior-employer checks, and saved answers."""
    resolved_runs = 0
    promoted_runs = 0
    with connect() as db:
        inputs = current_inputs(db, owner)
        if not inputs:
            raise HTTPException(409, "Approve a profile first")
        revision, facts, prefs, digest = inputs
        details = load_effective_details(db, owner, facts)
        saved_map = _load_saved_answers(db, owner)
        uploaded = db.execute(
            """SELECT id, filename, content_type, (file_bytes IS NOT NULL) AS has_file
               FROM resume_uploads
               WHERE owner_id = %s
               ORDER BY uploaded_at DESC LIMIT 1""",
            (owner,),
        ).fetchone() or {}
        auto_mode = prefs.get("automation_mode", "review")
        paused_rows = db.execute(
            """SELECT r.id, r.fields, r.answers, r.state, r.reason, j.company, j.title, j.locations
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               WHERE r.owner_id = %s AND r.state = 'needs_approval'
               FOR UPDATE OF r""",
            (owner,),
        ).fetchall()
        for run in paused_rows:
            fields = list(run["fields"] or [])
            if not fields:
                continue
            answers = dict(run["answers"] or {})
            re_proposed = propose(
                fields,
                facts,
                prefs,
                details=details,
                uploaded_resume=dict(uploaded),
                job=dict(run),
                saved_answers=saved_map,
            )
            changed = False
            for idx, (orig, prop) in enumerate(zip(fields, re_proposed)):
                fid = str(orig.get("id") or idx + 1)
                if orig.get("type") == "file" and prop.get("attachment_ready") and not orig.get("attachment_ready"):
                    orig["attachment_ready"] = True
                    orig["attachment_filename"] = prop.get("attachment_filename")
                    orig["source"] = prop.get("source")
                    changed = True
                elif prop.get("proposal") and (
                    not (answers.get(fid) or "").strip()
                    or (orig.get("source") in {None, "ai_copilot", "handoff_required"} and prop.get("source") not in {None, "ai_copilot", "handoff_required"})
                ):
                    answers[fid] = prop["proposal"]
                    orig["proposal"] = prop["proposal"]
                    orig["source"] = prop.get("source")
                    changed = True
            ok, auto_reason = is_autopilot_eligible(fields, answers)
            next_state = "approved" if (ok and auto_mode == "autopilot") else "needs_approval"
            next_reason = auto_reason if next_state == "approved" else (run["reason"] if ok else f"Autopilot paused: {auto_reason}")
            if changed or next_state != run["state"] or next_reason != run["reason"]:
                db.execute(
                    """UPDATE application_dry_runs
                       SET state = %s, reason = %s, fields = %s, answers = %s,
                           review_version = review_version + 1, updated_at = now(),
                           audit = audit || jsonb_build_array(jsonb_build_object('event', %s::text, 'detail', %s::text, 'at', now()))
                       WHERE id = %s""",
                    (
                        next_state,
                        next_reason,
                        Jsonb(fields),
                        Jsonb(answers),
                        "autopilot_approved" if next_state == "approved" else "answers_rechecked",
                        next_reason[:180],
                        run["id"],
                    ),
                )
                resolved_runs += 1
                if next_state == "approved":
                    promoted_runs += 1
    return {"checked": len(paused_rows), "updated": resolved_runs, "approved": promoted_runs}


@router.get("/blockers")
def list_grouped_blockers(owner: Owner):
    """Aggregate repeated missing required fields across paused runs so one verified answer unblocks multiple apps."""
    with connect() as db:
        rows = db.execute(
            """SELECT r.id, r.fields, r.answers, j.company, j.title
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               WHERE r.owner_id = %s AND r.state = 'needs_approval'
               ORDER BY r.updated_at DESC""",
            (owner,),
        ).fetchall()
    groups: dict[str, dict] = {}
    for row in rows:
        missing = find_missing_required_fields(row.get("fields"), row.get("answers"))
        seen_in_run: set[str] = set()
        for f in missing:
            label = (f.get("label") or "").strip()
            qkey = normalize_question_key(label)
            if len(qkey) < 2 or qkey in seen_in_run:
                continue
            seen_in_run.add(qkey)
            entry = groups.setdefault(qkey, {
                "question_key": qkey,
                "question_label": label[:220],
                "type": f.get("type") or "text",
                "options": list(f.get("options") or [])[:25],
                "sensitive": f.get("source") == "handoff_required" or normalize_question_key(label) in SENSITIVE_LABELS or any(s in label.casefold() for s in SENSITIVE_LABELS),
                "affected_count": 0,
                "run_ids": [],
                "companies": [],
            })
            entry["affected_count"] += 1
            entry["run_ids"].append(str(row["id"]))
            if row["company"] not in entry["companies"]:
                entry["companies"].append(row["company"])
            if not entry["options"] and f.get("options"):
                entry["options"] = list(f["options"])[:25]
    ordered = sorted(groups.values(), key=lambda g: (-g["affected_count"], g["question_label"]))
    return {"blockers": ordered, "paused_runs": len(rows)}


@router.post("/blockers/resolve", dependencies=MUTATION)
def resolve_grouped_blocker(owner: Owner, data: SavedAnswerIn):
    """Save a reusable blocker answer and immediately re-evaluate all paused runs."""
    saved = upsert_saved_answer(owner, data)
    rechecked = recheck_paused_runs(owner)
    return {"saved": saved, **rechecked}


@router.post("/watch-run", dependencies=MUTATION)
def watch_or_queue_run(owner: Owner, data: WatchRunIn):
    """Open an existing dry run for live watching or enqueue one immediately for a matching job."""
    with connect() as db:
        existing = db.execute(
            """SELECT id, job_id, state
               FROM application_dry_runs
               WHERE owner_id = %s AND job_id = %s
               ORDER BY created_at DESC LIMIT 1""",
            (owner, data.job_id),
        ).fetchone()
    if existing:
        if existing["state"] in {"queued", "inspecting"} or not data.force:
            return existing
        if existing["state"] in {"needs_approval", "failed", "rejected"}:
            return retry_run(owner, existing["id"])
    return enqueue(owner, job_id=data.job_id)


@router.get("")
def list_runs(owner: Owner, limit: int = Query(50, ge=1, le=100)):
    with connect() as db:
        rows = db.execute(
            """SELECT run.id, run.job_id, job.title, job.company, run.ats_type, run.state, run.reason,
                      run.resume_mode, run.fields, run.answers, run.audit, run.preflight, run.diagnostics, run.updated_at,
                      tracked.state AS tracked_state, tracked.receipt_ref
               FROM application_dry_runs AS run
               JOIN jobs AS job ON run.job_id = job.id
               LEFT JOIN LATERAL (
                   SELECT t.state, t.receipt_ref
                   FROM tracked_applications t
                   WHERE t.owner_id = %s AND t.company_title_hash = job.company_title_hash
                   ORDER BY t.updated_at DESC LIMIT 1
               ) tracked ON true
               WHERE run.owner_id = %s ORDER BY run.created_at DESC LIMIT %s""",
            (owner, owner, limit),
        ).fetchall()
    for r in rows:
        prog = compute_run_progress(
            state=r["state"],
            audit=r.get("audit"),
            fields=r.get("fields"),
            answers=r.get("answers"),
            tracked_state=r.get("tracked_state"),
            receipt_ref=r.get("receipt_ref"),
        )
        r.update(prog)
        r.pop("fields", None)
        r.pop("answers", None)
    return {"runs": rows}


@router.get("/{run_id}")
def read_run(owner: Owner, run_id: UUID):
    with connect() as db:
        run = db.execute(
            """SELECT r.id, r.job_id, j.company, j.title, j.locations, j.workplace,
                      r.ats_type, r.destination, r.state,
                      r.draft, r.fields, r.answers, r.reason, r.review_version,
                      r.resume_mode, r.resume_document_id, r.audit, r.preflight, r.diagnostics,
                      r.created_at, r.updated_at,
                      tracked.state AS tracked_state, tracked.receipt_ref
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               LEFT JOIN LATERAL (
                   SELECT t.state, t.receipt_ref
                   FROM tracked_applications t
                   WHERE t.owner_id = %s AND t.company_title_hash = j.company_title_hash
                   ORDER BY t.updated_at DESC LIMIT 1
               ) tracked ON true
               WHERE r.id = %s AND r.owner_id = %s""",
            (owner, run_id, owner),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Dry run not found")
        run["artifacts"] = [row["kind"] for row in db.execute(
            "SELECT kind FROM dry_run_artifacts WHERE run_id = %s ORDER BY kind", (run_id,)
        ).fetchall()]
        run["uploaded_resume"] = db.execute(
            """SELECT id, filename, content_type, (file_bytes IS NOT NULL) AS has_file
               FROM resume_uploads WHERE owner_id = %s ORDER BY uploaded_at DESC LIMIT 1""",
            (owner,),
        ).fetchone()
        if (run.get("resume_mode") or "uploaded") == "uploaded" and (run["uploaded_resume"] or {}).get("has_file"):
            att_name = run["uploaded_resume"]["filename"]
            for field in (run.get("fields") or []):
                if (
                    field.get("type") == "file"
                    and any(w in (field.get("label") or "").casefold() for w in ("resume", "résumé", "cv"))
                    and not field.get("attachment_ready")
                ):
                    field["source"] = "uploaded_resume"
                    field["attachment_filename"] = att_name
                    field["attachment_ready"] = True
        run["saved_resumes"] = db.execute(
            """SELECT id, title, target_role FROM saved_documents
               WHERE owner_id = %s AND kind = 'resume' ORDER BY is_default DESC, updated_at DESC LIMIT 15""",
            (owner,),
        ).fetchall()
        run["progress"] = compute_run_progress(
            state=run["state"],
            audit=run.get("audit"),
            fields=run.get("fields"),
            answers=run.get("answers"),
            tracked_state=run.get("tracked_state"),
            receipt_ref=run.get("receipt_ref"),
        )
        if not run.get("preflight"):
            inputs = current_inputs(db, owner)
            if inputs is not None:
                m_row = db.execute(
                    """SELECT score, coverage, blockers, components
                       FROM job_matches
                       WHERE profile_revision_id = %s AND job_id = %s
                         AND preferences_hash = %s AND algorithm = %s""",
                    (inputs[0], run["job_id"], inputs[3], ALGORITHM),
                ).fetchone()
                if m_row:
                    run["preflight"] = validate_run_preferences(
                        job=dict(run),
                        scored=dict(m_row),
                        prefs=inputs[2],
                        enforce_cap=False,
                    )
        return run


@router.put("/{run_id}/resume-choice", dependencies=MUTATION)
def set_run_resume_choice(owner: Owner, run_id: UUID, choice: ResumeChoiceIn):
    with connect() as db:
        row = db.execute(
            """UPDATE application_dry_runs
               SET resume_mode = %s, resume_document_id = %s, updated_at = now()
               WHERE id = %s AND owner_id = %s
               RETURNING id, resume_mode, resume_document_id""",
            (choice.resume_mode, choice.resume_document_id, run_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Dry run not found")
        return row


@router.get("/{run_id}/resume")
def download_run_resume(owner: Owner, run_id: UUID):
    """Serve the exact résumé PDF (uploaded original or RenderCV tailored) to attach for this run."""
    with connect() as db:
        run = db.execute(
            """SELECT r.id, r.job_id, r.resume_mode, r.resume_document_id, j.company, j.title, j.locations, j.apply_url
               FROM application_dry_runs r JOIN jobs j ON j.id = r.job_id
               WHERE r.id = %s AND r.owner_id = %s""",
            (run_id, owner),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Dry run not found")

        mode = run.get("resume_mode") or "uploaded"
        if mode == "uploaded":
            uploaded = db.execute(
                """SELECT filename, content_type, file_bytes FROM resume_uploads
                   WHERE owner_id = %s AND file_bytes IS NOT NULL
                   ORDER BY uploaded_at DESC LIMIT 1""",
                (owner,),
            ).fetchone()
            if uploaded and uploaded.get("file_bytes"):
                safe_name = uploaded["filename"].replace('"', "")
                return Response(
                    content=bytes(uploaded["file_bytes"]),
                    media_type=uploaded.get("content_type") or "application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
                )

        owner_row = db.execute("SELECT email FROM owner WHERE id = %s", (owner,)).fetchone()
        inputs = current_inputs(db, owner)
        facts = inputs[1] if inputs else []
        details = load_effective_details(db, owner, facts)
        draft_override = None
        template_id = "classic_jake"
        if mode == "studio_pdf" and run.get("resume_document_id"):
            doc = db.execute(
                "SELECT content FROM saved_documents WHERE id = %s AND owner_id = %s",
                (run["resume_document_id"], owner),
            ).fetchone()
            if doc:
                import json
                try:
                    parsed = json.loads(doc["content"])
                    draft_override = parsed.get("draft")
                    template_id = parsed.get("template_id") or template_id
                except Exception:
                    pass
    filename, pdf_bytes = build_tailored_pdf(
        owner_email=(owner_row or {}).get("email", ""),
        profile_details=dict(details),
        facts=facts,
        job=dict(run),
        template_id=template_id,
        draft_override=draft_override,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{run_id}/artifacts/{kind}")
def read_artifact(owner: Owner, run_id: UUID, kind: Literal["fields", "preview", "live_page", "filled_live_page"]):
    with connect() as db:
        artifact = db.execute(
            """SELECT artifact.image FROM dry_run_artifacts AS artifact
               JOIN application_dry_runs AS run ON run.id = artifact.run_id
               WHERE run.owner_id = %s AND run.id = %s AND artifact.kind = %s""",
            (owner, run_id, kind),
        ).fetchone()
        if not artifact:
            raise HTTPException(404, "Artifact not found")
        raw = bytes(artifact["image"])
        return Response(raw, media_type=_image_media_type(raw), headers={"Cache-Control": "no-store"})


@router.get("/{run_id}/live-frame")
def read_live_frame(owner: Owner, run_id: UUID):
    """Serve the newest live headless browser frame (auto-filled live page first, then scanning page, then rendered preview)."""
    with connect() as db:
        rows = db.execute(
            """SELECT artifact.kind, artifact.image
               FROM dry_run_artifacts AS artifact
               JOIN application_dry_runs AS run ON run.id = artifact.run_id
               WHERE run.owner_id = %s AND run.id = %s
                 AND artifact.kind IN ('filled_live_page', 'live_page', 'preview', 'fields')""",
            (owner, run_id),
        ).fetchall()
    by_kind = {r["kind"]: bytes(r["image"]) for r in rows}
    for kind in ("filled_live_page", "live_page", "preview", "fields"):
        if kind in by_kind:
            raw = by_kind[kind]
            return Response(raw, media_type=_image_media_type(raw), headers={"Cache-Control": "no-store"})
    raise HTTPException(404, "No browser preview frames captured yet")


@router.get("/{run_id}/live-trace")
def read_live_trace(owner: Owner, run_id: UUID):
    """Return live headless action trace, artifacts available, and form-filling progress for real-time theater view."""
    with connect() as db:
        run = db.execute(
            """SELECT r.id, r.state, r.reason, r.destination, r.ats_type, r.fields, r.answers,
                      r.audit, r.diagnostics, r.preflight, r.updated_at,
                      j.company, j.title,
                      tracked.state AS tracked_state, tracked.receipt_ref
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               LEFT JOIN LATERAL (
                   SELECT t.state, t.receipt_ref FROM tracked_applications t
                   WHERE t.owner_id = %s AND t.company_title_hash = j.company_title_hash
                   ORDER BY t.updated_at DESC LIMIT 1
               ) tracked ON true
               WHERE r.id = %s AND r.owner_id = %s""",
            (owner, run_id, owner),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Dry run not found")
        kinds = [
            r["kind"]
            for r in db.execute("SELECT kind FROM dry_run_artifacts WHERE run_id = %s", (run_id,)).fetchall()
        ]
    prog = compute_run_progress(
        state=run["state"],
        audit=run.get("audit"),
        fields=run.get("fields"),
        answers=run.get("answers"),
        tracked_state=run.get("tracked_state"),
        receipt_ref=run.get("receipt_ref"),
    )
    return {
        "id": run["id"],
        "company": run["company"],
        "title": run["title"],
        "ats_type": run["ats_type"],
        "destination": run["destination"],
        "state": run["state"],
        "reason": run["reason"],
        "audit": run.get("audit") or [],
        "diagnostics": run.get("diagnostics") or {},
        "preflight": run.get("preflight") or {},
        "artifacts": kinds,
        "updated_at": run["updated_at"],
        **prog,
    }


@router.get("/{run_id}/frames")
def list_run_frames(owner: Owner, run_id: UUID):
    """Return ordered sequence of Playwright action frames captured during scan & fill."""
    with connect() as db:
        run = db.execute(
            "SELECT id, state FROM application_dry_runs WHERE id = %s AND owner_id = %s",
            (run_id, owner),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Dry run not found")
        rows = db.execute(
            """SELECT seq, stage, headline, field_label, typed_value, created_at
               FROM dry_run_frames
               WHERE run_id = %s
               ORDER BY seq ASC""",
            (run_id,),
        ).fetchall()
        if not rows:
            artifacts = db.execute(
                """SELECT kind FROM dry_run_artifacts
                   WHERE run_id = %s AND kind IN ('live_page', 'filled_live_page', 'preview', 'fields')
                   ORDER BY CASE kind
                       WHEN 'live_page' THEN 1
                       WHEN 'filled_live_page' THEN 2
                       WHEN 'preview' THEN 3
                       ELSE 4
                   END""",
                (run_id,),
            ).fetchall()
            rows = [
                {
                    "seq": idx + 1,
                    "stage": a["kind"],
                    "headline": {
                        "live_page": "ATS page opened in Chromium",
                        "filled_live_page": "Auto-filled form fields preview",
                        "preview": "Rendered dry-run form packet",
                        "fields": "Form structure scan",
                    }.get(a["kind"], a["kind"]),
                    "field_label": "",
                    "typed_value": "",
                    "artifact_kind": a["kind"],
                }
                for idx, a in enumerate(artifacts)
            ]
    return {"run_id": run_id, "state": run["state"], "frames": rows}


@router.get("/{run_id}/frames/{seq}")
def read_run_frame_image(owner: Owner, run_id: UUID, seq: int):
    """Serve an individual captured Playwright action frame JPEG/PNG."""
    with connect() as db:
        row = db.execute(
            """SELECT f.image
               FROM dry_run_frames f
               JOIN application_dry_runs r ON r.id = f.run_id
               WHERE r.owner_id = %s AND r.id = %s AND f.seq = %s""",
            (owner, run_id, seq),
        ).fetchone()
        if row:
            raw = bytes(row["image"])
            return Response(raw, media_type=_image_media_type(raw), headers={"Cache-Control": "no-store"})
        artifacts = db.execute(
            """SELECT a.image
               FROM dry_run_artifacts a
               JOIN application_dry_runs r ON r.id = a.run_id
               WHERE r.owner_id = %s AND r.id = %s
                 AND a.kind IN ('live_page', 'filled_live_page', 'preview', 'fields')
               ORDER BY CASE a.kind
                   WHEN 'live_page' THEN 1
                   WHEN 'filled_live_page' THEN 2
                   WHEN 'preview' THEN 3
                   ELSE 4
               END""",
            (owner, run_id),
        ).fetchall()
        if 1 <= seq <= len(artifacts):
            raw = bytes(artifacts[seq - 1]["image"])
            return Response(raw, media_type=_image_media_type(raw), headers={"Cache-Control": "no-store"})
    raise HTTPException(404, "Frame not found")


@router.post("/{run_id}/fill", dependencies=MUTATION)
def prepare_fill(owner: Owner, run_id: UUID):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR SHARE", (owner,))
        inputs = current_inputs(db, owner)
        run = db.execute(
            """SELECT run.destination, run.state, run.profile_revision_id, run.preferences_hash,
                      run.job_signature, run.fields, run.answers, run.resume_mode,
                      job.signature AS live_signature, job.company, job.title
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
        uploaded = db.execute(
            """SELECT filename, content_type, (file_bytes IS NOT NULL) AS has_file
               FROM resume_uploads WHERE owner_id = %s ORDER BY uploaded_at DESC LIMIT 1""",
            (owner,),
        ).fetchone()
        answers = [
            {"label": field["label"], "type": field["type"], "value": run["answers"][field["id"]]}
            for field in run["fields"]
            if (field["type"] in {"text", "email", "tel", "url", "number", "textarea", "select", "radio", "checkbox"}
                and field["label"] != "Unlabeled field" and run["answers"].get(field["id"]))
        ]
        if not answers:
            raise HTTPException(409, "There are no approved answers that can be filled.")
        mode = run.get("resume_mode") or "uploaded"
        use_uploaded = mode == "uploaded" and uploaded and uploaded.get("has_file")
        att_filename = uploaded["filename"] if use_uploaded else f"{(run.get('company') or 'Resume').replace(' ', '_')}_Resume.pdf"
        att_ctype = (uploaded.get("content_type") if use_uploaded else "application/pdf") or "application/pdf"
        return {
            "kind": "jobmate-reviews-v1",
            "run_id": str(run_id),
            "destination": run["destination"],
            "answers": answers,
            "resume_attachment": {
                "filename": att_filename,
                "content_type": att_ctype,
                "mode": mode if use_uploaded else "tailored_pdf",
                "resume_url": f"/api/dry-runs/{run_id}/resume",
            },
            "created_at": time.time_ns() // 1_000_000,
        }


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
        if review.approved:
            _persist_reusable_answers(db, owner, list(run["fields"] or []), answers, source="owner_reviewed")
        state = "approved" if review.approved else "rejected"
        return db.execute(
            """UPDATE application_dry_runs SET state = %s, answers = %s, review_version = review_version + 1,
                   updated_at = now(), audit = audit || jsonb_build_array(jsonb_build_object('event', %s::text, 'at', now()))
               WHERE id = %s RETURNING id, state, review_version""",
            (state, Jsonb(answers), state, run_id),
        ).fetchone()


@router.post("/{run_id}/retry", dependencies=MUTATION)
def retry_run(owner: Owner, run_id: UUID):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        control = db.execute("SELECT previews_paused FROM owner WHERE id = %s", (owner,)).fetchone()
        if control and control["previews_paused"]:
            raise HTTPException(409, "Application previews are paused. Resume them from the workspace.")
        run = db.execute(
            "SELECT id, job_id, state FROM application_dry_runs WHERE id = %s AND owner_id = %s FOR UPDATE",
            (run_id, owner),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Dry run not found")
        if run["state"] not in {"needs_approval", "failed", "rejected"}:
            raise HTTPException(409, "Only completed or awaiting-review dry runs can be re-inspected")
        inputs = current_inputs(db, owner)
        if inputs is None:
            raise HTTPException(409, "Approve a profile before re-inspecting a dry run")
        if run["state"] in {"failed", "rejected"} and db.execute(
            """SELECT 1 FROM application_dry_runs
               WHERE owner_id = %s AND job_id = %s AND id <> %s
                 AND state IN ('queued', 'inspecting', 'needs_approval')""",
            (owner, run["job_id"], run_id),
        ).fetchone():
            raise HTTPException(409, "Another dry run is already active for this job")
        db.execute("DELETE FROM dry_run_artifacts WHERE run_id = %s", (run_id,))
        db.execute("DELETE FROM dry_run_frames WHERE run_id = %s", (run_id,))
        return db.execute(
            """UPDATE application_dry_runs
               SET state = 'queued', profile_revision_id = %s, preferences_hash = %s,
                   draft = NULL, fields = NULL, answers = NULL, reason = NULL,
                   preflight = '{}'::jsonb, diagnostics = '{}'::jsonb,
                   lease_token = NULL, lease_expires_at = NULL, updated_at = now(),
                   audit = audit || jsonb_build_array(jsonb_build_object('event', 'requeued', 'at', now()))
               WHERE id = %s
               RETURNING id, job_id, state""",
            (inputs[0], inputs[3], run_id),
        ).fetchone()


@router.post("/autopilot-sweep", dependencies=MUTATION)
def autopilot_sweep(owner: Owner, limit: int = Query(3, ge=1, le=5)):
    """Queue up to `limit` top unapplied DIRECT_ATS matches respecting caps and mode."""
    with connect() as db:
        control = db.execute("SELECT previews_paused FROM owner WHERE id = %s FOR UPDATE", (owner,)).fetchone()
        if control and control["previews_paused"]:
            raise HTTPException(409, "Application previews are paused. Resume them before running autopilot.")
        inputs = current_inputs(db, owner)
        if inputs is None:
            raise HTTPException(409, "Approve a profile before running autopilot")
        revision, _, prefs, digest = inputs
        ats_channel = (prefs.get("channels") or {}).get("employer_ats") or {}
        if not ats_channel.get("enabled"):
            raise HTTPException(409, "Enable Employer ATS channel in Profile/Settings first")
        daily_cap = int(ats_channel.get("daily_limit") or 5)
        today_used = db.execute(
            """SELECT count(*) AS c FROM application_dry_runs
               WHERE owner_id = %s
                 AND state NOT IN ('failed', 'rejected')
                 AND (created_at AT TIME ZONE 'Asia/Kolkata')::date = (now() AT TIME ZONE 'Asia/Kolkata')::date""",
            (owner,),
        ).fetchone()["c"]
        remaining = max(0, min(limit, daily_cap - today_used))
        if remaining == 0:
            return {"queued": 0, "runs": [], "reason": f"Daily ATS limit ({daily_cap}) reached for today"}
        floor = int(prefs.get("min_match_score") or 70)
        candidates = db.execute(
            """SELECT job.id AS job_id, job.signature, job.ats_type, job.company, job.title,
                      job.locations, job.workplace, route.destination,
                      m.score, m.coverage, m.blockers, m.components
               FROM job_matches m
               JOIN matchable_jobs job ON job.id = m.job_id AND job.signature = m.job_signature
               JOIN job_routes route
                 ON route.profile_revision_id = m.profile_revision_id
                AND route.job_id = m.job_id
                AND route.preferences_hash = m.preferences_hash
                AND route.algorithm = m.algorithm
                AND route.strategy_revision = %s
               WHERE m.profile_revision_id = %s
                 AND m.preferences_hash = %s
                 AND m.algorithm = %s
                 AND route.strategy = 'DIRECT_ATS'
                 AND COALESCE(m.score, 0) >= %s
                 AND COALESCE(m.components #> '{title,evidence,matched_roles}', '[]'::jsonb) <> '[]'::jsonb
                 AND NOT EXISTS (
                     SELECT 1 FROM application_dry_runs d
                     WHERE d.owner_id = %s AND d.job_id = job.id
                 )
                 AND NOT EXISTS (
                     SELECT 1 FROM tracked_applications t
                     WHERE t.owner_id = %s AND t.company_title_hash = job.company_title_hash AND t.receipt_ref IS NOT NULL
                 )
               ORDER BY (COALESCE((m.components #> '{location,evidence,geography_matched}')::text, '') = 'true') DESC,
                        (COALESCE((SELECT max(o.source_timestamp) FROM job_observations o WHERE o.job_id = job.id), job.first_seen_at) >= now() - interval '7 days') DESC,
                        (m.components #>> '{location,evidence,priority}')::int ASC NULLS LAST,
                        m.score DESC NULLS LAST,
                        COALESCE((SELECT max(o.source_timestamp) FROM job_observations o WHERE o.job_id = job.id), job.first_seen_at) DESC
               LIMIT %s""",
            (REVISION, revision, digest, ALGORITHM, floor, owner, owner, max(remaining * 4, 12)),
        ).fetchall()

        queued_runs = []
        for item in candidates:
            if len(queued_runs) >= remaining:
                break
            preflight = validate_run_preferences(
                job=dict(item),
                scored=dict(item),
                prefs=prefs,
                usage_today=today_used + len(queued_runs),
                daily_cap=daily_cap,
            )
            if not preflight["passed"]:
                continue
            try:
                destination = inspection_target(item["ats_type"], item["destination"])
            except ValueError:
                continue
            row = db.execute(
                """INSERT INTO application_dry_runs
                       (owner_id, profile_revision_id, job_id, preferences_hash, job_signature, ats_type,
                        destination, preflight, audit)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s,
                           jsonb_build_array(jsonb_build_object('event', 'autopilot_queued', 'detail', %s::text, 'at', now())))
                   ON CONFLICT (owner_id, job_id) WHERE state IN ('queued', 'inspecting', 'needs_approval')
                   DO NOTHING
                   RETURNING id, job_id, state""",
                (owner, revision, item["job_id"], digest, item["signature"], item["ats_type"], destination, Jsonb(preflight), preflight["summary"][:180]),
            ).fetchone()
            if row:
                queued_runs.append({**row, "company": item["company"], "title": item["title"]})
        record_audit(db, owner, "dry_run.autopilot_sweep", details={"queued": len(queued_runs)})
    return {"queued": len(queued_runs), "runs": queued_runs}


@router.post("/{run_id}/ai-suggest", dependencies=MUTATION)
def ai_suggest_answers(owner: Owner, run_id: UUID):
    """Use the user's configured LLM model (with factual fallback) to draft unmatched text screening answers."""
    with connect() as db:
        run = db.execute(
            """SELECT r.id, r.state, r.fields, r.answers, r.review_version, j.company, j.title, j.description, j.locations
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               WHERE r.id = %s AND r.owner_id = %s FOR UPDATE OF r""",
            (run_id, owner),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Dry run not found")
        if run["state"] != "needs_approval":
            raise HTTPException(409, "Open an awaiting-approval preview to draft answers")
        rev = db.execute(
            "SELECT facts FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
            (owner,),
        ).fetchone()
        facts = (rev or {}).get("facts") or []
        details = load_effective_details(db, owner, facts)
        saved_map = _load_saved_answers(db, owner)
        inputs = current_inputs(db, owner)
        prefs = inputs[2] if inputs else {}
        llm_cfg = resolve_llm_config(db, owner)

        fields = list(run["fields"] or [])
        answers = dict(run["answers"] or {})
        # Mark sensitive/accommodation fields cleanly first so we never suggest answers for them
        sanitized = False
        for field in fields:
            label_low = (field.get("label") or "").casefold()
            if any(term in label_low for term in SENSITIVE_LABELS):
                if field.get("source") != "handoff_required" or field.get("proposal") is not None or field["id"] in answers:
                    field["source"] = "handoff_required"
                    field["proposal"] = None
                    answers.pop(field["id"], None)
                    sanitized = True

        # 1. Re-run grounded factual proposal on empty text/number/url/tel AND select/radio screening fields
        grounded_updated = 0
        empty_fact_targets = [
            f for f in fields
            if f.get("type") in {"text", "number", "email", "tel", "url", "textarea", "select", "radio", "checkbox"}
            and f.get("source") != "handoff_required"
            and not (answers.get(f["id"]) or "").strip()
        ]
        if empty_fact_targets:
            grounded_proposals = propose(empty_fact_targets, facts, prefs, details=details, job=dict(run), saved_answers=saved_map)
            for orig, prop in zip(empty_fact_targets, grounded_proposals):
                if prop.get("proposal"):
                    answers[orig["id"]] = prop["proposal"]
                    orig["proposal"] = prop["proposal"]
                    orig["source"] = prop.get("source") or "profile_details"
                    grounded_updated += 1

        # 2. Only run AI drafting on genuinely open-ended screening questions still empty
        targets = [
            f for f in fields
            if f.get("type") in {"text", "textarea"}
            and f.get("source") != "handoff_required"
            and not (answers.get(f["id"]) or "").strip()
            and not any(kw in (f.get("label") or "").casefold() for kw in ("country", "city", "location", "sponsorship", "authorized", "accommodat", "accessible", "inclusive"))
        ][:8]
        if not targets:
            if grounded_updated or sanitized:
                db.execute(
                    """UPDATE application_dry_runs
                       SET fields = %s, answers = %s, updated_at = now()
                       WHERE id = %s""",
                    (Jsonb(fields), Jsonb(answers), run_id),
                )
            return {"updated": grounded_updated, "model": "verified_facts" if grounded_updated else "none", "answers": answers, "fields": fields}

        skill_items = [f["value"] for f in facts if f.get("kind") == "skill" and f.get("value")]
        skills = ", ".join(skill_items[:12])
        exp_years = next((f["value"] for f in facts if f.get("kind") == "experience_years"), "") or (str(details.get("experience_years")) if details.get("experience_years") is not None else "")
        name = details.get("full_name") or next((f["value"] for f in facts if f.get("kind") == "name"), "Candidate")
        headline = details.get("headline") or details.get("current_role_title") or ""
        model_used = "verified_facts" if grounded_updated else "deterministic"

        if llm_cfg:
            q_list = [{"id": t["id"], "label": t["label"], "required": bool(t.get("required"))} for t in targets]
            prompt = (
                f"Candidate: {name} ({headline}, {exp_years} yrs exp). Verified skills: {skills}.\n"
                f"Job: {run['title']} at {run['company']}.\n"
                f"Questions JSON: {q_list}\n"
                "Return valid JSON object mapping each string question 'id' to a concise, truthful 1-3 sentence applicant answer "
                "(or short factual value). NEVER fabricate employers, degrees, visa statuses, or demographics."
            )
            try:
                ai_map, model_used = complete_json(
                    prompt,
                    system="You draft truthful ATS screening form answers strictly grounded in verified candidate facts.",
                    config=llm_cfg,
                )
            except Exception:
                ai_map = {}
        else:
            ai_map = {}

        updated_count = grounded_updated
        for field in fields:
            fid = field["id"]
            if not any(t["id"] == fid for t in targets):
                continue
            val = ai_map.get(fid)
            if not isinstance(val, str) or not val.strip():
                label_low = (field.get("label") or "").casefold()
                if "why" in label_low or "interest" in label_low:
                    val = (
                        f"I bring {exp_years or 'hands-on'} years of experience in {skills or headline} "
                        f"and am excited to contribute to {run['company']}'s {run['title']} initiatives."
                    )
                elif "summary" in label_low or "about you" in label_low or "cover letter" in label_low:
                    val = f"{headline or name}: verified experience across {skills}."
            if isinstance(val, str) and val.strip():
                clean_val = val.strip()[:1200]
                answers[fid] = clean_val
                field["proposal"] = clean_val
                field["source"] = f"ai_copilot ({model_used})"
                updated_count += 1

        db.execute(
            """UPDATE application_dry_runs
               SET fields = %s, answers = %s, updated_at = now()
               WHERE id = %s""",
            (Jsonb(fields), Jsonb(answers), run_id),
        )
    return {"updated": updated_count, "model": model_used, "answers": answers, "fields": fields}
