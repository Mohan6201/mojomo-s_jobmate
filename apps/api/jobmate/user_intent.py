"""Autonomous user-intent inference, implicit feedback learning, and background pipeline synchronization."""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from psycopg.types.json import Jsonb

from .db import connect
from .dry_run_plan import is_autopilot_eligible, propose
from .matches import current_inputs, rebuild, rebuild_unscored
from .models import Preferences
from .profile_hydration import load_effective_details
from .routes_store import rebuild_routes
from .scoring import CANONICAL_CATEGORIES

LOG = logging.getLogger("jobmate.user_intent")


def infer_seniorities_from_profile(
    experience_years: float | None,
    target_roles: list[str] | None = None,
) -> list[str]:
    """Infer target seniority tiers from verified experience years and explicit role prefixes."""
    explicit: list[str] = []
    joined_roles = " ".join(target_roles or []).casefold()
    if re.search(r"\b(intern|junior|jr\.?|entry|associate|sde\s*1)\b", joined_roles):
        explicit.append("entry")
    if re.search(r"\b(staff|principal|distinguished|architect)\b", joined_roles):
        explicit.append("staff")
    if re.search(r"\b(manager|director|vp|head of|lead)\b", joined_roles):
        explicit.append("management")

    inferred: list[str] = []
    if experience_years is not None:
        if experience_years <= 1.5:
            inferred = ["entry", "mid"]
        elif experience_years <= 8.5:
            inferred = ["mid", "senior"]
        else:
            inferred = ["senior", "staff", "management"]

    for level in explicit:
        if level not in inferred:
            inferred.append(level)
    return inferred


def infer_categories_from_profile(
    facts: list[dict],
    details: dict[str, Any],
    target_roles: list[str] | None = None,
) -> list[str]:
    """Infer top 1-2 standardized role categories from verified skills and target roles."""
    skill_text = " ".join(str(f.get("value") or "") for f in facts if f.get("kind") == "skill").casefold()
    role_text = " ".join(list(target_roles or []) + [str(details.get("headline") or "")]).casefold()
    scored: list[tuple[int, str]] = []
    for cat_name, keywords in CANONICAL_CATEGORIES:
        role_hits = sum(3 for kw in keywords if kw in role_text)
        skill_hits = sum(1 for kw in keywords if kw in skill_text)
        total = role_hits + min(4, skill_hits)
        if total >= 3:
            scored.append((total, cat_name))
    scored.sort(key=lambda item: -item[0])
    return [cat for _, cat in scored[:2]]


