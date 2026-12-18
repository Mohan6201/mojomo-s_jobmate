from __future__ import annotations

import logging
import time
from typing import TypedDict
from urllib.error import URLError
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
import psycopg
from psycopg.types.json import Jsonb

from jobmate.db import connect
from jobmate.dry_run_plan import (
    inspection_target,
    is_autopilot_eligible,
    propose,
    resume_draft,
    validate_run_preferences,
)
from jobmate.llm import complete_json, resolve_llm_config
from jobmate.matches import current_inputs
from jobmate.profile_hydration import load_effective_details
from jobmate.routing import REVISION
from jobmate.scoring import ALGORITHM
from .dry_run_forms import FormInspectionError, capture_live_fill_preview, fetch_fields_with_trace, render_review

LOG = logging.getLogger("jobmate.dry-run")


def _report_worker_state(phase: str, headline: str, detail: dict | None = None):
    """Best-effort live telemetry upsert so Summary reflects background worker progress."""
    try:
        with connect() as db:
            db.execute(
                """INSERT INTO worker_telemetry (worker_name, phase, headline, detail, updated_at)
                   VALUES ('dry-run-autopilot', %s, %s, %s, now())
                   ON CONFLICT (worker_name) DO UPDATE
                     SET phase = excluded.phase,
                         headline = excluded.headline,
                         detail = excluded.detail,
                         updated_at = now()""",
                (phase, headline[:240], Jsonb(detail or {})),
            )
    except psycopg.Error:
        pass


def _append_run_audit(run_id, lease_token, event: str, detail: str = ""):
    if not run_id or not lease_token:
        return
    try:
        with connect() as db:
            db.execute(
                """UPDATE application_dry_runs
                   SET updated_at = now(),
                       audit = audit || jsonb_build_array(
                           jsonb_strip_nulls(jsonb_build_object(
                               'event', %s::text,
                               'detail', NULLIF(%s::text, ''),
                               'at', now()
                           ))
                       )
                   WHERE id = %s AND state = 'inspecting' AND lease_token = %s""",
                (event, detail[:200], run_id, lease_token),
            )
    except psycopg.Error:
        pass


def _push_live_frame(
    run_id,
    lease_token,
    stage: str,
    message: str,
    frame_bytes: bytes | None,
    *,
    kind: str = "live_page",
    seq: int | None = None,
    field_label: str = "",
    typed_value: str = "",
):
    """Stream intermediate headless Chromium screenshots + action events into Postgres so the Live Theater updates in real time."""
    if not run_id:
        return
    try:
        with connect() as db:
            if frame_bytes:
                db.execute(
                    """INSERT INTO dry_run_artifacts (run_id, kind, image) VALUES (%s, %s, %s)
                       ON CONFLICT (run_id, kind) DO UPDATE SET image = excluded.image""",
                    (run_id, kind, frame_bytes),
                )
                if seq is not None and seq <= 20:
                    db.execute(
                        """INSERT INTO dry_run_frames (run_id, seq, stage, headline, field_label, typed_value, image)
                           VALUES (%s, %s, %s, %s, %s, %s, %s)
                           ON CONFLICT (run_id, seq) DO UPDATE
                           SET stage = excluded.stage,
                               headline = excluded.headline,
                               field_label = excluded.field_label,
                               typed_value = excluded.typed_value,
                               image = excluded.image,
                               created_at = now()""",
                        (run_id, seq, stage[:60], message[:200], field_label[:160], typed_value[:240], frame_bytes),
                    )
            if lease_token:
                db.execute(
                    """UPDATE application_dry_runs
                       SET updated_at = now(),
                           audit = audit || jsonb_build_array(
                               jsonb_strip_nulls(jsonb_build_object(
                                   'event', %s::text,
                                   'detail', NULLIF(%s::text, ''),
                                   'at', now()
                               ))
                           )
                       WHERE id = %s AND state = 'inspecting' AND lease_token = %s""",
                    (stage[:60], message[:200], run_id, lease_token),
                )
    except psycopg.Error:
        pass


