from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal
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
