from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .llm import complete_json, complete_text, resolve_llm_config
from .matches import current_inputs
from .models import StrictModel
from .profile_routes import load_effective_details
from .scoring import ALIASES, SKILLS, contains, phrase
from .security_routes import record_audit

router = APIRouter(prefix="/api/linkedin-studio", tags=["LinkedIn 4-Part Optimizer"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]
SectionKey = Literal["headline", "about", "experience", "skills"]
SECTION_ORDER: tuple[SectionKey, ...] = ("headline", "about", "experience", "skills")


class GenerateAuditIn(StrictModel):
    target_role: Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)] = ""
    current_headline: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    current_about: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""
    current_experience: Annotated[str, StringConstraints(strip_whitespace=True, max_length=6000)] = ""
    current_skills: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1500)] = ""


class ReviseSectionIn(StrictModel):
    section: SectionKey
    instruction: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=400)]


class ApproveSectionIn(StrictModel):
    section: SectionKey
    approved: bool = True


class RevertSectionIn(StrictModel):
    section: SectionKey
    history_index: int = Field(0, ge=0, le=30)


def _candidate_truth(db, owner_id: int) -> dict[str, Any]:
    inputs = current_inputs(db, owner_id)
    facts = inputs[1] if inputs else []
    prefs = inputs[2] if inputs else {}
    details = load_effective_details(db, owner_id, facts)
    skills = [f["value"] for f in facts if f.get("kind") == "skill" and f.get("value")]
    for raw in details.get("skills") or []:
        if isinstance(raw, str) and raw.strip() and raw.strip() not in skills:
            skills.append(raw.strip())
    bullets = [f["value"] for f in facts if f.get("kind") == "experience" and f.get("value")]
    exp_years = details.get("experience_years") or next((f["value"] for f in facts if f.get("kind") == "experience_years"), "")
    roles = list(prefs.get("target_roles") or [])
    return {
        "full_name": details.get("full_name") or next((f["value"] for f in facts if f.get("kind") == "name"), "Candidate"),
        "headline": details.get("headline") or details.get("current_role_title") or (roles[0] if roles else ""),
        "skills": skills[:24],
        "bullets": bullets[:10],
        "experience_years": str(exp_years or ""),
        "roles": roles,
        "linkedin_url": details.get("linkedin_url") or "",
    }


def _build_four_parts(
    *,
    target_role: str,
    current_profile: dict[str, str],
    truth: dict[str, Any],
    llm_cfg: dict[str, Any] | None,
) -> tuple[dict[str, Any], str]:
    role = target_role or (truth["roles"][0] if truth["roles"] else truth["headline"] or "Target Role")
    skills_str = ", ".join(truth["skills"][:16])
    model_used = "deterministic"

    proposals: dict[str, tuple[str, str]] = {}
    if llm_cfg:
        prompt = (
            f"Candidate: {truth['full_name']} ({truth['experience_years']} yrs exp). Target role: {role}.\n"
            f"Verified skills: {skills_str}\n"
            f"Verified bullets: {truth['bullets'][:6]}\n"
            f"Current LinkedIn Headline: {current_profile['headline']}\n"
            f"Current LinkedIn About: {current_profile['about'][:1200]}\n"
            f"Current LinkedIn Experience: {current_profile['experience'][:1500]}\n"
            f"Current LinkedIn Skills: {current_profile['skills']}\n\n"
            "Optimize all 4 LinkedIn sections strictly from verified resume truth (never invent employers, degrees, or numbers; use `[add: metric]` if needed). "
            "Return JSON ONLY with keys `headline`, `about`, `experience`, `skills`, each mapped to `{proposed, rationale}`.\n"
            "- headline <= 210 chars, keyword-dense for recruiter search.\n"
            "- about: 2 crisp paragraphs + core stack bullets.\n"
            "- experience: 4-6 concise impact bullets.\n"
            "- skills: comma-separated top 16 search keywords."
        )
        try:
            res, model_used = complete_json(
                prompt,
                system="LinkedIn recruiter SEO editor. Preserve truthful experience only.",
                config=llm_cfg,
                timeout=16,
            )
            for key in SECTION_ORDER:
                sec = res.get(key)
                if isinstance(sec, dict) and str(sec.get("proposed") or "").strip():
                    proposals[key] = (
                        str(sec["proposed"]).strip()[:3500],
                        str(sec.get("rationale") or "Aligned with recruiter keyword search.")[:300],
                    )
        except Exception:
            model_used = "deterministic"

    if "headline" not in proposals:
        top_skills = " | ".join(truth["skills"][:4])
        exp_badge = f" · {truth['experience_years']}+ yrs" if truth["experience_years"] else ""
        proposals["headline"] = (
            f"{role}{exp_badge}" + (f" | {top_skills}" if top_skills else ""),
            "Leads with exact target title + recruiter search keywords from your verified skills.",
        )
    if "about" not in proposals:
        bullet_lines = "\n".join(f"• {b}" for b in truth["bullets"][:3]) or "• Shipping resilient production systems."
        proposals["about"] = (
            (
                f"{role} focused on building reliable, observable systems using {', '.join(truth['skills'][:6]) or role}.\n\n"
                f"Selected highlights:\n{bullet_lines}\n\n"
                f"Core toolkit: {', '.join(truth['skills'][:12]) or role}."
            ),
            "Opens with clear role positioning, proof bullets, and scannable keyword density.",
        )
    if "experience" not in proposals:
        exp_bullets = "\n".join(f"• {b}" for b in truth["bullets"][:5]) or f"• Owned end-to-end delivery across {', '.join(truth['skills'][:4]) or role} [add: metric]."
        proposals["experience"] = (
            exp_bullets,
            "Reorders your verified impact bullets to put target-role stack skills first.",
        )
    if "skills" not in proposals:
        proposals["skills"] = (
            ", ".join(truth["skills"][:16]) or current_profile.get("skills", ""),
            "Ranks verified skills by recruiter search signal for your target roles.",
        )

    sections = {
        key: {
            "current": current_profile.get(key, ""),
            "proposed": proposals[key][0],
            "rationale": proposals[key][1],
            "approved": False,
            "history": [],
        }
        for key in SECTION_ORDER
    }
    return sections, model_used