class State(TypedDict, total=False):
    run_id: object
    lease_token: object
    company: str
    title: str
    locations: list[str]
    ats_type: str
    destination: str
    facts: list
    details: dict
    saved_answers: dict
    matched_skills: list
    preferences: dict
    uploaded_resume: dict
    llm_config: dict | None
    draft: dict
    fields: list
    images: dict
    preflight: dict
    diagnostics: dict
    live_page: bytes | None
    filled_live_page: bytes | None


def tailor(state):
    company = state.get("company") or state.get("ats_type") or "employer"
    title = state.get("title") or "role"
    _report_worker_state(
        "tailoring",
        f"Tailoring résumé bullets for {company} — {title}",
        {"run_id": str(state.get("run_id") or ""), "company": company, "title": title, "ats_type": state.get("ats_type")},
    )
    _append_run_audit(state.get("run_id"), state.get("lease_token"), "tailoring", f"Matching verified skills for {company}")
    skills = state["matched_skills"] if state["preferences"].get("tailor_resume", True) else []
    return {"draft": resume_draft(state["facts"], skills)}


def inspect(state):
    company = state.get("company") or state.get("ats_type") or "employer"
    title = state.get("title") or "role"
    preflight = state.get("preflight") or {}
    if preflight:
        _append_run_audit(
            state.get("run_id"),
            state.get("lease_token"),
            "preference_check",
            ("Verified: " if preflight.get("passed") else "Hold: ") + str(preflight.get("summary") or "")[:160],
        )
    _report_worker_state(
        "inspecting",
        f"Inspecting {state.get('ats_type', 'ATS')} form for {company} — {title}",
        {"run_id": str(state.get("run_id") or ""), "company": company, "title": title, "ats_type": state.get("ats_type")},
    )
    _append_run_audit(state.get("run_id"), state.get("lease_token"), "inspecting_form", f"Scanning {state.get('ats_type')} live page & fields")

    if state.get("run_id"):
        try:
            with connect() as db:
                db.execute("DELETE FROM dry_run_frames WHERE run_id = %s", (state["run_id"],))
        except psycopg.Error:
            pass

    frame_seq = 0

    def _next_seq() -> int:
        nonlocal frame_seq
        frame_seq += 1
        return frame_seq

    def _on_scan_frame(stage: str, msg: str, frame: bytes, field_label: str = "", typed_value: str = ""):
        _push_live_frame(
            state.get("run_id"),
            state.get("lease_token"),
            stage,
            msg,
            frame,
            kind="live_page",
            seq=_next_seq(),
            field_label=field_label,
            typed_value=typed_value,
        )

    fields, live_page, diag = fetch_fields_with_trace(state["ats_type"], state["destination"], on_frame=_on_scan_frame)
    _append_run_audit(
        state.get("run_id"),
        state.get("lease_token"),
        "form_scanned",
        f"{diag.get('extractor', 'ats')} · HTTP {diag.get('http_status', '?')} · {len(fields)} fields · {diag.get('duration_ms', 0)}ms",
    )

    def _ai_helper(questions):
        cfg = state.get("llm_config")
        facts = state.get("facts") or []
        details = state.get("details") or {}
        skills = ", ".join(f["value"] for f in facts if f.get("kind") == "skill" and f.get("value"))[:600]
        exp_years = next((f["value"] for f in facts if f.get("kind") == "experience_years"), "") or str(details.get("experience_years") or "")
        name = details.get("full_name") or next((f["value"] for f in facts if f.get("kind") == "name"), "Candidate")
        headline = details.get("headline") or details.get("current_role_title") or ""
        ai_map = {}
        if cfg:
            q_list = [{"id": q["id"], "label": q["label"], "required": bool(q.get("required"))} for q in questions]
            prompt = (
                f"Candidate: {name} ({headline}, {exp_years} yrs exp). Verified skills: {skills}.\n"
                f"Job: {title} at {company}.\n"
                f"Questions JSON: {q_list}\n"
                "Return valid JSON object mapping each question id to a concise truthful 1-3 sentence applicant answer strictly grounded in verified facts."
            )
            try:
                resp, _ = complete_json(
                    prompt,
                    system="You draft truthful ATS screening form answers strictly grounded in verified candidate facts.",
                    config=cfg,
                    timeout=14,
                )
                if isinstance(resp, dict):
                    ai_map = resp
            except Exception:
                pass
        for q in questions:
            qid = q["id"]
            if isinstance(ai_map.get(qid), str) and ai_map[qid].strip():
                continue
            qlow = (q.get("label") or "").casefold()
            if "why" in qlow or "interest" in qlow:
                ai_map[qid] = (
                    f"I bring {exp_years or 'hands-on'} years of experience in {skills or headline or 'cloud engineering'} "
                    f"and am eager to contribute to {company}'s {title} initiatives."
                )
            elif "summary" in qlow or "about you" in qlow or "cover letter" in qlow:
                ai_map[qid] = f"{headline or name}: verified engineering background across {skills}."
        return ai_map

    proposed = propose(
        fields,
        state["facts"],
        state["preferences"],
        details=state.get("details"),
        ai_helper=_ai_helper,
        uploaded_resume=state.get("uploaded_resume"),
        job={"company": company, "title": title, "locations": state.get("locations") or []},
        saved_answers=state.get("saved_answers"),
    )
    filled_count = sum(1 for f in proposed if f.get("proposal"))
    att_ready = any(f.get("type") == "file" and f.get("attachment_ready") for f in proposed)
    _report_worker_state(
        "form_filling",
        f"Auto-filled {filled_count}/{len(proposed)} fields for {company}",
        {"run_id": str(state.get("run_id") or ""), "company": company, "filled": filled_count, "total": len(proposed)},
    )
    _append_run_audit(
        state.get("run_id"),
        state.get("lease_token"),
        "form_filling",
        f"Pre-filled {filled_count}/{len(proposed)} fields"
        + (" · original résumé ready" if att_ready else ""),
    )

    def _on_fill_frame(stage: str, msg: str, frame: bytes, field_label: str = "", typed_value: str = ""):
        _push_live_frame(
            state.get("run_id"),
            state.get("lease_token"),
            stage,
            msg,
            frame,
            kind="filled_live_page",
            seq=_next_seq(),
            field_label=field_label,
            typed_value=typed_value,
        )

    filled_live_page = capture_live_fill_preview(
        state["ats_type"],
        state["destination"],
        proposed,
        on_frame=_on_fill_frame,
    )
    return {"fields": proposed, "live_page": live_page, "filled_live_page": filled_live_page, "diagnostics": diag}