def auto_calibrate_user_intent(db, owner_id: int) -> dict[str, Any]:
    """Silently calibrate unconfigured seniority bounds from verified résumé/profile facts."""
    inputs = current_inputs(db, owner_id)
    if inputs is None:
        return {"calibrated": False}
    _, facts, prefs, _ = inputs
    if prefs.get("target_seniorities"):
        return {"calibrated": False, "reason": "already_set"}

    details = load_effective_details(db, owner_id, facts)
    raw_years = details.get("experience_years")
    if raw_years is None:
        raw_years = next((f.get("value") for f in facts if f.get("kind") == "experience_years"), None)
    try:
        years = float(raw_years) if raw_years not in (None, "") else None
    except (TypeError, ValueError):
        years = None

    inferred_sen = infer_seniorities_from_profile(years, prefs.get("target_roles") or [])
    if not inferred_sen:
        return {"calibrated": False}

    merged = dict(prefs)
    merged["target_seniorities"] = inferred_sen
    validated = Preferences.model_validate(merged)
    db.execute(
        """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
           ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
        (owner_id, Jsonb(validated.model_dump(mode="json"))),
    )
    return {"calibrated": True, "target_seniorities": inferred_sen}


def record_implicit_interest(db, owner_id: int, job_id: int) -> None:
    """Silently record positive intent when the owner queues/applies to a job unless already rated."""
    try:
        db.execute(
            """INSERT INTO job_feedback (owner_id, job_id, signal, reason, created_at)
               VALUES (%s, %s, 'interested', 'implicit_action', now())
               ON CONFLICT (owner_id, job_id) DO NOTHING""",
            (owner_id, job_id),
        )
    except Exception:
        pass


def recheck_paused_runs_for_owner(owner_id: int) -> dict[str, int] | None:
    """Re-evaluate all paused dry runs for an owner without HTTP/FastAPI coupling so workers can call it too."""
    resolved_runs = 0
    promoted_runs = 0
    with connect() as db:
        inputs = current_inputs(db, owner_id)
        if not inputs:
            return None
        revision, facts, prefs, digest = inputs
        details = load_effective_details(db, owner_id, facts)
        saved_rows = db.execute(
            "SELECT question_key, answer FROM owner_saved_answers WHERE owner_id = %s",
            (owner_id,),
        ).fetchall()
        saved_map = {r["question_key"]: r["answer"] for r in saved_rows}
        uploaded = db.execute(
            """SELECT id, filename, content_type, (file_bytes IS NOT NULL) AS has_file
               FROM resume_uploads
               WHERE owner_id = %s
               ORDER BY uploaded_at DESC LIMIT 1""",
            (owner_id,),
        ).fetchone() or {}
        auto_mode = prefs.get("automation_mode", "review")
        paused_rows = db.execute(
            """SELECT r.id, r.fields, r.answers, r.state, r.reason, j.company, j.title, j.locations
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               WHERE r.owner_id = %s AND r.state = 'needs_approval'
               FOR UPDATE OF r""",
            (owner_id,),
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


def sync_owner_pipeline_background(owner_id: int, *, full_rebuild: bool = False) -> dict[str, Any]:
    """Run autonomous intent calibration, batch-committed scoring, route evaluation, and paused dry-run recheck."""
    summary: dict[str, Any] = {"owner_id": owner_id, "scored": 0, "rechecked": 0, "approved": 0}
    try:
        with connect(autocommit=True) as lock_conn:
            locked = lock_conn.execute(
                "SELECT pg_try_advisory_lock(8824100 + %s) AS ok",
                (int(owner_id),),
            ).fetchone()
            if not locked or not locked["ok"]:
                return {**summary, "skipped": "locked"}
            try:
                with connect() as db:
                    cal = auto_calibrate_user_intent(db, owner_id)
                    summary["calibrated"] = cal.get("calibrated", False)
                    inputs = current_inputs(db, owner_id)

                if inputs is not None:
                    if full_rebuild:
                        after_id = 0
                        while True:
                            with connect() as batch_db:
                                page = rebuild(batch_db, inputs, after_id, 500)
                                evaluated = page.get("evaluated") or 0
                                through_id = page.get("last_evaluated_id")
                                summary["scored"] += evaluated
                                if through_id and evaluated:
                                    rebuild_routes(batch_db, owner_id, inputs, after_id, evaluated, through_id)
                                after_id = page.get("next_after_id")
                            if after_id is None:
                                break
                    else:
                        while True:
                            with connect() as batch_db:
                                batch = rebuild_unscored(batch_db, owner_id, inputs, limit=500)
                            summary["scored"] += batch
                            if batch < 500:
                                break
            finally:
                lock_conn.execute("SELECT pg_advisory_unlock(8824100 + %s)", (int(owner_id),))

        recheck = recheck_paused_runs_for_owner(owner_id) or {}
        summary["rechecked"] = recheck.get("checked", 0)
        summary["approved"] = recheck.get("approved", 0)
    except Exception as exc:
        LOG.warning("Background sync failed for owner %s: %s", owner_id, exc)
    return summary


def trigger_background_sync(owner_id: int, *, full_rebuild: bool = False) -> None:
    """Spawn a daemon background worker thread so API responses return immediately while scoring & rechecks run."""
    t = threading.Thread(
        target=sync_owner_pipeline_background,
        args=(owner_id,),
        kwargs={"full_rebuild": full_rebuild},
        name=f"jobmate-bg-sync-{owner_id}",
        daemon=True,
    )
    t.start()
