from __future__ import annotations

import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints
from psycopg.types.json import Jsonb

from .auth import require_owner, require_same_origin
from .db import connect
from .matches import current_inputs
from .models import StrictModel
from .profile_hydration import (
    DATE_ROLE,
    group_experience_lines,
    hydrate_from_facts,
    load_effective_details,
    parse_education_lines,
    split_phone,
)
from .user_intent import (
    auto_calibrate_user_intent,
    build_career_brain,
    rebuild_all_for_inputs,
    trigger_background_sync,
)

router = APIRouter(prefix="/api", tags=["Structured Profile"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]

ShortStr = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
UrlStr = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
TextStr = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]

DATE_ROLE = re.compile(
    r"^(?P<title>.+?)\s+(?P<start>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4})\s*[-–—to]+\s*(?P<end>Present|Current|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4})$",
    re.IGNORECASE,
)


class WorkHistoryItem(StrictModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    company: ShortStr = ""
    start: ShortStr = ""
    end: ShortStr = ""
    summary: TextStr = ""


class EducationEntry(StrictModel):
    degree: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    field: ShortStr = ""
    school: ShortStr = ""
    year: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] = ""


class StructuredProfileInput(StrictModel):
    full_name: ShortStr = ""
    phone_country_code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=10)] = "+91"
    phone_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    email: ShortStr = ""
    linkedin_url: UrlStr = ""
    github_url: UrlStr = ""
    portfolio_url: UrlStr = ""
    headline: ShortStr = ""
    current_role_title: ShortStr = ""
    current_company: ShortStr = ""
    experience_level: Literal["", "fresher", "early", "experienced", "senior"] = ""
    experience_years: int | None = Field(default=None, ge=0, le=75)
    experience_months: int | None = Field(default=None, ge=0, le=11)
    college: ShortStr = ""
    no_degree_story: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1200)] = ""
    skip_strict_degree: bool = False
    work_history: list[WorkHistoryItem] = Field(default_factory=list, max_length=40)
    education_entries: list[EducationEntry] = Field(default_factory=list, max_length=20)
    skills: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]] = Field(
        default_factory=list, max_length=200
    )


class ApplyResumeRequest(StrictModel):
    resume_id: UUID


def synthesize_facts(details: dict) -> list[dict]:
    facts = []
    seen = set()

    def add(kind: str, value: str):
        cleaned = value.strip()
        if not cleaned:
            return
        key = (kind, cleaned.casefold())
        if key in seen:
            return
        seen.add(key)
        facts.append({"kind": kind, "value": cleaned[:1200], "source": "manual"})

    add("name", details.get("full_name", ""))
    add("email", details.get("email", ""))
    phone = details.get("phone_number", "").strip()
    if phone:
        code = details.get("phone_country_code", "").strip()
        full_phone = f"{code} {phone}".strip() if code and not phone.startswith("+") else phone
        add("phone", full_phone)
    for key in ("linkedin_url", "github_url", "portfolio_url"):
        val = details.get(key, "").strip()
        if val and not val.lower().startswith(("http://", "https://")):
            val = "https://" + val
        add("link", val)
    years = details.get("experience_years")
    months = details.get("experience_months") or 0
    if years is not None:
        decimal_years = round(years + months / 12, 1)
        add("experience_years", f"{decimal_years:g}")
    for skill in details.get("skills", []):
        add("skill", skill)
    for role in details.get("work_history", []):
        header = " · ".join(p for p in [role.get("title"), role.get("company"), f"{role.get('start', '')} – {role.get('end', '')}".strip(" –")] if p)
        if header:
            add("experience", header)
        for line in (role.get("summary") or "").splitlines():
            add("experience", line.strip("•● \t"))
    for edu in details.get("education_entries", []):
        deg = ", ".join(p for p in [edu.get("degree"), edu.get("field")] if p)
        text = " — ".join(p for p in [deg, edu.get("school")] if p)
        if edu.get("year"):
            text += f" ({edu['year']})"
        add("education", text)
    if details.get("no_degree_story"):
        add("education", details["no_degree_story"])
    return facts