def preview(state):
    company = state.get("company") or state.get("ats_type") or "employer"
    _report_worker_state(
        "rendering_preview",
        f"Rendering visual field preview for {company}",
        {"run_id": str(state.get("run_id") or ""), "company": company, "ats_type": state.get("ats_type")},
    )
    _append_run_audit(state.get("run_id"), state.get("lease_token"), "rendering_preview", "Capturing field, review & live page snapshots")
    images = render_review(state["fields"])
    if state.get("live_page"):
        images["live_page"] = state["live_page"]
    if state.get("filled_live_page"):
        images["filled_live_page"] = state["filled_live_page"]
    return {"images": images}


def build_workflow():
    workflow = StateGraph(State)
    workflow.add_node("tailor", tailor)
    workflow.add_node("inspect", inspect)
    workflow.add_node("preview", preview)
    workflow.add_edge(START, "tailor")
    workflow.add_edge("tailor", "inspect")
    workflow.add_edge("inspect", "preview")
    workflow.add_edge("preview", END)
    return workflow.compile()


def claim():
    lease = uuid4()
    with connect() as db:
        return db.execute(
            """WITH pending AS (
                   SELECT run.id
                   FROM application_dry_runs AS run
                   JOIN owner AS o ON o.id = run.owner_id
                   WHERE (run.state = 'queued' OR (run.state = 'inspecting' AND run.lease_expires_at <= now()))
                     AND NOT o.previews_paused
                   ORDER BY run.created_at
                   FOR UPDATE OF run SKIP LOCKED
                   LIMIT 1
               )
               UPDATE application_dry_runs AS run SET state = 'inspecting', lease_token = %s,
                   lease_expires_at = now() + interval '5 minutes', updated_at = now(),
                   audit = audit || jsonb_build_array(jsonb_build_object('event','inspecting','at',now()))
               FROM pending WHERE run.id = pending.id RETURNING run.*""", (lease,),
        ).fetchone()