def refresh_linkedin_audit_if_stale(db, owner_id: int) -> bool:
    """Keep LinkedIn 4-Part Audit synced with the latest verified Career Brain / profile revision."""
    rev_row = db.execute(
        "SELECT created_at FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
        (owner_id,),
    ).fetchone()
    if not rev_row:
        return False
    audit_row = db.execute(
        "SELECT updated_at FROM linkedin_profile_audits WHERE owner_id = %s ORDER BY updated_at DESC LIMIT 1",
        (owner_id,),
    ).fetchone()
    if audit_row and audit_row["updated_at"] >= rev_row["created_at"]:
        return False

    truth = _candidate_truth(db, owner_id)
    if not truth["skills"] and not truth["bullets"]:
        return False
    target_role = truth["roles"][0] if truth["roles"] else (truth["headline"] or "Engineering Role")
    current_profile = {
        "headline": truth["headline"],
        "about": "",
        "experience": "\n".join(truth["bullets"][:5]),
        "skills": ", ".join(truth["skills"][:16]),
    }
    sections, _ = _build_four_parts(
        target_role=target_role,
        current_profile=current_profile,
        truth=truth,
        llm_cfg=None,
    )
    db.execute(
        """INSERT INTO linkedin_profile_audits (owner_id, target_role, current_profile, sections)
           VALUES (%s, %s, %s, %s)""",
        (owner_id, target_role, Jsonb(current_profile), Jsonb(sections)),
    )
    return True


@router.get("")
def get_linkedin_studio(owner: Owner):
    with connect() as db:
        truth = _candidate_truth(db, owner)
        audit = db.execute(
            """SELECT id, target_role, current_profile, sections, created_at, updated_at
               FROM linkedin_profile_audits
               WHERE owner_id = %s
               ORDER BY updated_at DESC
               LIMIT 1""",
            (owner,),
        ).fetchone()
    return {
        "audit": audit,
        "defaults": {
            "target_role": truth["roles"][0] if truth["roles"] else truth["headline"],
            "current_headline": truth["headline"],
            "current_experience": "\n".join(truth["bullets"][:5]),
            "current_skills": ", ".join(truth["skills"][:16]),
            "linkedin_url": truth["linkedin_url"],
        },
    }


@router.post("/generate", dependencies=MUTATION, status_code=201)
def generate_linkedin_audit(owner: Owner, data: GenerateAuditIn, request: Request):
    with connect() as db:
        truth = _candidate_truth(db, owner)
        llm_cfg = resolve_llm_config(db, owner)
        current_profile = {
            "headline": data.current_headline or truth["headline"],
            "about": data.current_about,
            "experience": data.current_experience or "\n".join(truth["bullets"][:5]),
            "skills": data.current_skills or ", ".join(truth["skills"][:16]),
        }
        target_role = data.target_role or (truth["roles"][0] if truth["roles"] else truth["headline"] or "Target Role")
        sections, model_used = _build_four_parts(
            target_role=target_role,
            current_profile=current_profile,
            truth=truth,
            llm_cfg=llm_cfg,
        )
        row = db.execute(
            """INSERT INTO linkedin_profile_audits (owner_id, target_role, current_profile, sections)
               VALUES (%s, %s, %s, %s)
               RETURNING id, target_role, current_profile, sections, created_at, updated_at""",
            (owner, target_role, Jsonb(current_profile), Jsonb(sections)),
        ).fetchone()
        record_audit(db, owner, "linkedin.audit_generated", details={"target_role": target_role, "model": model_used}, request=request)
    return {"audit": row, "model_used": model_used}