def compute_completeness(details: dict, has_resume: bool, prefs: dict) -> dict:
    checks = [
        ("identity", "Identity & contact", bool(details.get("full_name") and (details.get("email") or details.get("phone_number")))),
        ("career", "Career & role", bool(details.get("current_role_title") or details.get("experience_years") is not None)),
        ("skills", "Skills", len(details.get("skills") or []) >= 3),
        ("work_history", "Work history", len(details.get("work_history") or []) >= 1),
        ("education", "Education", len(details.get("education_entries") or []) >= 1 or bool(details.get("no_degree_story"))),
        ("resume", "Résumé file", has_resume),
        ("targeting", "Target roles & locations", bool(prefs.get("target_roles") and prefs.get("locations"))),
        ("links", "Proof of work / links", bool(details.get("linkedin_url") or details.get("github_url") or details.get("portfolio_url"))),
    ]
    done = sum(1 for _, _, ok in checks if ok)
    return {
        "score": round(done * 100 / len(checks)),
        "completed": done,
        "total": len(checks),
        "items": [{"id": key, "label": title, "complete": ok} for key, title, ok in checks],
    }


def upsert_and_sync_profile(db, owner: int, details: dict, resume_id: UUID | None) -> dict:
    db.execute(
        """INSERT INTO profile_details (
               owner_id, full_name, phone_country_code, phone_number, email,
               linkedin_url, github_url, portfolio_url, headline,
               current_role_title, current_company, experience_level,
               experience_years, experience_months, college, no_degree_story,
               skip_strict_degree, work_history, education_entries, skills, updated_at
           )
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
           ON CONFLICT (owner_id) DO UPDATE SET
               full_name = excluded.full_name,
               phone_country_code = excluded.phone_country_code,
               phone_number = excluded.phone_number,
               email = excluded.email,
               linkedin_url = excluded.linkedin_url,
               github_url = excluded.github_url,
               portfolio_url = excluded.portfolio_url,
               headline = excluded.headline,
               current_role_title = excluded.current_role_title,
               current_company = excluded.current_company,
               experience_level = excluded.experience_level,
               experience_years = excluded.experience_years,
               experience_months = excluded.experience_months,
               college = excluded.college,
               no_degree_story = excluded.no_degree_story,
               skip_strict_degree = excluded.skip_strict_degree,
               work_history = excluded.work_history,
               education_entries = excluded.education_entries,
               skills = excluded.skills,
               updated_at = now()""",
        (
            owner,
            details["full_name"],
            details["phone_country_code"],
            details["phone_number"],
            details["email"],
            details["linkedin_url"],
            details["github_url"],
            details["portfolio_url"],
            details["headline"],
            details["current_role_title"],
            details["current_company"],
            details["experience_level"],
            details["experience_years"],
            details["experience_months"],
            details["college"],
            details["no_degree_story"],
            details["skip_strict_degree"],
            Jsonb(details["work_history"]),
            Jsonb(details["education_entries"]),
            Jsonb(details["skills"]),
        ),
    )
    facts = synthesize_facts(details)
    rev = db.execute(
        """INSERT INTO profile_revisions (owner_id, resume_id, facts)
           VALUES (%s, %s, %s)
           RETURNING id AS revision, resume_id, created_at""",
        (owner, resume_id, Jsonb(facts)),
    ).fetchone()
    auto_calibrate_user_intent(db, owner)
    inputs = current_inputs(db, owner)
    evaluated = rebuild_all_for_inputs(db, owner, inputs, batch_size=500)
    return {"revision": rev["revision"], "evaluated": evaluated}


@router.get("/profile/structured")
def get_structured_profile(owner: Owner):
    with connect() as db:
        rev = db.execute(
            "SELECT id AS revision, resume_id, facts, created_at FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
            (owner,),
        ).fetchone()
        row = db.execute("SELECT * FROM profile_details WHERE owner_id = %s", (owner,)).fetchone()
        if row is None:
            details = hydrate_from_facts(rev["facts"] if rev else [])
        else:
            details = {k: v for k, v in row.items() if k not in {"owner_id", "updated_at"}}
        resume = None
        if rev and rev["resume_id"]:
            resume = db.execute(
                "SELECT id, filename, uploaded_at, char_count, extracted_text, candidates FROM resume_uploads WHERE id = %s AND owner_id = %s",
                (rev["resume_id"], owner),
            ).fetchone()
        pref_row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
        prefs = pref_row["settings"] if pref_row else {}

    return {
        "revision": rev["revision"] if rev else None,
        "resume": resume,
        "details": details,
        "completeness": compute_completeness(details, bool(resume), prefs),
    }