def inputs_for(run):
    with connect() as db:
        current = current_inputs(db, run["owner_id"])
        if current is None or current[0] != run["profile_revision_id"] or current[3] != run["preferences_hash"]:
            raise ValueError("The approved profile or preferences changed before inspection.")
        scored = db.execute(
            """SELECT scored.score, scored.coverage, scored.blockers, scored.components,
                      job.company, job.title, job.locations, job.workplace
               FROM matchable_jobs AS job
               JOIN job_matches AS scored ON scored.job_id = job.id AND scored.job_signature = job.signature
               WHERE job.id = %s AND job.signature = %s AND scored.profile_revision_id = %s
                   AND scored.preferences_hash = %s AND scored.algorithm = %s""",
            (run["job_id"], run["job_signature"], current[0], current[3], ALGORITHM),
        ).fetchone()
        if not scored:
            raise ValueError("The employer posting changed or closed before inspection.")
        preflight = validate_run_preferences(
            job=dict(scored),
            scored=dict(scored),
            prefs=current[2],
            enforce_cap=False,
        )
        was_auto = any((e or {}).get("event") == "autopilot_auto_queued" for e in (run.get("audit") or []))
        if was_auto and not preflight["passed"]:
            raise ValueError(f"Preference validation hold: {preflight['summary']}")
        details = load_effective_details(db, run["owner_id"], current[1])
        saved_rows = db.execute(
            "SELECT question_key, answer FROM owner_saved_answers WHERE owner_id = %s",
            (run["owner_id"],),
        ).fetchall()
        saved_answers = {r["question_key"]: r["answer"] for r in saved_rows}
        uploaded = db.execute(
            """SELECT id, filename, content_type, (file_bytes IS NOT NULL) AS has_file
               FROM resume_uploads
               WHERE owner_id = %s
               ORDER BY uploaded_at DESC LIMIT 1""",
            (run["owner_id"],),
        ).fetchone() or {}
        llm_cfg = resolve_llm_config(db, run["owner_id"])
    return {
        "run_id": run["id"],
        "lease_token": run["lease_token"],
        "company": scored["company"],
        "title": scored["title"],
        "locations": list(scored.get("locations") or []),
        "facts": current[1],
        "details": dict(details),
        "saved_answers": saved_answers,
        "preferences": current[2],
        "preflight": preflight,
        "uploaded_resume": dict(uploaded),
        "llm_config": llm_cfg,
        "matched_skills": scored["components"]["skills"]["evidence"]["matched_approved"],
        "ats_type": run["ats_type"],
        "destination": run["destination"],
    }