@router.post("/{audit_id}/revise", dependencies=MUTATION)
def revise_linkedin_section(owner: Owner, audit_id: UUID, data: ReviseSectionIn):
    with connect() as db:
        row = db.execute(
            """SELECT id, target_role, current_profile, sections
               FROM linkedin_profile_audits
               WHERE id = %s AND owner_id = %s FOR UPDATE""",
            (audit_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "LinkedIn optimization not found")
        sections = dict(row["sections"] or {})
        sec = dict(sections.get(data.section) or {})
        if not sec:
            raise HTTPException(404, "Section not found")

        truth = _candidate_truth(db, owner)
        llm_cfg = resolve_llm_config(db, owner)
        prev_text = sec.get("proposed", "")
        history = list(sec.get("history") or [])
        history.insert(0, {"text": prev_text, "saved_at": datetime.now(timezone.utc).isoformat(), "note": f"Before: {data.instruction[:80]}"})
        sec["history"] = history[:15]

        revised = ""
        model_used = "deterministic"
        if llm_cfg:
            prompt = (
                f"Section: {data.section}\nTarget role: {row['target_role']}\n"
                f"Previous draft:\n{prev_text}\n\n"
                f"User revision instruction: {data.instruction}\n"
                f"Verified skills: {', '.join(truth['skills'][:16])}\n"
                "Rewrite ONLY this LinkedIn section following the instruction while strictly preserving verified facts. Return plain text only."
            )
            try:
                revised, model_used = complete_text(
                    prompt,
                    system="You refine LinkedIn profile sections concisely from verified resume truth.",
                    config=llm_cfg,
                    timeout=14,
                )
            except Exception:
                revised = ""

        if not revised:
            low = data.instruction.lower()
            if "short" in low or "concise" in low:
                revised = prev_text[:180].rsplit(" ", 1)[0] if len(prev_text) > 180 else prev_text
            elif data.section == "headline":
                revised = f"{row['target_role']} | {data.instruction.strip(' .')} | {' | '.join(truth['skills'][:3])}"[:215]
            else:
                revised = f"{prev_text}\n• Focus note: {data.instruction.strip()}"

        sec["proposed"] = revised.strip()[:3500]
        sec["rationale"] = f"Revised per request: {data.instruction[:140]}"
        sec["approved"] = False
        sections[data.section] = sec

        updated = db.execute(
            """UPDATE linkedin_profile_audits
               SET sections = %s, updated_at = now()
               WHERE id = %s
               RETURNING id, target_role, current_profile, sections, created_at, updated_at""",
            (Jsonb(sections), audit_id),
        ).fetchone()
    return {"audit": updated, "model_used": model_used}


@router.post("/{audit_id}/approve", dependencies=MUTATION)
def approve_linkedin_section(owner: Owner, audit_id: UUID, data: ApproveSectionIn):
    with connect() as db:
        row = db.execute(
            "SELECT id, sections FROM linkedin_profile_audits WHERE id = %s AND owner_id = %s FOR UPDATE",
            (audit_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "LinkedIn optimization not found")
        sections = dict(row["sections"] or {})
        sec = dict(sections.get(data.section) or {})
        if not sec:
            raise HTTPException(404, "Section not found")
        sec["approved"] = data.approved
        sections[data.section] = sec
        updated = db.execute(
            """UPDATE linkedin_profile_audits
               SET sections = %s, updated_at = now()
               WHERE id = %s
               RETURNING id, target_role, current_profile, sections, created_at, updated_at""",
            (Jsonb(sections), audit_id),
        ).fetchone()
    return {"audit": updated}


def build_resdex_report(db, owner_id: int) -> dict[str, Any]:
    """Compute Naukri / Resdex recruiter-search visibility, live market skill taxonomy demand, and copy-ready optimization assets."""
    inputs = current_inputs(db, owner_id)
    facts = inputs[1] if inputs else []
    prefs = inputs[2] if inputs else {}
    details = load_effective_details(db, owner_id, facts)

    approved_map: dict[str, str] = {}
    for fact in facts:
        if fact.get("kind") == "skill" and fact.get("value"):
            for part in str(fact["value"]).split(","):
                k = phrase(part)
                if k:
                    approved_map.setdefault(k, part.strip())
    for raw in details.get("skills") or []:
        if isinstance(raw, str) and raw.strip():
            k = phrase(raw)
            if k:
                approved_map.setdefault(k, raw.strip())

    catalog = {phrase(s): s for s in SKILLS}
    catalog.update(approved_map)

    if inputs:
        revision, _, _, digest = inputs
        job_rows = db.execute(
            """SELECT j.title, j.description, j.locations
               FROM job_matches m
               JOIN jobs j ON j.id = m.job_id
               WHERE m.profile_revision_id = %s AND m.preferences_hash = %s
                 AND (j.locations::text ILIKE '%%India%%'
                      OR j.locations::text ILIKE '%%Chennai%%'
                      OR j.locations::text ILIKE '%%Bengaluru%%'
                      OR j.locations::text ILIKE '%%Bangalore%%'
                      OR j.workplace = 'remote')
               ORDER BY COALESCE(m.score, 0) DESC, j.last_seen_at DESC
               LIMIT 75""",
            (revision, digest),
        ).fetchall()
    else:
        job_rows = []

    if not job_rows:
        job_rows = db.execute(
            """SELECT j.title, j.description, j.locations
               FROM jobs j
               WHERE j.locations::text ILIKE '%%India%%'
                  OR j.locations::text ILIKE '%%Chennai%%'
                  OR j.locations::text ILIKE '%%Bengaluru%%'
                  OR j.locations::text ILIKE '%%Bangalore%%'
                  OR j.workplace = 'remote'
               ORDER BY j.last_seen_at DESC
               LIMIT 75"""
        ).fetchall()

    demand_counts: dict[str, int] = {}
    for jr in job_rows:
        corpus = phrase(f"{jr.get('title') or ''} {str(jr.get('description') or '')[:4000]}")
        matched_in_job: set[str] = set()
        for key in catalog:
            if contains(corpus, key) or any(target == key and contains(corpus, alias) for alias, target in ALIASES.items()):
                matched_in_job.add(key)
        for k in matched_in_job:
            demand_counts[k] = demand_counts.get(k, 0) + 1

    ranked_market = sorted(
        demand_counts.items(),
        key=lambda item: (-item[1], catalog.get(item[0], item[0])),
    )
    market_skills = [
        {
            "key": k,
            "skill": catalog.get(k, k),
            "jobs_count": cnt,
            "in_profile": k in approved_map,
        }
        for k, cnt in ranked_market[:32]
    ]

    top_verified_ordered = [
        item["skill"] for item in market_skills if item["in_profile"]
    ]
    for s in approved_map.values():
        if s not in top_verified_ordered:
            top_verified_ordered.append(s)
    key_skills_30 = top_verified_ordered[:30]
    high_call_gaps = [item for item in market_skills if not item["in_profile"] and item["jobs_count"] >= 2][:10]

    notice_days = prefs.get("notice_days")
    if notice_days is not None and int(notice_days) == 0:
        notice_pts, notice_label = 25, "Immediate Joiner (0 days)"
    elif notice_days is not None and int(notice_days) <= 15:
        notice_pts, notice_label = 22, f"{notice_days} days notice"
    elif notice_days is not None and int(notice_days) <= 30:
        notice_pts, notice_label = 18, f"{notice_days} days notice"
    else:
        notice_pts, notice_label = 10, f"{notice_days} days" if notice_days is not None else "Not set in Settings"

    top_market_keys = {item["key"] for item in market_skills[:18]}
    covered_top = len(top_market_keys & approved_map.keys())
    skill_pts = min(25, round((covered_top / max(1, len(top_market_keys))) * 25)) if market_skills else min(25, len(approved_map) * 2)

    exp_years = details.get("experience_years") or next((f["value"] for f in facts if f.get("kind") == "experience_years"), "")
    roles = list(prefs.get("target_roles") or [])
    primary_role = (details.get("headline") or (roles[0] if roles else "DevOps & SRE Engineer")).strip()
    top_stack = ", ".join(key_skills_30[:7])
    loc_tag = "Chennai / BLR Hybrid"
    notice_tag = "Immediate Joiner" if (notice_days is not None and int(notice_days) <= 7) else (f"{notice_days}d Notice" if notice_days is not None else "India")
    exp_tag = f"{exp_years} Yrs" if exp_years else ""
    headline_parts = [p for p in [primary_role, exp_tag, top_stack, f"{notice_tag} | {loc_tag}"] if p]
    resdex_headline = " | ".join(headline_parts)[:250]

    headline_pts = 20 if (primary_role and len(key_skills_30) >= 6 and exp_tag) else 14 if primary_role else 8

    fresh_row = db.execute(
        """SELECT GREATEST(
               COALESCE((SELECT max(updated_at) FROM profile_details WHERE owner_id = %s), '1970-01-01'::timestamptz),
               COALESCE((SELECT max(uploaded_at) FROM resume_uploads WHERE owner_id = %s), '1970-01-01'::timestamptz),
               COALESCE((SELECT max(created_at) FROM profile_revisions WHERE owner_id = %s), '1970-01-01'::timestamptz)
           ) AS last_touch""",
        (owner_id, owner_id, owner_id),
    ).fetchone()
    age_days = 99
    last_touch_iso = None
    if fresh_row and fresh_row["last_touch"] and fresh_row["last_touch"].year > 1980:
        last_touch_iso = fresh_row["last_touch"].isoformat()
        age_days = max(0, (datetime.now(timezone.utc) - fresh_row["last_touch"]).days)
    freshness_pts = 15 if age_days <= 2 else 11 if age_days <= 7 else 7 if age_days <= 14 else 3

    links_ready = sum(1 for k in ("linkedin_url", "github_url", "portfolio_url") if (details.get(k) or "").strip())
    loc_ready = bool((details.get("location") or "").strip())
    links_pts = min(15, links_ready * 4 + (3 if loc_ready else 0))

    total_score = min(100, notice_pts + skill_pts + headline_pts + freshness_pts + links_pts)

    role_kw = quote((roles[0] if roles else "DevOps Engineer").replace("/", " "))
    naukri_slug = "-".join((roles[0] if roles else "devops-sre-engineer").lower().split())[:48]
    boolean_preview = (
        '("AWS" OR "Amazon Web Services") AND ("Terraform" OR "IaC") AND '
        '("Kubernetes" OR "EKS" OR "Docker") AND ("DevOps" OR "SRE")'
    )

    return {
        "score": total_score,
        "sampled_jobs": len(job_rows),
        "dimensions": [
            {"id": "notice", "label": "Notice Period Filter", "score": notice_pts, "max": 25, "detail": notice_label},
            {"id": "skills", "label": "Exact Key-Skill Density", "score": skill_pts, "max": 25, "detail": f"{len(key_skills_30)}/30 tags · {covered_top}/{len(top_market_keys) or 1} top JD terms"},
            {"id": "headline", "label": "Resdex Search Headline", "score": headline_pts, "max": 20, "detail": f"{len(resdex_headline)}/250 chars optimized"},
            {"id": "freshness", "label": "Profile Freshness Boost", "score": freshness_pts, "max": 15, "detail": f"Updated {age_days}d ago (Naukri prefers ≤2d)" if last_touch_iso else "Touch freshness to surface higher"},
            {"id": "links", "label": "Location & Links Clarity", "score": links_pts, "max": 15, "detail": f"{links_ready}/3 verified links · {details.get('location') or 'Location missing'}"},
        ],
        "resdex_headline": resdex_headline,
        "key_skills_30": key_skills_30,
        "key_skills_csv": ", ".join(key_skills_30),
        "market_demand": market_skills[:20],
        "high_call_gaps": high_call_gaps,
        "boolean_query": boolean_preview,
        "fresh_search_links": [
            {"label": "Naukri Chennai (Past 24h)", "url": f"https://www.naukri.com/{naukri_slug}-jobs-in-chennai?jobAge=1"},
            {"label": "Naukri Bengaluru Hybrid (Past 3d)", "url": f"https://www.naukri.com/{naukri_slug}-jobs-in-bengaluru?jobAge=3&wfhType=2"},
            {"label": "LinkedIn Chennai (Past 24h)", "url": f"https://www.linkedin.com/jobs/search/?keywords={role_kw}&location=Chennai&f_TPR=r86400"},
            {"label": "LinkedIn BLR Hybrid (Past 24h)", "url": f"https://www.linkedin.com/jobs/search/?keywords={role_kw}&location=Bengaluru&f_WT=3&f_TPR=r86400"},
        ],
        "last_touch_at": last_touch_iso,
    }


@router.get("/resdex")
def read_resdex_optimizer(owner: Owner):
    with connect() as db:
        return build_resdex_report(db, owner)


@router.post("/resdex/touch-freshness", dependencies=MUTATION)
def touch_resdex_freshness(owner: Owner, request: Request):
    with connect() as db:
        det = load_effective_details(db, owner)
        db.execute(
            """INSERT INTO profile_details (
                   owner_id, full_name, phone_country_code, phone_number, email,
                   linkedin_url, github_url, portfolio_url, headline,
                   current_role_title, current_company, experience_level,
                   experience_years, experience_months, college, work_history,
                   education_entries, skills, updated_at
               ) VALUES (
                   %s, %s, %s, %s, %s,
                   %s, %s, %s, %s,
                   %s, %s, %s,
                   %s, %s, %s, %s,
                   %s, %s, now()
               )
               ON CONFLICT (owner_id) DO UPDATE SET
                   full_name = COALESCE(NULLIF(profile_details.full_name, ''), excluded.full_name),
                   email = COALESCE(NULLIF(profile_details.email, ''), excluded.email),
                   headline = COALESCE(NULLIF(profile_details.headline, ''), excluded.headline),
                   experience_years = COALESCE(profile_details.experience_years, excluded.experience_years),
                   linkedin_url = COALESCE(NULLIF(profile_details.linkedin_url, ''), excluded.linkedin_url),
                   github_url = COALESCE(NULLIF(profile_details.github_url, ''), excluded.github_url),
                   portfolio_url = COALESCE(NULLIF(profile_details.portfolio_url, ''), excluded.portfolio_url),
                   skills = CASE WHEN jsonb_array_length(profile_details.skills) = 0 THEN excluded.skills ELSE profile_details.skills END,
                   updated_at = now()""",
            (
                owner,
                det.get("full_name") or "",
                det.get("phone_country_code") or "+91",
                det.get("phone_number") or "",
                det.get("email") or "",
                det.get("linkedin_url") or "",
                det.get("github_url") or "",
                det.get("portfolio_url") or "",
                det.get("headline") or "",
                det.get("current_role_title") or "",
                det.get("current_company") or "",
                det.get("experience_level") or "",
                det.get("experience_years"),
                det.get("experience_months"),
                det.get("college") or "",
                Jsonb(det.get("work_history") or []),
                Jsonb(det.get("education_entries") or []),
                Jsonb(det.get("skills") or []),
            ),
        )
        record_audit(db, owner, "resdex_freshness_boost", request=request)
        return build_resdex_report(db, owner)


@router.post("/{audit_id}/revert", dependencies=MUTATION)
def revert_linkedin_section(owner: Owner, audit_id: UUID, data: RevertSectionIn):
    with connect() as db:
        row = db.execute(
            "SELECT id, sections FROM linkedin_profile_audits WHERE id = %s AND owner_id = %s FOR UPDATE",
            (audit_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "LinkedIn optimization not found")
        sections = dict(row["sections"] or {})
        sec = dict(sections.get(data.section) or {})
        history = list(sec.get("history") or [])
        if not sec or data.history_index >= len(history):
            raise HTTPException(404, "Snapshot version not found")
        chosen = history[data.history_index]
        current_text = sec.get("proposed", "")
        new_history = history[:data.history_index] + history[data.history_index + 1:]
        new_history.insert(0, {"text": current_text, "saved_at": datetime.now(timezone.utc).isoformat(), "note": "Before revert"})
        sec["proposed"] = chosen["text"]
        sec["history"] = new_history[:15]
        sec["approved"] = False
        sec["rationale"] = f"Reverted to snapshot ({chosen.get('note', 'previous version')})."
        sections[data.section] = sec
        updated = db.execute(
            """UPDATE linkedin_profile_audits
               SET sections = %s, updated_at = now()
               WHERE id = %s
               RETURNING id, target_role, current_profile, sections, created_at, updated_at""",
            (Jsonb(sections), audit_id),
        ).fetchone()
    return {"audit": updated}


def build_resdex_report(db, owner_id: int) -> dict[str, Any]:
    """Compute Naukri / Resdex recruiter-search visibility, live market skill taxonomy demand, and copy-ready optimization assets."""
    inputs = current_inputs(db, owner_id)
    facts = inputs[1] if inputs else []
    prefs = inputs[2] if inputs else {}
    details = load_effective_details(db, owner_id, facts)

    approved_map: dict[str, str] = {}
    for fact in facts:
        if fact.get("kind") == "skill" and fact.get("value"):
            for part in str(fact["value"]).split(","):
                k = phrase(part)
                if k:
                    approved_map.setdefault(k, part.strip())
    for raw in details.get("skills") or []:
        if isinstance(raw, str) and raw.strip():
            k = phrase(raw)
            if k:
                approved_map.setdefault(k, raw.strip())

    catalog = {phrase(s): s for s in SKILLS}
    catalog.update(approved_map)

    if inputs:
        revision, _, _, digest = inputs
        job_rows = db.execute(
            """SELECT j.title, j.description, j.locations
               FROM job_matches m
               JOIN jobs j ON j.id = m.job_id
               WHERE m.profile_revision_id = %s AND m.preferences_hash = %s
                 AND (j.locations::text ILIKE '%%India%%'
                      OR j.locations::text ILIKE '%%Chennai%%'
                      OR j.locations::text ILIKE '%%Bengaluru%%'
                      OR j.locations::text ILIKE '%%Bangalore%%'
                      OR j.workplace = 'remote')
               ORDER BY COALESCE(m.score, 0) DESC, j.last_seen_at DESC
               LIMIT 75""",
            (revision, digest),
        ).fetchall()
    else:
        job_rows = []

    if not job_rows:
        job_rows = db.execute(
            """SELECT j.title, j.description, j.locations
               FROM jobs j
               WHERE j.locations::text ILIKE '%%India%%'
                  OR j.locations::text ILIKE '%%Chennai%%'
                  OR j.locations::text ILIKE '%%Bengaluru%%'
                  OR j.locations::text ILIKE '%%Bangalore%%'
                  OR j.workplace = 'remote'
               ORDER BY j.last_seen_at DESC
               LIMIT 75"""
        ).fetchall()

    demand_counts: dict[str, int] = {}
    for jr in job_rows:
        corpus = phrase(f"{jr.get('title') or ''} {str(jr.get('description') or '')[:4000]}")
        matched_in_job: set[str] = set()
        for key in catalog:
            if contains(corpus, key) or any(target == key and contains(corpus, alias) for alias, target in ALIASES.items()):
                matched_in_job.add(key)
        for k in matched_in_job:
            demand_counts[k] = demand_counts.get(k, 0) + 1

    ranked_market = sorted(
        demand_counts.items(),
        key=lambda item: (-item[1], catalog.get(item[0], item[0])),
    )
    market_skills = [
        {
            "key": k,
            "skill": catalog.get(k, k),
            "jobs_count": cnt,
            "in_profile": k in approved_map,
        }
        for k, cnt in ranked_market[:32]
    ]

    top_verified_ordered = [
        item["skill"] for item in market_skills if item["in_profile"]
    ]
    for s in approved_map.values():
        if s not in top_verified_ordered:
            top_verified_ordered.append(s)
    key_skills_30 = top_verified_ordered[:30]
    high_call_gaps = [item for item in market_skills if not item["in_profile"] and item["jobs_count"] >= 2][:10]

    notice_days = prefs.get("notice_days")
    if notice_days is not None and int(notice_days) == 0:
        notice_pts, notice_label = 25, "Immediate Joiner (0 days)"
    elif notice_days is not None and int(notice_days) <= 15:
        notice_pts, notice_label = 22, f"{notice_days} days notice"
    elif notice_days is not None and int(notice_days) <= 30:
        notice_pts, notice_label = 18, f"{notice_days} days notice"
    else:
        notice_pts, notice_label = 10, f"{notice_days} days" if notice_days is not None else "Not set in Settings"

    top_market_keys = {item["key"] for item in market_skills[:18]}
    covered_top = len(top_market_keys & approved_map.keys())
    skill_pts = min(25, round((covered_top / max(1, len(top_market_keys))) * 25)) if market_skills else min(25, len(approved_map) * 2)

    exp_years = details.get("experience_years") or next((f["value"] for f in facts if f.get("kind") == "experience_years"), "")
    roles = list(prefs.get("target_roles") or [])
    primary_role = (details.get("headline") or (roles[0] if roles else "DevOps & SRE Engineer")).strip()
    top_stack = ", ".join(key_skills_30[:7])
    loc_tag = "Chennai / BLR Hybrid"
    notice_tag = "Immediate Joiner" if (notice_days is not None and int(notice_days) <= 7) else (f"{notice_days}d Notice" if notice_days is not None else "India")
    exp_tag = f"{exp_years} Yrs" if exp_years else ""
    headline_parts = [p for p in [primary_role, exp_tag, top_stack, f"{notice_tag} | {loc_tag}"] if p]
    resdex_headline = " | ".join(headline_parts)[:250]

    headline_pts = 20 if (primary_role and len(key_skills_30) >= 6 and exp_tag) else 14 if primary_role else 8

    fresh_row = db.execute(
        """SELECT GREATEST(
               COALESCE((SELECT max(updated_at) FROM profile_details WHERE owner_id = %s), '1970-01-01'::timestamptz),
               COALESCE((SELECT max(uploaded_at) FROM resume_uploads WHERE owner_id = %s), '1970-01-01'::timestamptz),
               COALESCE((SELECT max(created_at) FROM profile_revisions WHERE owner_id = %s), '1970-01-01'::timestamptz)
           ) AS last_touch""",
        (owner_id, owner_id, owner_id),
    ).fetchone()
    age_days = 99
    last_touch_iso = None
    if fresh_row and fresh_row["last_touch"] and fresh_row["last_touch"].year > 1980:
        last_touch_iso = fresh_row["last_touch"].isoformat()
        age_days = max(0, (datetime.now(timezone.utc) - fresh_row["last_touch"]).days)
    freshness_pts = 15 if age_days <= 2 else 11 if age_days <= 7 else 7 if age_days <= 14 else 3

    links_ready = sum(1 for k in ("linkedin_url", "github_url", "portfolio_url") if (details.get(k) or "").strip())
    loc_ready = bool((details.get("location") or "").strip())
    links_pts = min(15, links_ready * 4 + (3 if loc_ready else 0))

    total_score = min(100, notice_pts + skill_pts + headline_pts + freshness_pts + links_pts)

    role_kw = quote((roles[0] if roles else "DevOps Engineer").replace("/", " "))
    naukri_slug = "-".join((roles[0] if roles else "devops-sre-engineer").lower().split())[:48]
    boolean_preview = (
        '("AWS" OR "Amazon Web Services") AND ("Terraform" OR "IaC") AND '
        '("Kubernetes" OR "EKS" OR "Docker") AND ("DevOps" OR "SRE")'
    )

    return {
        "score": total_score,
        "sampled_jobs": len(job_rows),
        "dimensions": [
            {"id": "notice", "label": "Notice Period Filter", "score": notice_pts, "max": 25, "detail": notice_label},
            {"id": "skills", "label": "Exact Key-Skill Density", "score": skill_pts, "max": 25, "detail": f"{len(key_skills_30)}/30 tags · {covered_top}/{len(top_market_keys) or 1} top JD terms"},
            {"id": "headline", "label": "Resdex Search Headline", "score": headline_pts, "max": 20, "detail": f"{len(resdex_headline)}/250 chars optimized"},
            {"id": "freshness", "label": "Profile Freshness Boost", "score": freshness_pts, "max": 15, "detail": f"Updated {age_days}d ago (Naukri prefers ≤2d)" if last_touch_iso else "Touch freshness to surface higher"},
            {"id": "links", "label": "Location & Links Clarity", "score": links_pts, "max": 15, "detail": f"{links_ready}/3 verified links · {details.get('location') or 'Location missing'}"},
        ],
        "resdex_headline": resdex_headline,
        "key_skills_30": key_skills_30,
        "key_skills_csv": ", ".join(key_skills_30),
        "market_demand": market_skills[:20],
        "high_call_gaps": high_call_gaps,
        "boolean_query": boolean_preview,
        "fresh_search_links": [
            {"label": "Naukri Chennai (Past 24h)", "url": f"https://www.naukri.com/{naukri_slug}-jobs-in-chennai?jobAge=1"},
            {"label": "Naukri Bengaluru Hybrid (Past 3d)", "url": f"https://www.naukri.com/{naukri_slug}-jobs-in-bengaluru?jobAge=3&wfhType=2"},
            {"label": "LinkedIn Chennai (Past 24h)", "url": f"https://www.linkedin.com/jobs/search/?keywords={role_kw}&location=Chennai&f_TPR=r86400"},
            {"label": "LinkedIn BLR Hybrid (Past 24h)", "url": f"https://www.linkedin.com/jobs/search/?keywords={role_kw}&location=Bengaluru&f_WT=3&f_TPR=r86400"},
        ],
        "last_touch_at": last_touch_iso,
    }


@router.get("/resdex")
def read_resdex_optimizer(owner: Owner):
    with connect() as db:
        return build_resdex_report(db, owner)


@router.post("/resdex/touch-freshness", dependencies=MUTATION)
def touch_resdex_freshness(owner: Owner, request: Request):
    with connect() as db:
        det = load_effective_details(db, owner)
        db.execute(
            """INSERT INTO profile_details (
                   owner_id, full_name, phone_country_code, phone_number, email,
                   linkedin_url, github_url, portfolio_url, headline,
                   current_role_title, current_company, experience_level,
                   experience_years, experience_months, college, work_history,
                   education_entries, skills, updated_at
               ) VALUES (
                   %s, %s, %s, %s, %s,
                   %s, %s, %s, %s,
                   %s, %s, %s,
                   %s, %s, %s, %s,
                   %s, %s, now()
               )
               ON CONFLICT (owner_id) DO UPDATE SET
                   full_name = COALESCE(NULLIF(profile_details.full_name, ''), excluded.full_name),
                   email = COALESCE(NULLIF(profile_details.email, ''), excluded.email),
                   headline = COALESCE(NULLIF(profile_details.headline, ''), excluded.headline),
                   experience_years = COALESCE(profile_details.experience_years, excluded.experience_years),
                   linkedin_url = COALESCE(NULLIF(profile_details.linkedin_url, ''), excluded.linkedin_url),
                   github_url = COALESCE(NULLIF(profile_details.github_url, ''), excluded.github_url),
                   portfolio_url = COALESCE(NULLIF(profile_details.portfolio_url, ''), excluded.portfolio_url),
                   skills = CASE WHEN jsonb_array_length(profile_details.skills) = 0 THEN excluded.skills ELSE profile_details.skills END,
                   updated_at = now()""",
            (
                owner,
                det.get("full_name") or "",
                det.get("phone_country_code") or "+91",
                det.get("phone_number") or "",
                det.get("email") or "",
                det.get("linkedin_url") or "",
                det.get("github_url") or "",
                det.get("portfolio_url") or "",
                det.get("headline") or "",
                det.get("current_role_title") or "",
                det.get("current_company") or "",
                det.get("experience_level") or "",
                det.get("experience_years"),
                det.get("experience_months"),
                det.get("college") or "",
                Jsonb(det.get("work_history") or []),
                Jsonb(det.get("education_entries") or []),
                Jsonb(det.get("skills") or []),
            ),
        )
        record_audit(db, owner, "resdex_freshness_boost", request=request)
        return build_resdex_report(db, owner)
