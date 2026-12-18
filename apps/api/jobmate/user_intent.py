"""Autonomous user-intent inference, implicit feedback learning, and background pipeline synchronization."""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from psycopg.types.json import Jsonb

from .db import connect
from .dry_run_plan import is_autopilot_eligible, propose, validate_run_preferences
from .locations import countries_of, location_key
from .matches import current_inputs, rebuild, rebuild_unscored
from .models import Preferences
from .profile_hydration import load_effective_details
from .resume import extract_candidates
from .role_intelligence import (
    CURATED_BOARD_PACKS,
    infer_domain_profile,
    infer_roles_from_resume_text,
    recommended_packs_for_user,
    render_outreach_draft_content,
)
from .routes_store import rebuild_routes
from .scoring import ALGORITHM, CANONICAL_CATEGORIES, infer_preferred_clouds, phrase, score_job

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
        if total >= 3 and (role_hits >= 3 or skill_hits >= 3):
            scored.append((total, cat_name))
    scored.sort(key=lambda item: -item[0])
    if len(scored) >= 2 and scored[0][0] >= scored[1][0] * 2:
        return [scored[0][1]]
    return [cat for _, cat in scored[:2]]


def _sync_missing_resume_skills(db, owner_id: int, facts: list[dict]) -> bool:
    """One-time backfill of explicit Skills-section items when an older parser missed headings."""
    ru = db.execute(
        """SELECT id, candidates, extracted_text
           FROM resume_uploads
           WHERE owner_id = %s
           ORDER BY uploaded_at DESC LIMIT 1""",
        (owner_id,),
    ).fetchone()
    if not ru or not ru.get("extracted_text"):
        return False
    existing_cands = list(ru.get("candidates") or [])
    if any(isinstance(c, dict) and c.get("kind") == "skill" for c in existing_cands):
        return False

    fresh_candidates = extract_candidates(str(ru["extracted_text"]))
    resume_skills = [c for c in fresh_candidates if c.get("kind") == "skill" and str(c.get("value") or "").strip()]
    if not resume_skills:
        return False

    db.execute(
        "UPDATE resume_uploads SET candidates = %s WHERE id = %s",
        (Jsonb(fresh_candidates), ru["id"]),
    )
    existing_norm = {
        phrase(str(f.get("value") or ""))
        for f in facts
        if f.get("kind") == "skill" and str(f.get("value") or "").strip()
    }
    added_skills: list[dict] = []
    for cand in resume_skills:
        val = str(cand["value"]).strip()
        key = phrase(val)
        if key and key not in existing_norm:
            existing_norm.add(key)
            added_skills.append(
                {
                    "kind": "skill",
                    "value": val,
                    "source": "resume_skills_sync",
                    "evidence": str(cand.get("evidence") or val)[:300],
                }
            )
    if not added_skills:
        return False

    merged_facts = list(facts) + added_skills
    db.execute(
        "INSERT INTO profile_revisions (owner_id, facts) VALUES (%s, %s)",
        (owner_id, Jsonb(merged_facts)),
    )
    pd_row = db.execute("SELECT skills FROM profile_details WHERE owner_id = %s", (owner_id,)).fetchone()
    if pd_row is not None:
        pd_skills = list(pd_row.get("skills") or [])
        pd_norm = {phrase(str(s)) for s in pd_skills}
        for item in added_skills:
            if phrase(item["value"]) not in pd_norm:
                pd_norm.add(phrase(item["value"]))
                pd_skills.append(item["value"])
        db.execute(
            "UPDATE profile_details SET skills = %s, updated_at = now() WHERE owner_id = %s",
            (Jsonb(pd_skills), owner_id),
        )
    return True