def finish(run, result=None, reason=None, auto_mode="review", *, preflight=None, diagnostics=None, live_page=None):
    answers = {field["id"]: field["proposal"] for field in result["fields"] if field["proposal"]} if result else None
    preflight_data = preflight if preflight is not None else (result or {}).get("preflight") or {}
    diag_data = diagnostics if diagnostics is not None else (result or {}).get("diagnostics") or {}
    if result:
        if auto_mode == "autopilot":
            if preflight_data and not preflight_data.get("passed", True):
                state = "needs_approval"
                reason = f"Preference validation hold: {preflight_data.get('summary')}"
            else:
                ok, auto_reason = is_autopilot_eligible(result["fields"], answers)
                state = "approved" if ok else "needs_approval"
                reason = auto_reason if ok else f"Autopilot paused: {auto_reason}"
        else:
            state = "needs_approval"
    else:
        state = "failed"
    audit_event = "autopilot_approved" if state == "approved" else state
    with connect() as db:
        updated = db.execute(
            """UPDATE application_dry_runs SET state = %s, reason = %s,
                   draft = %s, fields = %s, answers = %s, preflight = %s, diagnostics = %s,
                   review_version = review_version + 1,
                   updated_at = now(), lease_token = NULL, lease_expires_at = NULL,
                   audit = audit || jsonb_build_array(
                       jsonb_strip_nulls(jsonb_build_object(
                           'event', %s::text,
                           'detail', NULLIF(%s::text, ''),
                           'at', now()
                       ))
                   )
               WHERE id = %s AND state = 'inspecting' AND lease_token = %s""",
            (state, reason, Jsonb(result["draft"]) if result else None,
             Jsonb(result["fields"]) if result else None, Jsonb(answers) if result else None,
             Jsonb(preflight_data), Jsonb(diag_data),
             audit_event, (reason or "")[:200], run["id"], run["lease_token"]),
        )
        artifacts = dict((result or {}).get("images") or {})
        if live_page and "live_page" not in artifacts:
            artifacts["live_page"] = live_page
        if updated.rowcount and artifacts:
            with db.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO dry_run_artifacts (run_id, kind, image) VALUES (%s, %s, %s)
                       ON CONFLICT (run_id, kind) DO UPDATE SET image = excluded.image""",
                    [(run["id"], kind, image) for kind, image in artifacts.items()],
                )
        if updated.rowcount and state == "approved":
            from jobmate.user_intent import ensure_outreach_draft_for_job
            job_meta = db.execute("SELECT owner_id, job_id FROM application_dry_runs WHERE id = %s", (run["id"],)).fetchone()
            j_row = db.execute("SELECT company, title FROM jobs WHERE id = %s", (job_meta["job_id"],)).fetchone() if job_meta else None
            if job_meta and j_row:
                ensure_outreach_draft_for_job(
                    db, job_meta["owner_id"], job_meta["job_id"],
                    company=j_row["company"], role_title=j_row["title"],
                )


def autopilot_enqueue(limit: int = 2) -> int:
    """When Automation Mode is 'autopilot', auto-queue eligible DIRECT_ATS jobs per owner cleanly & report telemetry."""
    total_queued = 0
    with connect() as db:
        owners = db.execute("SELECT id, previews_paused FROM owner ORDER BY id").fetchall()
        if not owners:
            return 0
        for control in owners:
            oid = control["id"]
            inputs = current_inputs(db, oid)
            if inputs is None:
                if oid == 1:
                    _report_worker_state("waiting_profile", "Waiting for approved profile & preferences")
                continue
            revision, _, prefs, digest = inputs
            mode = prefs.get("automation_mode", "review")
            ats_channel = (prefs.get("channels") or {}).get("employer_ats") or {}
            daily_cap = int(ats_channel.get("daily_limit") or 5)
            floor = int(prefs.get("min_match_score") or 70)
            today_used = db.execute(
                """SELECT count(*) AS c FROM application_dry_runs
                   WHERE owner_id = %s
                     AND state NOT IN ('failed', 'rejected')
                     AND (created_at AT TIME ZONE 'Asia/Kolkata')::date = (now() AT TIME ZONE 'Asia/Kolkata')::date""",
                (oid,),
            ).fetchone()["c"]
            stats_row = db.execute(
                """SELECT count(*) FILTER (WHERE route.strategy = 'DIRECT_ATS') AS direct_total,
                          count(*) FILTER (WHERE route.strategy = 'DIRECT_ATS' AND COALESCE(m.score, 0) >= %s) AS direct_ready,
                          max(m.score) AS best_score
                   FROM job_matches m
                   JOIN matchable_jobs job ON job.id = m.job_id AND job.signature = m.job_signature
                   LEFT JOIN job_routes route
                     ON route.profile_revision_id = m.profile_revision_id
                    AND route.job_id = m.job_id
                    AND route.preferences_hash = m.preferences_hash
                    AND route.algorithm = m.algorithm
                    AND route.strategy_revision = %s
                   WHERE m.profile_revision_id = %s
                     AND m.preferences_hash = %s
                     AND m.algorithm = %s""",
                (floor, REVISION, revision, digest, ALGORITHM),
            ).fetchone() or {}
            telemetry_detail = {
                "automation_mode": mode,
                "previews_paused": bool(control["previews_paused"]),
                "ats_enabled": bool(ats_channel.get("enabled")),
                "daily_cap": daily_cap,
                "today_used": today_used,
                "min_match_score": floor,
                "direct_ats_total": int(stats_row.get("direct_total") or 0),
                "direct_ats_ready": int(stats_row.get("direct_ready") or 0),
                "best_score": int(stats_row["best_score"]) if stats_row.get("best_score") is not None else None,
            }
            if control["previews_paused"]:
                if oid == 1:
                    _report_worker_state("paused", "Autopilot queue is paused by workspace control", telemetry_detail)
                continue
            if mode != "autopilot":
                if oid == 1:
                    _report_worker_state("standby", f"Standing by in {mode} mode — manual queue only", telemetry_detail)
                continue
            if not ats_channel.get("enabled"):
                if oid == 1:
                    _report_worker_state("blocked", "Employer ATS channel is disabled in Settings", telemetry_detail)
                continue
            remaining = max(0, min(limit, daily_cap - today_used))
            if remaining == 0:
                if oid == 1:
                    _report_worker_state("cap_reached", f"Daily ATS limit reached ({today_used}/{daily_cap} today)", telemetry_detail)
                continue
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
                (REVISION, revision, digest, ALGORITHM, floor, oid, oid, max(remaining * 4, 12)),
            ).fetchall()
            queued = 0
            queued_names = []
            for item in candidates:
                if queued >= remaining:
                    break
                preflight = validate_run_preferences(
                    job=dict(item),
                    scored=dict(item),
                    prefs=prefs,
                    usage_today=today_used + queued,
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
                               jsonb_build_array(jsonb_build_object('event', 'autopilot_auto_queued', 'detail', %s::text, 'at', now())))
                       ON CONFLICT (owner_id, job_id) WHERE state IN ('queued', 'inspecting', 'needs_approval')
                       DO NOTHING RETURNING id""",
                    (oid, revision, item["job_id"], digest, item["signature"], item["ats_type"], destination, Jsonb(preflight), preflight["summary"][:180]),
                ).fetchone()
                if row:
                    queued += 1
                    queued_names.append(f"{item['company']} ({item['title'][:36]})")
            total_queued += queued
            if oid == 1:
                if queued > 0:
                    _report_worker_state(
                        "enqueued",
                        f"Autopilot queued {queued} job(s): {', '.join(queued_names)}",
                        {**telemetry_detail, "queued_now": queued},
                    )
                else:
                    best = telemetry_detail["best_score"]
                    ready = telemetry_detail["direct_ats_ready"]
                    headline = (
                        f"Autopilot watching every 15s · {ready} DIRECT_ATS eligible >= {floor}% (best live score: {best if best is not None else 0}%)"
                        if ready == 0
                        else f"Autopilot watching every 15s · {ready} ready, all processed or active ({today_used}/{daily_cap} today)"
                    )
                    _report_worker_state("watching", headline, telemetry_detail)
    return total_queued


