import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import Field, StringConstraints
from psycopg.types.json import Jsonb

from .auth import require_owner, require_same_origin
from .db import connect
from .matches import current_inputs, rebuild
from .models import Preferences, StrictModel
from .routes_store import rebuild_routes
from .scoring import score_job, tokens

router = APIRouter(prefix="/api", tags=["Profile & Résumé"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]
JobId = Annotated[int, Path(ge=1, le=2**63 - 1)]

ROLE_LINE = re.compile(
    r"\b(?:aws|azure|gcp|cloud|devops|devsecops|site reliability|sre|platform|infrastructure|systems|linux|kubernetes|network|security|backend|full[- ]?stack|software)\s+"
    r"(?:&?\s*(?:cloud|devops|platform|infrastructure|systems|reliability)\s+)?(?:engineer|architect|administrator|specialist|lead)\b",
    re.IGNORECASE,
)


class RoleSyncInput(StrictModel):
    roles: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]] = Field(
        default_factory=list, max_length=25
    )


def infer_roles_from_facts(facts: list[dict]) -> list[str]:
    found = []
    seen = set()
    for fact in facts:
        if fact.get("kind") not in {"experience", "education"}:
            continue
        for match in ROLE_LINE.finditer(fact.get("value", "")):
            title = " ".join(match[0].split())
            key = title.casefold()
            if key not in seen:
                seen.add(key)
                found.append(title)
    return found[:12]


@router.get("/jobs/{job_id}/tailor-resume")
def tailor_resume_for_job(owner: Owner, job_id: JobId):
    with connect() as db:
        inputs = current_inputs(db, owner)
        if not inputs:
            raise HTTPException(409, "Approve your profile before tailoring a résumé.")
        job = db.execute(
            "SELECT id, company, title, locations, workplace, description, apply_url FROM matchable_jobs WHERE id = %s",
            (job_id,),
        ).fetchone()
        if not job:
            raise HTTPException(404, "This listing is no longer active.")

    _, facts, prefs, _ = inputs
    result = score_job(facts, prefs, job)
    skills_evidence = result["components"]["skills"]["evidence"]
    matched_skills = skills_evidence["matched_approved"]
    missing_skills = skills_evidence["mentioned_without_approval"]

    job_terms = set(tokens(job["title"] + " " + job["description"]))
    matched_lower = {s.casefold() for s in matched_skills}

    experience_items = []
    for fact in facts:
        if fact["kind"] != "experience":
            continue
        text = fact["value"]
        bullet_terms = set(tokens(text))
        overlap = sorted(
            [s for s in matched_skills if s.casefold() in text.casefold()]
            + [t for t in (bullet_terms & job_terms) if len(t) > 3]
        )
        dedup_overlap = list(dict.fromkeys(overlap))[:6]
        experience_items.append({
            "text": text,
            "relevance": len(dedup_overlap),
            "matched_terms": dedup_overlap,
        })
    experience_items.sort(key=lambda item: item["relevance"], reverse=True)

    all_skills = [f["value"] for f in facts if f["kind"] == "skill"]
    prioritized_skills = sorted(all_skills, key=lambda s: s.casefold() not in matched_lower)

    name = next((f["value"] for f in facts if f["kind"] == "name"), "Candidate")
    email = next((f["value"] for f in facts if f["kind"] == "email"), "")
    phone = next((f["value"] for f in facts if f["kind"] == "phone"), "")
    links = [f["value"] for f in facts if f["kind"] == "link"]
    years = next((f["value"] for f in facts if f["kind"] == "experience_years"), None)
    education = [f["value"] for f in facts if f["kind"] == "education"]

    years_text = f"{years}+ years of experience" if years else "hands-on experience"
    top_skills_text = ", ".join(matched_skills[:6]) if matched_skills else ", ".join(prioritized_skills[:6])
    summary_pitch = (
        f"Targeting {job['title']} at {job['company']} with {years_text}"
        + (f" across {top_skills_text}." if top_skills_text else ".")
    )

    lines = [f"# {name}"]
    contact = [item for item in (email, phone, *links) if item]
    if contact:
        lines.append(" | ".join(contact))
    lines.extend(["", f"## Target Role: {job['title']} — {job['company']}", summary_pitch])
    if prioritized_skills:
        lines.extend(["", "## Prioritized Skills", ", ".join(prioritized_skills)])
    if experience_items:
        lines.extend(["", "## Relevant Experience"])
        lines.extend(f"- {item['text']}" for item in experience_items[:12])
    if education:
        lines.extend(["", "## Education"])
        lines.extend(f"- {edu}" for edu in education)

    return {
        "job_id": job["id"],
        "company": job["company"],
        "title": job["title"],
        "score": result["score"],
        "coverage": result["coverage"],
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "ranked_experience": experience_items[:12],
        "prioritized_skills": prioritized_skills,
        "summary_pitch": summary_pitch,
        "markdown": "\n".join(lines),
    }


@router.get("/profile/suggestions")
def profile_suggestions(owner: Owner):
    with connect() as db:
        inputs = current_inputs(db, owner)
        if not inputs:
            return {"suggested_roles": [], "current_roles": [], "skill_count": 0}
        _, facts, prefs, _ = inputs
    inferred = infer_roles_from_facts(facts)
    current = prefs.get("target_roles", [])
    current_lower = {r.casefold() for r in current}
    new_suggestions = [role for role in inferred if role.casefold() not in current_lower]
    return {
        "suggested_roles": new_suggestions,
        "all_inferred_roles": inferred,
        "current_roles": current,
        "skill_count": sum(1 for f in facts if f["kind"] == "skill"),
    }


@router.post("/profile/sync-preferences", dependencies=MUTATION)
def sync_profile_to_preferences(owner: Owner, data: RoleSyncInput):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
        prefs = Preferences.model_validate(row["settings"] if row else {})
        existing = list(prefs.target_roles)
        seen = {r.casefold() for r in existing}
        for role in data.roles:
            if role.casefold() not in seen and len(existing) < 25:
                seen.add(role.casefold())
                existing.append(role)
        updated = prefs.model_copy(update={"target_roles": existing})
        db.execute(
            """INSERT INTO preferences (owner_id, settings) VALUES (%s, %s)
               ON CONFLICT (owner_id) DO UPDATE SET settings = excluded.settings, updated_at = now()""",
            (owner, Jsonb(updated.model_dump(mode="json"))),
        )
        inputs = current_inputs(db, owner)
        rebuilt = 0
        if inputs:
            cursor = 0
            while True:
                page = rebuild(db, inputs, cursor, 500)
                rebuilt += page["evaluated"]
                if page["last_evaluated_id"]:
                    rebuild_routes(db, owner, inputs, cursor, page["evaluated"], page["last_evaluated_id"])
                cursor = page["next_after_id"]
                if cursor is None:
                    break
    return {"target_roles": existing, "evaluated": rebuilt}