def auto_calibrate_user_intent(db, owner_id: int) -> dict[str, Any]:
    """Silently sync missed résumé skills and calibrate unconfigured intent from verified facts."""
    inputs = current_inputs(db, owner_id)
    if inputs is None:
        return {"calibrated": False}
    _, facts, prefs, _ = inputs

    skills_synced = _sync_missing_resume_skills(db, owner_id, facts)
    if skills_synced:
        refreshed = current_inputs(db, owner_id)
        if refreshed is not None:
            _, facts, prefs, _ = refreshed

    details = load_effective_details(db, owner_id, facts)
    raw_years = details.get("experience_years")
    if raw_years is None:
        raw_years = next((f.get("value") for f in facts if f.get("kind") == "experience_years"), None)
    try:
        years = float(raw_years) if raw_years not in (None, "") else None
    except (TypeError, ValueError):
        years = None

    merged = dict(prefs)
    updated_fields: list[str] = []

    if not prefs.get("target_roles"):
        latest_ru = db.execute(
            "SELECT extracted_text FROM resume_uploads WHERE owner_id = %s ORDER BY uploaded_at DESC LIMIT 1",
            (owner_id,),
        ).fetchone()
        inferred_roles = infer_roles_from_resume_text(
            str((latest_ru or {}).get("extracted_text") or ""),
            facts,
            str(details.get("headline") or details.get("current_role_title") or ""),
        )
        if inferred_roles:
            merged["target_roles"] = inferred_roles[:6]
            updated_fields.append("target_roles")

    if not prefs.get("target_seniorities"):
        inferred_sen = infer_seniorities_from_profile(years, merged.get("target_roles") or [])
        if inferred_sen:
            merged["target_seniorities"] = inferred_sen
            updated_fields.append("target_seniorities")

    if not prefs.get("target_categories"):
        inferred_cats = infer_categories_from_profile(facts, details, merged.get("target_roles") or [])
        if inferred_cats:
            merged["target_categories"] = inferred_cats
            updated_fields.append("target_categories")

    if not prefs.get("locations") and details.get("location"):
        loc_text = str(details["location"]).strip()
        if countries_of(location_key(loc_text)):
            merged["locations"] = [loc_text, "Remote"]
            if not prefs.get("work_modes"):
                merged["work_modes"] = ["hybrid", "remote", "onsite"]
            updated_fields.append("locations")

    if updated_fields:
        validated = Preferences.model_validate(merged)
        db.execute(
            """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
               ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
            (owner_id, Jsonb(validated.model_dump(mode="json"))),
        )

    # Seed notice_period saved answer automatically if user already confirmed notice_days in preferences.
    if merged.get("notice_days") is not None:
        n_days = int(merged["notice_days"])
        notice_ans = "Immediate (0 days)" if n_days == 0 else f"{n_days} days"
        db.execute(
            """INSERT INTO owner_saved_answers (owner_id, question_key, question_label, answer, source, updated_at)
               VALUES (%s, 'notice_period', 'Notice Period', %s, 'preferences_sync', now())
               ON CONFLICT (owner_id, question_key) DO NOTHING""",
            (owner_id, notice_ans),
        )

    if not skills_synced and not updated_fields:
        return {"calibrated": False, "reason": "already_set"}

    return {
        "calibrated": True,
        "skills_synced": skills_synced,
        "target_seniorities": merged.get("target_seniorities", []),
        "target_categories": merged.get("target_categories", []),
    }


def rebuild_all_for_inputs(db, owner_id: int, inputs, *, batch_size: int = 500) -> int:
    """Single centralized 500-row batch rescorer & router shared across profile, résumé, and sync flows."""
    if inputs is None:
        return 0
    evaluated = 0
    cursor = 0
    while True:
        if db is not None:
            page = rebuild(db, inputs, cursor, batch_size)
            batch_eval = int(page.get("evaluated") or 0)
            evaluated += batch_eval
            through_id = page.get("last_evaluated_id")
            if through_id and batch_eval:
                rebuild_routes(db, owner_id, inputs, cursor, batch_eval, through_id)
            cursor = page.get("next_after_id")
        else:
            with connect() as batch_db:
                page = rebuild(batch_db, inputs, cursor, batch_size)
                batch_eval = int(page.get("evaluated") or 0)
                evaluated += batch_eval
                through_id = page.get("last_evaluated_id")
                if through_id and batch_eval:
                    rebuild_routes(batch_db, owner_id, inputs, cursor, batch_eval, through_id)
                cursor = page.get("next_after_id")
        if cursor is None:
            break
    return evaluated


def build_career_brain(db, owner_id: int) -> dict[str, Any]:
    """Build the unified résumé-driven user model across profile, preferences, saved answers, and boards."""
    inputs = current_inputs(db, owner_id)
    revision = inputs[0] if inputs else None
    facts = inputs[1] if inputs else []
    prefs = inputs[2] if inputs else {}
    details = load_effective_details(db, owner_id, facts)

    rev_row = db.execute(
        "SELECT resume_id FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
        (owner_id,),
    ).fetchone() or {}
    applied_resume_id = rev_row.get("resume_id")
    latest_ru = db.execute(
        """SELECT id, filename, char_count, extracted_text, (file_bytes IS NOT NULL) AS has_file, uploaded_at
           FROM resume_uploads WHERE owner_id = %s ORDER BY uploaded_at DESC LIMIT 1""",
        (owner_id,),
    ).fetchone()

    saved_rows = db.execute(
        "SELECT question_key, answer FROM owner_saved_answers WHERE owner_id = %s",
        (owner_id,),
    ).fetchall()
    saved_map = {r["question_key"]: r["answer"] for r in saved_rows}

    skills = list(
        dict.fromkeys(
            [str(s).strip() for s in (details.get("skills") or []) if str(s).strip()]
            + [str(f.get("value")).strip() for f in facts if f.get("kind") == "skill" and str(f.get("value") or "").strip()]
        )
    )
    raw_years = details.get("experience_years")
    if raw_years is None:
        raw_years = next((f.get("value") for f in facts if f.get("kind") == "experience_years"), None)
    try:
        years = float(raw_years) if raw_years not in (None, "") else None
    except (TypeError, ValueError):
        years = None

    resume_text = str((latest_ru or {}).get("extracted_text") or "")
    headline = str(details.get("headline") or details.get("current_role_title") or "").strip()
    inferred_roles = infer_roles_from_resume_text(resume_text, facts, headline)
    domain_profile = infer_domain_profile(inferred_roles or prefs.get("target_roles"), headline, skills)
    inferred_cats = infer_categories_from_profile(facts, {"headline": headline}, inferred_roles)
    inferred_sen = infer_seniorities_from_profile(years, inferred_roles)
    preferred_clouds = sorted(infer_preferred_clouds(facts, {"target_roles": inferred_roles or prefs.get("target_roles") or []}))

    metric_pat = re.compile(r"\b\d+(?:\.\d+)?%|\b\d+\+|\b\d+\s*(?:ms|mins?|minutes?|hrs?|hours?|accounts?|pipelines?|services?)\b", re.I)
    achievements = [
        str(f.get("value") or "").strip()
        for f in facts
        if f.get("kind") == "experience" and metric_pat.search(str(f.get("value") or ""))
    ][:3]

    existing_boards = {
        (r["source"], r["board"])
        for r in db.execute("SELECT source, board FROM job_boards").fetchall()
    }
    rec_packs = recommended_packs_for_user(inferred_roles or prefs.get("target_roles"), headline, skills)["packs"]
    missing_pack_boards: list[dict[str, Any]] = []
    for pack in rec_packs:
        if not pack.get("recommended"):
            continue
        missing = [b for b in pack["boards"] if (b["source"], b["board"]) not in existing_boards]
        if missing:
            missing_pack_boards.append({"pack_id": pack["id"], "title": pack["title"], "missing_count": len(missing)})

    latest_rid_str = str(latest_ru["id"]) if latest_ru and latest_ru.get("id") else ""
    dismissed_rid = saved_map.get("career_brain_dismissed_resume", "")
    unapplied_resume = bool(latest_ru and applied_resume_id and str(latest_ru["id"]) != str(applied_resume_id))
    current_cats = set(prefs.get("target_categories") or [])
    role_drift = bool(
        inferred_cats
        and current_cats
        and current_cats.isdisjoint(set(inferred_cats))
    )
    needs_alignment = bool((unapplied_resume or role_drift) and latest_rid_str and dismissed_rid != latest_rid_str)

    return {
        "has_profile": bool(inputs),
        "revision": revision,
        "identity": {
            "name": details.get("full_name") or next((f.get("value") for f in facts if f.get("kind") == "name"), ""),
            "headline": headline,
            "domain_key": domain_profile["domain_key"],
            "domain_label": domain_profile["domain_label"],
            "primary_cloud": ", ".join(c.upper() for c in preferred_clouds) if preferred_clouds else "",
            "experience_years": years,
            "location": details.get("location") or ", ".join((prefs.get("locations") or [])[:2]),
            "linkedin_url": details.get("linkedin_url") or "",
            "github_url": details.get("github_url") or "",
            "portfolio_url": details.get("portfolio_url") or "",
            "skills": skills,
            "skill_count": len(skills),
            "inferred_roles": inferred_roles,
            "inferred_categories": inferred_cats,
            "inferred_seniorities": inferred_sen,
            "top_achievements": achievements,
            "resume_id": latest_rid_str,
            "resume_filename": (latest_ru or {}).get("filename"),
            "has_resume_file": bool((latest_ru or {}).get("has_file")),
            "notice_days": prefs.get("notice_days"),
        },
        "prefs": prefs,
        "saved_answers": saved_map,
        "alignment": {
            "needs_alignment": needs_alignment,
            "unapplied_resume": unapplied_resume,
            "role_drift": role_drift,
        },
        "missing_packs": missing_pack_boards,
    }


def pending_decisions_for_owner(db, owner_id: int, *, brain: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Return high-signal actions where Career Brain genuinely waits for user confirmation or one-time input."""
    b = brain or build_career_brain(db, owner_id)
    if not b["has_profile"]:
        return []
    ident = b["identity"]
    prefs = b["prefs"]
    saved = b["saved_answers"]
    decisions: list[dict[str, Any]] = []

    if b["alignment"]["needs_alignment"] and ident["inferred_roles"]:
        decisions.append({
            "id": "resume_alignment",
            "kind": "resume_alignment",
            "priority": "high",
            "title": "Align job radar with updated résumé",
            "prompt": (
                f"Your résumé leads with {', '.join(ident['inferred_roles'][:2])} ({ident['domain_label']}). "
                "Update Target Roles & Categories so matches and Autopilot follow it?"
            ),
            "suggested_roles": ident["inferred_roles"][:5],
            "action_label": "Align & Re-score",
            "dismiss_label": "Keep Current",
        })

    if not ident["has_resume_file"]:
        decisions.append({
            "id": "missing_resume_file",
            "kind": "missing_resume_file",
            "priority": "high",
            "title": "Upload PDF/DOCX résumé file for ATS forms",
            "prompt": "External ATS portals require a downloadable PDF or DOCX file. Upload once in Profile to unblock auto-attachments.",
            "action_label": "Upload in Profile",
        })

    if prefs.get("notice_days") is None and "notice_period" not in saved:
        decisions.append({
            "id": "notice_period",
            "kind": "notice_period",
            "priority": "medium",
            "title": "Confirm your Notice Period once",
            "prompt": "Almost every employer ATS form and recruiter screen asks joining availability. Pick once to auto-fill everywhere:",
            "presets": [
                {"label": "Immediate (0 days)", "value": "0"},
                {"label": "15 days", "value": "15"},
                {"label": "30 days", "value": "30"},
                {"label": "60 days", "value": "60"},
            ],
        })

    if not prefs.get("minimum_salary") and not prefs.get("expected_salary") and "expected_ctc" not in saved:
        decisions.append({
            "id": "salary_expectation",
            "kind": "salary_expectation",
            "priority": "medium",
            "title": "Set minimum / expected annual compensation",
            "prompt": "Helps score salary transparency cleanly and answer Expected CTC fields on ATS forms without pausing.",
            "presets": [
                {"label": "INR 14 LPA", "value": "INR 1400000"},
                {"label": "INR 18 LPA", "value": "INR 1800000"},
                {"label": "INR 24 LPA", "value": "INR 2400000"},
            ],
        })

    if b["missing_packs"]:
        total_missing = sum(p["missing_count"] for p in b["missing_packs"])
        pack_titles = ", ".join(p["title"] for p in b["missing_packs"][:2])
        decisions.append({
            "id": "recommended_boards",
            "kind": "recommended_boards",
            "priority": "low",
            "title": f"Activate {total_missing} verified company boards for {ident['domain_label']}",
            "prompt": f"Direct career feeds in {pack_titles} aren't polled yet.",
            "pack_ids": [p["pack_id"] for p in b["missing_packs"]],
            "action_label": f"Enable {total_missing} Boards & Scan",
        })

    return decisions


def resolve_owner_decision(db, owner_id: int, decision_id: str, action: str = "apply", value: str = "") -> dict[str, Any]:
    """Apply user's decision from Summary Decision Center and cascade updates cleanly."""
    brain = build_career_brain(db, owner_id)
    ident = brain["identity"]
    prefs = dict(brain["prefs"] or {})

    if decision_id == "resume_alignment":
        if action == "dismiss":
            if ident["resume_id"]:
                db.execute(
                    """INSERT INTO owner_saved_answers (owner_id, question_key, question_label, answer, source, updated_at)
                       VALUES (%s, 'career_brain_dismissed_resume', 'Dismissed Resume Alignment', %s, 'user_decision', now())
                       ON CONFLICT (owner_id, question_key) DO UPDATE SET answer = excluded.answer, updated_at = now()""",
                    (owner_id, ident["resume_id"]),
                )
            return {"resolved": True, "action": "dismissed", "detail": "Kept your existing target preferences."}

        merged = dict(prefs)
        if ident["inferred_roles"]:
            merged["target_roles"] = ident["inferred_roles"][:6]
        if ident["inferred_categories"]:
            merged["target_categories"] = ident["inferred_categories"]
        if ident["inferred_seniorities"]:
            merged["target_seniorities"] = ident["inferred_seniorities"]
        validated = Preferences.model_validate(merged)
        db.execute(
            """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
               ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
            (owner_id, Jsonb(validated.model_dump(mode="json"))),
        )
        trigger_background_sync(owner_id, full_rebuild=True)
        return {"resolved": True, "action": "aligned", "detail": f"Aligned targets to {', '.join(merged.get('target_roles', [])[:3])} and queued full re-score."}

    if decision_id == "notice_period":
        try:
            days = max(0, min(365, int(re.sub(r"[^\d]", "", value or "") or "0")))
        except ValueError:
            days = 0
        prefs["notice_days"] = days
        validated = Preferences.model_validate(prefs)
        db.execute(
            """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
               ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
            (owner_id, Jsonb(validated.model_dump(mode="json"))),
        )
        notice_ans = "Immediate (0 days)" if days == 0 else f"{days} days"
        db.execute(
            """INSERT INTO owner_saved_answers (owner_id, question_key, question_label, answer, source, updated_at)
               VALUES (%s, 'notice_period', 'Notice Period', %s, 'user_decision', now())
               ON CONFLICT (owner_id, question_key) DO UPDATE SET answer = excluded.answer, updated_at = now()""",
            (owner_id, notice_ans),
        )
        trigger_background_sync(owner_id, full_rebuild=False)
        return {"resolved": True, "action": "notice_saved", "detail": f"Notice period set to {notice_ans}; re-checking paused applications."}

    if decision_id == "salary_expectation":
        clean = (value or "").strip().upper()
        cur = next((c for c in ("INR", "USD", "EUR", "GBP", "CAD", "AUD", "SGD") if c in clean), "INR")
        digits = re.sub(r"[^\d]", "", clean)
        amount = max(1000, min(100_000_000, int(digits))) if digits else 1400000
        if "LPA" in clean and amount < 1000:
            amount = amount * 100000
        prefs["minimum_salary"] = {"annual_amount": amount, "currency": cur}
        prefs["expected_salary"] = {"amount": amount, "currency": cur, "period": "year", "confirmed": True}
        validated = Preferences.model_validate(prefs)
        db.execute(
            """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
               ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
            (owner_id, Jsonb(validated.model_dump(mode="json"))),
        )
        db.execute(
            """INSERT INTO owner_saved_answers (owner_id, question_key, question_label, answer, source, updated_at)
               VALUES (%s, 'expected_ctc', 'Expected Annual Compensation', %s, 'user_decision', now())
               ON CONFLICT (owner_id, question_key) DO UPDATE SET answer = excluded.answer, updated_at = now()""",
            (owner_id, f"{cur} {amount:,}"),
        )
        trigger_background_sync(owner_id, full_rebuild=True)
        return {"resolved": True, "action": "salary_saved", "detail": f"Saved minimum/expected {cur} {amount:,}/yr and queued re-score."}

    if decision_id == "recommended_boards":
        added = 0
        for p in brain["missing_packs"]:
            pack = CURATED_BOARD_PACKS.get(p["pack_id"])
            if not pack:
                continue
            for b in pack["boards"]:
                row = db.execute(
                    """INSERT INTO job_boards (source, board, company, poll_interval_seconds)
                       VALUES (%s, %s, %s, %s)
                       ON CONFLICT (source, board) DO NOTHING
                       RETURNING id""",
                    (b["source"], b["board"], b["company"], b["poll_interval_seconds"]),
                ).fetchone()
                if row:
                    added += 1
        db.execute("SELECT pg_notify('jobmate_boards_sync', 'all')")
        return {"resolved": True, "action": "boards_enabled", "detail": f"Added {added} verified company boards for {ident['domain_label']} and notified ingestion worker."}

    return {"resolved": False, "detail": f"Unknown decision {decision_id}"}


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


def ensure_outreach_draft_for_job(
    db,
    owner_id: int,
    job_id: int | None,
    *,
    company: str,
    role_title: str,
    application_id=None,
    brain: dict[str, Any] | None = None,
) -> bool:
    """Create a Career-Brain-grounded outreach/follow-up draft once when an application is approved or submitted."""
    try:
        if job_id is not None and db.execute(
            "SELECT 1 FROM outreach_drafts WHERE owner_id = %s AND job_id = %s LIMIT 1",
            (owner_id, job_id),
        ).fetchone():
            return False
        if db.execute(
            "SELECT 1 FROM outreach_drafts WHERE owner_id = %s AND lower(company) = lower(%s) AND lower(role_title) = lower(%s) LIMIT 1",
            (owner_id, company, role_title),
        ).fetchone():
            return False

        b = brain or build_career_brain(db, owner_id)
        ident = b["identity"]
        prefs = b["prefs"]
        locs = ", ".join((prefs.get("locations") or [])[:3])
        links = [u for u in (ident.get("portfolio_url"), ident.get("github_url"), ident.get("linkedin_url")) if u]
        rendered = render_outreach_draft_content(
            "cold_recruiter_direct",
            sender=ident.get("name") or "",
            headline=ident.get("headline") or "",
            years=ident.get("experience_years"),
            skills=ident.get("skills") or [],
            notice_days=ident.get("notice_days"),
            location_str=locs,
            domain_label=ident.get("domain_label") or "Engineering",
            achievement=(ident.get("top_achievements") or [""])[0],
            links_line=" · ".join(links[:2]),
            company=company,
            role_title=role_title,
        )
        db.execute(
            """INSERT INTO outreach_drafts
                   (owner_id, job_id, application_id, company, role_title, recipient_name,
                    recipient_channel, tone, subject, body, status)
               VALUES (%s, %s, %s, %s, %s, '', 'email', 'formal', %s, %s, 'draft')""",
            (owner_id, job_id, application_id, company[:220], role_title[:220], rendered["subject"][:220], rendered["body"][:4000]),
        )
        return True
    except Exception:
        return False


def recheck_paused_runs_for_owner(owner_id: int) -> dict[str, int] | None:
    """Re-evaluate failed transient runs, stale paused mismatches, paused forms, and outreach follow-up generation."""
    resolved_runs = 0
    promoted_runs = 0
    retried_runs = 0
    closed_stale = 0
    with connect() as db:
        inputs = current_inputs(db, owner_id)
        if not inputs:
            return None
        revision, facts, prefs, digest = inputs
        details = load_effective_details(db, owner_id, facts)
        brain = build_career_brain(db, owner_id)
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

        # 1. Auto-requeue failed runs caused by resolved runtime deps or stale signature/revision holds when job still fits.
        failed_transient = db.execute(
            """SELECT r.id, r.job_id, j.company, j.title, j.locations, j.workplace,
                      mj.signature AS live_sig, m.score, m.coverage, m.blockers, m.components
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               JOIN matchable_jobs mj ON mj.id = j.id
               LEFT JOIN job_matches m
                 ON m.job_id = j.id AND m.profile_revision_id = %s AND m.preferences_hash = %s AND m.algorithm = %s
               WHERE r.owner_id = %s AND r.state = 'failed'
                 AND (
                     COALESCE(r.diagnostics->>'error_type', '') = 'ModuleNotFoundError'
                     OR r.reason = 'The approved profile or preferences changed before inspection.'
                 )
               FOR UPDATE OF r""",
            (revision, digest, ALGORITHM, owner_id),
        ).fetchall()
        for f_run in failed_transient:
            if f_run.get("score") is not None:
                val = validate_run_preferences(job=f_run, scored=f_run, prefs=prefs, enforce_cap=False)
                if not val["passed"]:
                    continue
            db.execute(
                """UPDATE application_dry_runs
                   SET state = 'queued',
                       profile_revision_id = %s,
                       preferences_hash = %s,
                       job_signature = %s,
                       reason = 'Re-queued with synced profile after recovery',
                       diagnostics = '{}'::jsonb, lease_token = NULL, lease_expires_at = NULL, updated_at = now(),
                       audit = audit || jsonb_build_array(jsonb_build_object('event', 'queued', 'detail', 'Recovered with latest profile & runtime deps', 'at', now()))
                   WHERE id = %s""",
                (revision, digest, f_run["live_sig"], f_run["id"]),
            )
            retried_runs += 1

        paused_rows = db.execute(
            """SELECT r.id, r.job_id, r.fields, r.answers, r.state, r.reason,
                      j.company, j.title, j.locations, j.workplace, j.description,
                      (mj.id IS NOT NULL) AS is_active,
                      m.score, m.coverage, m.blockers, m.components
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               LEFT JOIN matchable_jobs mj ON mj.id = j.id
               LEFT JOIN job_matches m
                 ON m.job_id = j.id AND m.profile_revision_id = %s AND m.preferences_hash = %s AND m.algorithm = %s
               WHERE r.owner_id = %s AND r.state = 'needs_approval'
               FOR UPDATE OF r""",
            (revision, digest, ALGORITHM, owner_id),
        ).fetchall()
        hard_blockers = {
            "location_or_work_mode_conflict",
            "seniority_mismatch",
            "category_mismatch",
            "cloud_provider_mismatch",
            "explicit_us_sponsorship_conflict",
            "avoid_keyword_conflict",
        }
        for run in paused_rows:
            scored_eval = run if run.get("score") is not None else score_job(facts, prefs, run)
            val = validate_run_preferences(job=run, scored=scored_eval, prefs=prefs, enforce_cap=False)
            role_check_passed = next((c["passed"] for c in val["checks"] if c["key"] == "role_fit"), True)
            job_blockers = set(scored_eval.get("blockers") or [])
            if (not run.get("is_active")) or not role_check_passed or (job_blockers & hard_blockers):
                close_reason = (
                    "Closed automatically: Listing expired or removed from employer board"
                    if not run.get("is_active")
                    else f"Closed automatically: {val['summary']}"
                )[:240]
                db.execute(
                    """UPDATE application_dry_runs
                       SET state = 'rejected', reason = %s, review_version = review_version + 1, updated_at = now(),
                           audit = audit || jsonb_build_array(jsonb_build_object('event', 'rejected', 'detail', %s::text, 'at', now()))
                       WHERE id = %s""",
                    (close_reason, close_reason[:180], run["id"]),
                )
                closed_stale += 1
                continue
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
                    ensure_outreach_draft_for_job(db, owner_id, run["job_id"], company=run["company"], role_title=run["title"], brain=brain)

        # Ensure existing approved / applied runs also get a starter follow-up outreach draft if missing.
        for app_row in db.execute(
            """SELECT r.job_id, j.company, j.title
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               WHERE r.owner_id = %s AND r.state = 'approved'
               ORDER BY r.updated_at DESC LIMIT 10""",
            (owner_id,),
        ).fetchall():
            ensure_outreach_draft_for_job(
                db, owner_id, app_row["job_id"],
                company=app_row["company"], role_title=app_row["title"], brain=brain,
            )
    return {"checked": len(paused_rows), "updated": resolved_runs, "approved": promoted_runs, "retried": retried_runs, "closed_stale": closed_stale}


def sync_owner_pipeline_background(owner_id: int, *, full_rebuild: bool = False) -> dict[str, Any]:
    """Run autonomous intent calibration, batch-committed scoring, route evaluation, and paused dry-run recheck."""
    summary: dict[str, Any] = {"owner_id": owner_id, "scored": 0, "rechecked": 0, "approved": 0}
    try:
        with connect() as lock_conn:
            lock_conn.autocommit = True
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
                    has_current = False
                    if inputs is not None:
                        has_current = bool(db.execute(
                            """SELECT 1 FROM job_matches
                               WHERE profile_revision_id = %s AND preferences_hash = %s AND algorithm = %s LIMIT 1""",
                            (inputs[0], inputs[3], ALGORITHM),
                        ).fetchone())

                if inputs is not None:
                    force_full = full_rebuild or bool(cal.get("calibrated")) or not has_current
                    if force_full:
                        summary["scored"] += rebuild_all_for_inputs(None, owner_id, inputs, batch_size=500)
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
        with connect() as sync_db:
            _sync_downstream_artifacts(sync_db, owner_id)
    except Exception as exc:
        LOG.warning("Background sync failed for owner %s: %s", owner_id, exc)
    return summary


def _sync_downstream_artifacts(db, owner_id: int) -> None:
    """Keep LinkedIn 4-part audit and top Resume Studio tailored drafts synced to Career Brain."""
    try:
        from .linkedin_routes import refresh_linkedin_audit_if_stale
        refresh_linkedin_audit_if_stale(db, owner_id)
    except Exception:
        pass
    try:
        import json
        from .resume_studio_routes import _draft_from_db, tailor_draft_to_job

        inputs = current_inputs(db, owner_id)
        if not inputs:
            return
        _, facts, prefs, _ = inputs
        owner_row = db.execute("SELECT email FROM owner WHERE id = %s", (owner_id,)).fetchone()
        base_draft = _draft_from_db(db, owner_id, (owner_row or {}).get("email", ""))
        if not base_draft.get("skills"):
            return
        rows = db.execute(
            """SELECT DISTINCT ON (r.job_id) r.job_id, j.company, j.title, j.locations, j.workplace, j.description
               FROM application_dry_runs r
               JOIN jobs j ON j.id = r.job_id
               WHERE r.owner_id = %s AND r.state IN ('approved', 'needs_approval')
                 AND NOT EXISTS (
                     SELECT 1 FROM saved_documents sd
                     WHERE sd.owner_id = r.owner_id AND sd.kind = 'resume' AND sd.job_id = r.job_id
                 )
               ORDER BY r.job_id, r.updated_at DESC
               LIMIT 3""",
            (owner_id,),
        ).fetchall()
        for row in rows:
            res = tailor_draft_to_job(
                draft=base_draft,
                facts=facts,
                prefs=prefs,
                job=dict(row),
                llm_cfg=None,
            )
            payload_str = json.dumps({"template_id": "executive_devops", "draft": res["tailored_draft"]})
            db.execute(
                """INSERT INTO saved_documents (owner_id, kind, title, target_role, job_id, content, is_default)
                   VALUES (%s, 'resume', %s, %s, %s, %s, false)""",
                (owner_id, f"{row['company']} — {row['title']}"[:180], row["title"][:160], row["job_id"], payload_str),
            )
    except Exception:
        pass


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