def background_calibration_tick() -> None:
    """Autonomously score newly ingested jobs, auto-calibrate empty seniority intent, and recheck paused runs."""
    try:
        from jobmate.user_intent import sync_owner_pipeline_background

        with connect() as db:
            owners = [r["id"] for r in db.execute("SELECT id FROM owner ORDER BY id").fetchall()]
        for oid in owners:
            sync_owner_pipeline_background(oid, full_rebuild=False)
    except Exception as exc:
        LOG.debug("Background calibration tick skipped: %s", exc)


def main():
    logging.basicConfig(level=logging.INFO)
    workflow = build_workflow()
    failures = 0
    last_autopilot_check = 0.0
    last_calibration_check = 0.0
    while True:
        try:
            run = claim()
            failures = 0
        except psycopg.Error as error:
            failures += 1
            wait = min(60, 5 * (2 ** min(failures - 1, 3)))
            LOG.warning("Dry-run worker DB unavailable (%s); retrying in %ss", type(error).__name__, wait)
            time.sleep(wait)
            continue
        if run is None:
            now_mono = time.monotonic()
            if now_mono - last_calibration_check >= 45:
                last_calibration_check = now_mono
                background_calibration_tick()
            if now_mono - last_autopilot_check >= 15:
                last_autopilot_check = now_mono
                try:
                    n = autopilot_enqueue(limit=2)
                    if n > 0:
                        LOG.info("Autopilot auto-queued %s DIRECT_ATS job(s)", n)
                        continue
                except Exception as exc:
                    LOG.debug("Autopilot sweep check skipped: %s", exc)
            time.sleep(3)
            continue
        run_inputs = None
        try:
            run_inputs = inputs_for(run)
            result = workflow.invoke(run_inputs)
        except FormInspectionError as exc:
            finish(
                run,
                reason=str(exc),
                preflight=(run_inputs or {}).get("preflight"),
                diagnostics=exc.diagnostics,
                live_page=exc.live_page,
            )
            _report_worker_state("error", f"Inspection failed: {str(exc)[:180]}")
        except (URLError, TimeoutError):
            finish(
                run,
                reason="The employer form could not be reached for read-only inspection.",
                preflight=(run_inputs or {}).get("preflight"),
                diagnostics={"error_type": "network_timeout"},
            )
            _report_worker_state("error", "Employer ATS form unreachable during inspection")
        except ValueError as exc:
            finish(
                run,
                reason=str(exc),
                preflight=(run_inputs or {}).get("preflight"),
                diagnostics={"error_type": "validation_hold"},
            )
            _report_worker_state("error", f"Dry run paused: {exc}")
        except psycopg.Error as error:
            LOG.warning("Dry-run finish DB error (%s)", type(error).__name__)
            time.sleep(5)
        except Exception as exc:
            LOG.warning("Dry run %s could not finish: %s", run["id"], exc)
            finish(
                run,
                reason="The offline preview could not be generated. Retry after checking the worker.",
                preflight=(run_inputs or {}).get("preflight"),
                diagnostics={"error_type": type(exc).__name__, "error_message": str(exc)[:240]},
            )
            _report_worker_state("error", "Offline preview failed — check worker logs")
        else:
            mode = (run_inputs or {}).get("preferences", {}).get("automation_mode", "review")
            finish(
                run,
                result=result,
                auto_mode=mode,
                preflight=(run_inputs or {}).get("preflight"),
                diagnostics=result.get("diagnostics"),
                live_page=result.get("live_page"),
            )
            company = (run_inputs or {}).get("company") or run.get("ats_type")
            _report_worker_state(
                "completed_run",
                f"Finished {company} in {mode} mode ({'auto-approved' if mode == 'autopilot' else 'awaiting approval'})",
                {"automation_mode": mode, "run_id": str(run["id"]), "company": company},
            )
            LOG.info("Dry run %s processed (mode=%s)", run["id"], mode)


if __name__ == "__main__":
    main()