@router.put("/profile/structured", dependencies=MUTATION)
def save_structured_profile(owner: Owner, data: StructuredProfileInput):
    details = data.model_dump()
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        rev = db.execute(
            "SELECT resume_id FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
            (owner,),
        ).fetchone()
        resume_id = rev["resume_id"] if rev else None
        sync_info = upsert_and_sync_profile(db, owner, details, resume_id)
        pref_row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner,)).fetchone()
        prefs = pref_row["settings"] if pref_row else {}
    trigger_background_sync(owner, full_rebuild=False)
    return {
        "revision": sync_info["revision"],
        "evaluated": sync_info["evaluated"],
        "details": details,
        "completeness": compute_completeness(details, bool(resume_id), prefs),
    }


@router.post("/profile/apply-resume", dependencies=MUTATION)
def apply_resume_to_profile(owner: Owner, payload: ApplyResumeRequest):
    with connect() as db:
        db.execute("SELECT id FROM owner WHERE id = %s FOR UPDATE", (owner,))
        prev_rev = db.execute(
            "SELECT resume_id FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
            (owner,),
        ).fetchone()
        upload = db.execute(
            "SELECT id, filename, candidates, char_count, extracted_text, uploaded_at FROM resume_uploads WHERE id = %s AND owner_id = %s",
            (payload.resume_id, owner),
        ).fetchone()
        if not upload:
            raise HTTPException(404, "Résumé upload not found")
        parsed = hydrate_from_facts(upload["candidates"])
        existing = db.execute("SELECT * FROM profile_details WHERE owner_id = %s", (owner,)).fetchone()
        is_new_resume = bool(prev_rev and prev_rev.get("resume_id") and str(prev_rev["resume_id"]) != str(upload["id"]))
        if existing:
            # If user uploaded a new résumé version, lead with the newly parsed skills/roles while keeping unique manual extras.
            merged_skills = list(
                dict.fromkeys([*parsed["skills"], *(existing["skills"] or [])] if not is_new_resume else [*parsed["skills"], *(existing["skills"] or [])[:25]])
            )
            details = {
                "full_name": parsed["full_name"] or existing["full_name"],
                "phone_country_code": parsed["phone_country_code"] or existing["phone_country_code"],
                "phone_number": parsed["phone_number"] or existing["phone_number"],
                "email": parsed["email"] or existing["email"],
                "linkedin_url": parsed["linkedin_url"] or existing["linkedin_url"],
                "github_url": parsed["github_url"] or existing["github_url"],
                "portfolio_url": parsed["portfolio_url"] or existing["portfolio_url"],
                "headline": parsed["headline"] or existing["headline"],
                "current_role_title": parsed["current_role_title"] or existing["current_role_title"],
                "current_company": parsed["current_company"] or existing["current_company"],
                "experience_level": parsed["experience_level"] or existing["experience_level"],
                "experience_years": parsed["experience_years"] if parsed["experience_years"] is not None else existing["experience_years"],
                "experience_months": parsed["experience_months"] if parsed["experience_months"] is not None else existing["experience_months"],
                "college": parsed["college"] or existing["college"],
                "no_degree_story": existing["no_degree_story"],
                "skip_strict_degree": existing["skip_strict_degree"],
                "work_history": parsed["work_history"] or existing["work_history"],
                "education_entries": parsed["education_entries"] or existing["education_entries"],
                "skills": merged_skills,
            }
        else:
            details = parsed
        sync_info = upsert_and_sync_profile(db, owner, details, upload["id"])
        brain = build_career_brain(db, owner)
        prefs = brain["prefs"]
    trigger_background_sync(owner, full_rebuild=False)
    return {
        "revision": sync_info["revision"],
        "evaluated": sync_info["evaluated"],
        "resume": upload,
        "details": details,
        "completeness": compute_completeness(details, True, prefs),
        "career_brain": brain["identity"],
        "alignment": brain["alignment"],
    }
