from __future__ import annotations

import re

from .resume import estimate_experience_months

DATE_ROLE = re.compile(
    r"^(?P<title>.+?)\s+(?P<start>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4})\s*[-–—to]+\s*(?P<end>Present|Current|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4})$",
    re.IGNORECASE,
)


def split_phone(raw: str) -> tuple[str, str]:
    value = raw.strip()
    if value.startswith("+") and " " in value:
        code, rest = value.split(" ", 1)
        if len(code) <= 6:
            return code, rest.strip()
    return "+91", value


def group_experience_lines(lines: list[str]) -> list[dict]:
    roles: list[dict] = []
    current: dict | None = None
    for raw in lines:
        line = raw.strip("•● \t")
        if not line:
            continue
        match = DATE_ROLE.match(line)
        if match:
            if current:
                roles.append(current)
            current = {
                "title": match.group("title").strip(),
                "company": "",
                "start": match.group("start").strip(),
                "end": match.group("end").strip(),
                "summary": "",
            }
            continue
        if current and not current["company"] and not current["summary"] and len(line) <= 100 and not line.rstrip().endswith((".", "!", "?")):
            current["company"] = line.split("·", 1)[0].strip() if "·" in line else line
        elif current:
            current["summary"] = (current["summary"] + ("\n" if current["summary"] else "") + line)[:2000]
        else:
            roles.append({"title": line[:160], "company": "", "start": "", "end": "", "summary": ""})
    if current:
        roles.append(current)
    return roles[:40]


def parse_education_lines(lines: list[str]) -> list[dict]:
    entries = []
    for raw in lines:
        line = raw.strip("•● \t")
        if not line:
            continue
        year_match = re.search(r"\(([^)]*(?:19|20)\d{2}[^)]*)\)$", line)
        year = year_match.group(1) if year_match else ""
        main = line[: year_match.start()].strip() if year_match else line
        parts = [p.strip() for p in re.split(r"\s+[—-]\s+", main, maxsplit=1)]
        degree_part = parts[0]
        school = parts[1] if len(parts) > 1 else ""
        deg_split = [p.strip() for p in degree_part.split(",", 1)]
        entries.append({
            "degree": deg_split[0][:160],
            "field": deg_split[1][:200] if len(deg_split) > 1 else "",
            "school": school[:200],
            "year": year[:32],
        })
    return entries[:20]


def hydrate_from_facts(facts: list[dict]) -> dict:
    full_name = next((f["value"] for f in facts if f["kind"] == "name"), "")
    email = next((f["value"] for f in facts if f["kind"] == "email"), "")
    phone_raw = next((f["value"] for f in facts if f["kind"] == "phone"), "")
    code, phone_num = split_phone(phone_raw)
    links = [f["value"] for f in facts if f["kind"] == "link"]
    linkedin_url = next((u for u in links if "linkedin.com" in u.casefold()), "")
    github_url = next((u for u in links if "github.com" in u.casefold()), "")
    portfolio_url = next((u for u in links if u not in {linkedin_url, github_url}), "")
    years_raw = next((f["value"] for f in facts if f["kind"] == "experience_years"), None)
    exp_years = None
    exp_months = None
    if years_raw:
        try:
            total = float(years_raw)
            exp_years = int(total)
            exp_months = min(11, round((total - exp_years) * 12))
        except ValueError:
            pass
    else:
        months = estimate_experience_months(facts)
        if months > 0:
            exp_years = months // 12
            exp_months = months % 12
    skills = list(dict.fromkeys(f["value"] for f in facts if f["kind"] == "skill" and f["value"].strip()))
    work_history = group_experience_lines([f["value"] for f in facts if f["kind"] == "experience"])
    education_entries = parse_education_lines([f["value"] for f in facts if f["kind"] == "education"])
    current_role = work_history[0]["title"] if work_history else ""
    current_company = work_history[0]["company"] if work_history else ""
    college = education_entries[0]["school"] if education_entries else ""
    return {
        "full_name": full_name,
        "phone_country_code": code,
        "phone_number": phone_num,
        "email": email,
        "linkedin_url": linkedin_url,
        "github_url": github_url,
        "portfolio_url": portfolio_url,
        "headline": current_role,
        "current_role_title": current_role,
        "current_company": current_company,
        "experience_level": (
            "senior" if exp_years and exp_years >= 5
            else "experienced" if exp_years and exp_years >= 3
            else "early" if exp_years and exp_years >= 1
            else ""
        ),
        "experience_years": exp_years,
        "experience_months": exp_months,
        "college": college,
        "no_degree_story": "",
        "skip_strict_degree": False,
        "work_history": work_history,
        "education_entries": education_entries,
        "skills": skills,
    }


def load_effective_details(db, owner_id: int, facts: list[dict] | None = None) -> dict:
    """Return saved structured details, falling back to facts hydration if profile_details isn't persisted yet."""
    row = db.execute("SELECT * FROM profile_details WHERE owner_id = %s", (owner_id,)).fetchone()
    if row:
        return {k: v for k, v in row.items() if k not in {"owner_id", "updated_at"}}
    if facts is None:
        rev = db.execute(
            "SELECT facts FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
            (owner_id,),
        ).fetchone()
        facts = rev["facts"] if rev else []
    return hydrate_from_facts(facts or [])
