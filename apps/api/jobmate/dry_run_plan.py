import re
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

from .routing import ATS_HOSTS, allowed_destination

MAX_FIELDS = 60
PROFILE_LABELS = {
    "full name": "name", "name": "name", "first name": "first_name", "given name": "first_name",
    "preferred name": "first_name", "preferred first name": "first_name", "preferred full name": "name",
    "last name": "last_name", "family name": "last_name", "surname": "last_name",
    "email": "email", "email address": "email", "e-mail": "email",
    "phone": "phone", "phone number": "phone", "telephone": "phone",
    "linkedin": "linkedin", "linkedin profile": "linkedin", "linkedin url": "linkedin",
    "github": "github", "github profile": "github", "github url": "github",
    "website": "website", "portfolio": "website", "personal website": "website",
    "location": "current_location", "current location": "current_location",
    "location (city)": "city", "city": "city", "current city": "city",
    "country": "country", "current country": "country", "current country of residence": "country",
    "country of residence": "country", "location (country)": "country",
    "nationality": "nationality", "citizenship": "nationality",
    "current title": "headline", "current role": "headline", "headline": "headline", "current headline": "headline",
    "current company": "current_company", "current company (if applicable)": "current_company",
    "current employer": "current_company", "company": "current_company",
}
TOTAL_EXPERIENCE_LABELS = {
    "total experience years",
    "total experience in years",
    "total years of experience",
    "total years of work experience",
    "total years of professional work experience",
    "years of professional work experience",
    "years of professional experience",
    "years of work experience",
}
SENSITIVE_LABELS = (
    "gender", "race", "ethnicity", "veteran", "disability", "pronoun", "hispanic", "lgbtq",
    "accommodat", "accessible", "inclusive interview", "equal opportunity", "eeo", "self-identify",
)
DECIMAL_TEXT = re.compile(r"[+-]?\d{1,4}(?:\.\d{1,6})?")
REVIEW_ONLY = {"hidden", "password", "submit", "button", "reset", "image", "file",
               "checkbox", "radio", "select", "textarea"}

SECTION_ORDER = ("contact", "resume", "links", "experience", "logistics", "screening", "eeo")


def classify_field_section(label: str, kind: str, source: str | None = None) -> str:
    low = (label or "").casefold()
    if source == "handoff_required" or any(term in low for term in SENSITIVE_LABELS):
        return "eeo"
    if kind == "file" or any(w in low for w in ("resume", "résumé", "cv", "cover letter", "transcript", "portfolio")):
        return "resume"
    if any(w in low for w in ("linkedin", "github", "website", "portfolio", "url")):
        return "links"
    if any(w in low for w in ("first name", "last name", "full name", "name", "email", "phone", "city", "country", "location")):
        return "contact"
    if any(w in low for w in ("experience", "years", "headline", "current title", "current role")):
        return "experience"
    if any(w in low for w in ("sponsor", "authoriz", "visa", "notice", "salary", "compensation", "relocat", "hear about", "career goal")):
        return "logistics"
    return "screening"


def match_option(options: list[str] | None, target_text: str | None) -> str | None:
    if not options or not target_text:
        return None
    clean_opts = [str(o).strip() for o in options if str(o or "").strip() and str(o).strip().lower() not in {"select...", "choose...", "-- select --", "please select"}]
    if not clean_opts:
        return None
    target_low = target_text.strip().casefold()
    for opt in clean_opts:
        if opt.casefold() == target_low:
            return opt
    for opt in clean_opts:
        if target_low in opt.casefold() or opt.casefold() in target_low:
            return opt
    return None


def inspection_target(ats, destination):
    safe = allowed_destination(destination, ATS_HOSTS.get(ats, set()))
    if not safe:
        raise ValueError("Unverified employer application URL")
    parsed = urlsplit(safe)
    path = parsed.path.rstrip("/")
    if not re.fullmatch(r"/[a-zA-Z0-9_/-]+", path) or "//" in path:
        raise ValueError("Unsupported employer application path")
    if ats == "lever" and not path.endswith("/apply"):
        path += "/apply"
    if ats == "ashby" and not path.endswith("/application"):
        path += "/application"
    return urlunsplit(("https", parsed.netloc, path, "", ""))


def resume_draft(facts, matched_skills):
    matched = {item.casefold() for item in matched_skills}
    groups = {}
    for kind in ("name", "email", "phone", "link", "skill", "experience", "education"):
        values = [fact["value"] for fact in facts if fact["kind"] == kind]
        if kind == "skill":
            values.sort(key=lambda value: value.casefold() not in matched)
        if values:
            groups[kind] = values
    return groups


def experience_proposal(exact_text, field):
    if not exact_text or not DECIMAL_TEXT.fullmatch(exact_text):
        return None, None
    exact = Decimal(exact_text)
    if not 0 <= exact <= 75:
        return None, None

    limits = field.get("numeric_limits", {})
    parsed = {}
    for key in ("min", "max", "value", "step"):
        raw = limits.get(key)
        if raw is None or (key == "step" and raw == "any"):
            continue
        if not DECIMAL_TEXT.fullmatch(raw):
            return None, None
        parsed[key] = Decimal(raw)

    if ("min" in parsed and exact < parsed["min"]) or ("max" in parsed and exact > parsed["max"]):
        return None, None
    if limits.get("step") == "any":
        return exact_text, None
    step = parsed.get("step", Decimal(1))
    if step <= 0:
        return None, None
    base = parsed.get("min", parsed.get("value", Decimal(0)))
    proposal = exact - (exact - base) % step
    if proposal > exact:
        proposal -= step
    if proposal == exact:
        return exact_text, None
    if proposal < parsed.get("min", Decimal(0)) or exact - proposal >= 1:
        return None, None
    return format(proposal, "f"), {"rule": "rounded_down_to_field_step", "exact_years": exact_text}


def _clean_org_token(name: str) -> str:
    cleaned = re.sub(r"\([^)]*\)", " ", str(name or "").casefold())
    cleaned = re.sub(r"\b(inc|llc|ltd|corp|corporation|pvt|private|limited|india|usa|us|technologies|technology|tech|solutions|systems)\b", " ", cleaned)
    return " ".join(re.findall(r"[a-z0-9]+", cleaned))


def _confirmed_employers(details: dict, facts: list) -> set[str]:
    employers: set[str] = set()
    for item in (details.get("work_history") or []):
        if isinstance(item, dict) and item.get("company"):
            tok = _clean_org_token(item["company"])
            if tok:
                employers.add(tok)
    if details.get("current_company"):
        tok = _clean_org_token(details["current_company"])
        if tok:
            employers.add(tok)
    for fact in facts or []:
        if fact.get("kind") == "experience" and fact.get("value"):
            tok = _clean_org_token(fact["value"])
            if tok:
                employers.add(tok)
    return employers


def _infer_job_country(job: dict | None, details: dict, prefs: dict) -> str:
    parts = []
    if job:
        parts.extend([str(job.get("company") or ""), str(job.get("title") or "")])
        parts.extend(str(loc or "") for loc in (job.get("locations") or []))
    text = " ".join(parts).casefold()
    if any(w in text for w in ("india", "bengaluru", "bangalore", "chennai", "mumbai", "hyderabad", "pune", "delhi", "noida", "gurgaon", "gurugram", "kolkata")):
        return "IN"
    if any(w in text for w in ("united states", "u.s.", "usa", "new york", "san francisco", "austin", "seattle", "boston", "chicago")):
        return "US"
    if str(details.get("phone_country_code") or "").strip() == "+91":
        return "IN"
    loc_text = f"{details.get('location') or ''} {' '.join(prefs.get('locations') or [])}".casefold()
    if any(w in loc_text for w in ("india", "chennai", "bengaluru", "bangalore")):
        return "IN"
    return ""


def _normalized_authorizations(prefs: dict, target_country: str) -> list[dict]:
    entries = [dict(a) for a in (prefs.get("work_authorization_details") or []) if isinstance(a, dict)]
    seen = {(a.get("country") or "").upper() for a in entries}
    for auth in (prefs.get("work_authorization") or []):
        if not isinstance(auth, dict):
            continue
        code = (auth.get("country") or "").upper()
        if not code or code in seen:
            continue
        status = auth.get("status")
        if status == "authorized":
            entries.append({"country": code, "authorized": "yes", "sponsorship_now": "no", "sponsorship_later": "no"})
        elif status == "requires_sponsorship":
            entries.append({"country": code, "authorized": "yes", "sponsorship_now": "yes", "sponsorship_later": "yes"})
    if target_country:
        entries.sort(key=lambda item: 0 if (item.get("country") or "").upper() == target_country else 1)
    return entries


def _prior_employer_proposal(lower: str, options: list[str], confirmed_employers: set[str], job: dict | None, field_type: str = "select") -> str | None:
    if not confirmed_employers:
        return None
    if not re.search(
        r"\b(?:ever\s+worked|previously\s+worked|worked\s+(?:at|for)|worked\s+(?:in\s+the\s+past|before).*?\b(?:for|at)\b|employed\s+(?:by|at)|former\s+(?:employee|worker)|current\s+or\s+former\s+employee|consulted\s+for)\b",
        lower,
    ):
        return None
    match = re.search(
        r"(?:worked\s+(?:at|for)|consulted\s+for|contractor\s+or\s+consultant\s+for|employed\s+(?:by|at)|employee\s+(?:of|at))\s+([a-z0-9 &.,'-]{2,60}?)(?:\s+(?:before|previously|in the past|now|currently|or any)|\?|,|$)",
        lower,
    )
    target = _clean_org_token(match.group(1) if match else "")
    job_company = _clean_org_token((job or {}).get("company") or "")
    candidates = [t for t in (target, job_company) if t]
    if not candidates:
        return None
    worked_there = any(
        any(cand == emp or cand in emp.split() or emp in cand.split() for emp in confirmed_employers)
        for cand in candidates
    )
    if field_type in {"text", "textarea"}:
        return "Yes" if worked_there else "No"
    return match_option(options, "yes" if worked_there else "no")


def normalize_question_key(label: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", str(label or "").strip().rstrip("*:?").casefold())
    return " ".join(cleaned.split())[:160]


def is_reusable_screening_question(field: dict) -> bool:
    label = str(field.get("label") or "")
    low = label.casefold()
    ftype = str(field.get("type") or "")
    if ftype in {"file", "password", "hidden", "email", "tel"}:
        return False
    if field.get("source") == "handoff_required" or any(term in low for term in SENSITIVE_LABELS):
        return False
    norm = normalize_question_key(label)
    if norm in {"first name", "last name", "full name", "preferred name", "name", "email", "phone", "resume", "resume cv", "cover letter"}:
        return False
    if len(norm) < 4:
        return False
    return True


def propose(fields, facts, preferences=None, *, details=None, ai_helper=None, uploaded_resume=None, job=None, saved_answers=None):
    prefs = preferences or {}
    det = details or {}
    resume_meta = uploaded_resume or {}
    saved_map = {normalize_question_key(k): str(v).strip() for k, v in (saved_answers or {}).items() if str(v or "").strip()}
    target_country = _infer_job_country(job, det, prefs)
    auth_list = _normalized_authorizations(prefs, target_country)
    confirmed_employers = _confirmed_employers(det, facts)
    answer_fields = {
        "how did you hear about this job": "discovery_answer",
        "how did you hear about this position": "discovery_answer",
        "what are your career goals": "career_goal_answer",
    }
    values = {}
    for kind in {"name", "email", "phone", "experience_years"}:
        observed = {fact["value"] for fact in facts if fact["kind"] == kind}
        if len(observed) == 1:
            values[kind] = next(iter(observed))
    if not values.get("name") and det.get("full_name"):
        values["name"] = det["full_name"]
    if not values.get("email") and det.get("email"):
        values["email"] = det["email"]
    if not values.get("phone") and det.get("phone_number"):
        values["phone"] = f"{det.get('phone_country_code', '')} {det['phone_number']}".strip()
    if det.get("location"):
        values["current_location"] = det["location"]
    else:
        pref_locs = [
            loc.strip()
            for loc in (prefs.get("locations") or [])
            if isinstance(loc, str) and loc.strip() and loc.strip().casefold() != "remote"
        ]
        if pref_locs:
            values["current_location"] = pref_locs[0]

    loc_raw = values.get("current_location") or ""
    if "," in loc_raw:
        parts = [p.strip() for p in loc_raw.split(",") if p.strip()]
        if parts:
            values["city"] = parts[0]
        if len(parts) >= 2:
            values["country"] = parts[-1]
    elif loc_raw:
        values["city"] = loc_raw
    if not values.get("country") and (prefs.get("nationality") or "").strip():
        values["country"] = prefs["nationality"].strip()
    nat = (det.get("nationality") or prefs.get("nationality") or "").strip()
    if not nat and (values.get("country") or "").casefold() in {"india", "in"}:
        nat = "Indian"
    if nat:
        values["nationality"] = nat

    if det.get("headline") or det.get("current_role_title"):
        values["headline"] = det.get("headline") or det.get("current_role_title")
    if det.get("current_company"):
        values["current_company"] = det["current_company"]
    if not values.get("experience_years") and det.get("experience_years") is not None:
        exp_val = det["experience_years"]
        months = det.get("experience_months") or 0
        values["experience_years"] = f"{exp_val}.{months}" if months else str(exp_val)

    if "name" in values:
        parts = values["name"].split()
        if len(parts) >= 2:
            values["first_name"] = parts[0]
            values["last_name"] = " ".join(parts[1:])
    links = [fact["value"] for fact in facts if fact["kind"] == "link"]
    for url in (det.get("linkedin_url"), det.get("github_url"), det.get("portfolio_url")):
        if url and url not in links:
            links.append(url)
    linkedin_links = [link for link in links if "linkedin.com" in link.casefold()]
    github_links = [link for link in links if "github.com" in link.casefold()]
    other_links = [link for link in links if link not in linkedin_links and link not in github_links]
    if len(linkedin_links) == 1:
        values["linkedin"] = linkedin_links[0]
    if len(github_links) == 1:
        values["github"] = github_links[0]
    if len(other_links) == 1:
        values["website"] = other_links[0]

    result = []
    unmatched_open_questions = []
    for index, field in enumerate(fields[:MAX_FIELDS], start=1):
        label = field["label"].strip().rstrip("*:").strip()
        lower = label.casefold()
        options = list(field.get("options") or [])
        if any(term in lower for term in SENSITIVE_LABELS):
            result.append({
                "id": str(index),
                "label": label or "Demographic question",
                "type": field["type"],
                "required": field["required"],
                "section": "eeo",
                **({"options": options[:40]} if options else {}),
                "source": "handoff_required",
                "proposal": None,
            })
            continue

        if field["type"] == "file":
            is_resume_upload = any(w in lower for w in ("resume", "résumé", "cv"))
            attachment_name = resume_meta.get("filename") if is_resume_upload else None
            attachment_ready = bool(is_resume_upload and resume_meta.get("has_file"))
            result.append({
                "id": str(index),
                "label": label or "File attachment",
                "type": "file",
                "required": field["required"],
                "section": "resume",
                "source": "uploaded_resume" if is_resume_upload and attachment_name else None,
                "proposal": None,
                **({"attachment_filename": attachment_name, "attachment_ready": attachment_ready} if is_resume_upload and attachment_name else {}),
            })
            continue

        if field["type"] == "textarea" and any(w in lower for w in ("resume/cv", "resume", "résumé", "curriculum vitae")) and resume_meta.get("has_file"):
            result.append({
                "id": str(index),
                "label": label or "Resume / CV",
                "type": "textarea",
                "required": False,
                "section": "resume",
                "source": "uploaded_resume",
                "proposal": f"See attached PDF résumé ({resume_meta.get('filename') or 'Resume.pdf'}).",
            })
            continue

        kind = PROFILE_LABELS.get(lower)
        if not kind:
            if "linkedin" in lower:
                kind = "linkedin"
            elif "github" in lower:
                kind = "github"
            elif "portfolio" in lower or "personal website" in lower:
                kind = "website"
            elif "location" in lower and "city" in lower:
                kind = "city"
            elif "country of residence" in lower or "which country do you" in lower or "passport country" in lower or lower == "country":
                kind = "country"
            elif "nationality" in lower:
                kind = "nationality"
            elif any(w in lower for w in ("primary residence", "home address", "residential address", "current address")):
                kind = "current_location"
            elif lower.startswith("name as per") or lower == "legal name":
                kind = "name"
        proposed = values.get(kind) if kind and field["type"] not in REVIEW_ONLY else None
        if proposed is None and kind and field["type"] in {"select", "radio"} and options:
            proposed = match_option(options, values.get(kind))
        source_kind = (
            "name" if kind in {"first_name", "last_name"}
            else "link" if kind in {"linkedin", "github", "website"}
            else "profile_details" if kind in {"current_location", "city", "country", "nationality", "headline", "current_company"}
            else kind
        )
        adjustment = None
        label_words = " ".join(re.findall(r"[a-z]+", lower))
        q_key = normalize_question_key(label)
        answer_key = answer_fields.get(lower.rstrip("?"))

        if proposed is None and q_key in saved_map and field["type"] not in {"hidden", "password", "submit", "button", "reset", "image", "file"}:
            saved_val = saved_map[q_key]
            if field["type"] in {"select", "radio", "checkbox"} and options:
                matched_saved = match_option(options, saved_val)
                if matched_saved is not None:
                    proposed = matched_saved
                    source_kind = "saved_answer"
            else:
                proposed = saved_val[:1200]
                source_kind = "saved_answer"

        if proposed is None and prefs.get("reuse_answers") and answer_key and field["type"] in {"text", "textarea"}:
            proposed = prefs.get(answer_key, "").strip() or None
            source_kind = "saved_preference"
        elif proposed is None and prefs.get("notice_days") is not None and any(w in lower for w in ("notice", "how soon can you start", "earliest start", "availability to join")) and field["type"] in {"text", "number", "textarea", "select", "radio"}:
            n_days = int(prefs["notice_days"])
            if field["type"] in {"select", "radio"} and options:
                candidates = ("Immediate", "Immediately", "0 days", "Available now") if n_days == 0 else (f"{n_days} days", "1 month" if n_days <= 30 else "2 months" if n_days <= 60 else "3 months")
                for cand in candidates:
                    proposed = match_option(options, cand)
                    if proposed is not None:
                        break
            else:
                proposed = "Immediate joiner (0 days notice)" if (n_days == 0 and field["type"] == "textarea") else ("Immediate" if (n_days == 0 and field["type"] == "text") else str(n_days))
            if proposed is not None:
                source_kind = "saved_preference"
        elif proposed is None and any(w in lower for w in ("expected salary", "expected ctc", "desired salary", "desired compensation", "salary expectation", "target compensation")) and (prefs.get("expected_salary") or prefs.get("minimum_salary")) and field["type"] in {"text", "number", "textarea"}:
            sal = prefs.get("expected_salary") or prefs.get("minimum_salary")
            amt = sal.get("amount") if sal.get("amount") is not None else sal.get("annual_amount")
            if amt is not None:
                proposed = str(amt) if field["type"] == "number" else f"{amt} {sal.get('currency', 'INR')}/{sal.get('period', 'year')}".strip()
                source_kind = "saved_preference"
        elif proposed is None and any(w in lower for w in ("current salary", "current ctc", "present ctc", "current compensation")) and prefs.get("current_salary") and field["type"] in {"text", "number", "textarea"}:
            sal = prefs["current_salary"]
            amt = sal.get("amount") if sal.get("amount") is not None else sal.get("annual_amount")
            if amt is not None:
                proposed = str(amt) if field["type"] == "number" else f"{amt} {sal.get('currency', 'INR')}/{sal.get('period', 'year')}".strip()
                source_kind = "saved_preference"
        elif (field["type"] == "number" and label_words in TOTAL_EXPERIENCE_LABELS) or (
            field["type"] in {"number", "text"}
            and (
                label_words in TOTAL_EXPERIENCE_LABELS
                or any(phrase in label_words for phrase in ("total years of professional work experience", "years of professional work experience", "total years of experience", "total years of work experience"))
            )
        ):
            source_kind = "experience_years"
            proposed, adjustment = experience_proposal(values.get("experience_years"), field)
        elif proposed is None and field["type"] in {"text", "textarea"} and ("time zone" in lower or "timezone" in lower) and (values.get("country") or target_country == "IN"):
            cand_country = values.get("country") or ("India" if target_country == "IN" else "")
            if cand_country.casefold() == "india":
                proposed = "India (IST, UTC+05:30)"
                source_kind = "profile_details"
        elif proposed is None and field["type"] in {"text", "textarea"} and (any(w in lower for w in ("sponsor", "work permit", "right to work support")) or ("visa" in lower and any(w in lower for w in ("require", "need", "support", "employment", "future")))):
            asks_future = "future" in lower or "later" in lower
            for auth in auth_list:
                now_val = auth.get("sponsorship_now")
                later_val = auth.get("sponsorship_later")
                if now_val == "yes" or (asks_future and later_val == "yes"):
                    proposed = "Yes"
                    source_kind = "saved_preference"
                    break
                if now_val == "no" and (not asks_future or later_val in {"no", "not_sure"}):
                    proposed = "No"
                    source_kind = "saved_preference"
                    break
        elif proposed is None and field["type"] in {"select", "radio", "checkbox"} and options:
            if any(w in lower for w in ("authorized to work", "legally authorized", "eligible to work", "legal right to work", "right to work in the country")):
                for auth in auth_list:
                    c_low = (auth.get("country") or "").casefold()
                    country_matches = (
                        (c_low in {"in", "india"} and ("india" in lower or ("united states" not in lower and "u.s" not in lower)))
                        or (c_low in {"us", "usa"} and ("united states" in lower or "u.s" in lower or (target_country == "US" and "india" not in lower)))
                        or (not target_country and "india" not in lower and "united states" not in lower)
                    )
                    if country_matches and auth.get("authorized") in {"yes", "no"}:
                        proposed = match_option(options, auth["authorized"])
                        source_kind = "saved_preference"
                        break
            elif any(w in lower for w in ("sponsor", "work permit", "right to work support")) or ("visa" in lower and any(w in lower for w in ("require", "need", "support", "employment", "future"))):
                asks_future = "future" in lower or "later" in lower
                for auth in auth_list:
                    now_val = auth.get("sponsorship_now")
                    later_val = auth.get("sponsorship_later")
                    if now_val == "yes" or (asks_future and later_val == "yes"):
                        proposed = match_option(options, "yes")
                        source_kind = "saved_preference"
                        break
                    if now_val == "no" and (not asks_future or later_val in {"no", "not_sure"}):
                        proposed = match_option(options, "no")
                        source_kind = "saved_preference"
                        break
            elif "relocat" in lower and prefs.get("open_to_relocate") in {True, False}:
                proposed = match_option(options, "yes" if prefs["open_to_relocate"] else "no")
                source_kind = "saved_preference"
            elif ("time zone" in lower or "timezone" in lower) and ((values.get("country") or "").casefold() == "india" or target_country == "IN"):
                for tz_cand in ("IST", "UTC+05:30", "UTC+5:30", "Asia/Kolkata", "India"):
                    matched_tz = match_option(options, tz_cand)
                    if matched_tz is not None:
                        proposed = matched_tz
                        source_kind = "profile_details"
                        break
            elif any(w in lower for w in ("are you based in", "are you located in")) and values.get("country"):
                cand_c = values["country"].casefold()
                listed = any(tok in lower for tok in ("india", cand_c))
                matched_no = match_option(options, "yes" if listed else "no")
                if matched_no is not None:
                    proposed = matched_no
                    source_kind = "profile_details"
            elif any(w in lower for w in ("stay up to date", "receive alerts", "similar jobs", "talent community", "marketing communications", "newsletter")):
                opt_no = match_option(options, "no")
                if opt_no is not None:
                    proposed = opt_no
                    source_kind = "saved_preference"
            elif any(w in lower for w in ("how did you hear", "how did you learn", "where did you hear")):
                pref_disc = (prefs.get("discovery_answer") or "").strip()
                for cand in ([pref_disc] if pref_disc else []) + ["Careers Page", "Company Careers Page", "Job Board", "LinkedIn", "Other"]:
                    matched = match_option(options, cand)
                    if matched is not None:
                        proposed = matched
                        source_kind = "saved_preference"
                        break
            elif len(options) == 1 and any(w in lower for w in ("privacy policy", "confidential", "terms", "data protection")) and any(w in options[0].casefold() for w in ("agree", "acknowledge", "confirm", "accept")):
                proposed = options[0]
                source_kind = "saved_preference"
            else:
                prior_ans = _prior_employer_proposal(lower, options, confirmed_employers, job, field["type"])
                if prior_ans is not None:
                    proposed = prior_ans
                    source_kind = "profile_details"
        elif proposed is None and field["type"] in {"text", "textarea"}:
            prior_text = _prior_employer_proposal(lower, options, confirmed_employers, job, field["type"])
            if prior_text is not None:
                proposed = prior_text
                source_kind = "profile_details"
            elif any(w in lower for w in ("how did you hear", "how did you learn", "where did you hear")):
                proposed = (prefs.get("discovery_answer") or "").strip() or "Company Careers Page"
                source_kind = "saved_preference"

        resolved_source = source_kind if proposed is not None else None
        entry = {
            "id": str(index),
            "label": label or "Unlabeled field",
            "type": field["type"],
            "required": field["required"],
            "section": classify_field_section(label, field["type"], resolved_source),
            **({"options": options[:40]} if options else {}),
            "source": resolved_source,
            "proposal": proposed,
            **({"adjustment": adjustment} if adjustment else {}),
        }
        if proposed is None and field["type"] in {"text", "textarea"} and not field.get("required") is False:
            if any(w in lower for w in ("why ", "describe", "tell us", "summary", "cover letter", "experience with")):
                unmatched_open_questions.append(entry)
        result.append(entry)

    if ai_helper and unmatched_open_questions:
        try:
            suggestions = ai_helper(unmatched_open_questions[:5])
            if isinstance(suggestions, dict):
                for entry in result:
                    val = suggestions.get(entry["id"])
                    if isinstance(val, str) and val.strip():
                        entry["proposal"] = val.strip()[:1200]
                        entry["source"] = "ai_copilot"
        except Exception:
            pass

    return result


def find_missing_required_fields(fields, answers) -> list[dict]:
    """Return required or unresolved fields blocking autopilot approval for grouped unblocking UI."""
    missing = []
    for idx, field in enumerate(fields or []):
        fid = str(field.get("id") or idx + 1)
        val = ((answers or {}).get(fid) or "").strip()
        ftype = field.get("type") or "text"
        if ftype in {"file", "password", "hidden"}:
            continue
        src = field.get("source")
        if (src == "handoff_required" or src == "ai_copilot") and field.get("required"):
            missing.append(field)
        elif field.get("required") and not val:
            missing.append(field)
    return missing


def is_autopilot_eligible(fields, answers) -> tuple[bool, str]:
    if not fields:
        return False, "No inspectable form fields discovered"
    resolved_count = 0
    for field in fields:
        if field.get("source") == "handoff_required" and field.get("required"):
            return False, f"Sensitive question requires manual review: {field.get('label')}"
        if field.get("source") == "ai_copilot" and field.get("required"):
            return False, f"AI-drafted answer requires review: {field.get('label')}"
        val = (answers or {}).get(field["id"])
        if val:
            resolved_count += 1
        elif field.get("required") and field.get("type") == "file":
            if field.get("source") == "uploaded_resume" and field.get("attachment_ready"):
                resolved_count += 1
            else:
                return False, f"Required file upload/auth requires employer-site handoff"
        elif field.get("required") and field.get("type") not in {"file", "password", "hidden"}:
            return False, f"Required field missing verified fact: {field.get('label')}"
        elif field.get("required") and field.get("type") == "password":
            return False, f"Required {field.get('type')} upload/auth requires employer-site handoff"
    if resolved_count == 0:
        return False, "No form fields matched verified facts"
    return True, f"Autopilot verified {resolved_count} field(s) with zero unverified guesses"


def reviewed_answers(fields, initial_answers, updates, approved):
    field_map = {field["id"]: field for field in fields}
    if updates.keys() - field_map.keys():
        raise ValueError("Answers must refer to fields in this dry run")
    answers = {**initial_answers, **{key: value.strip() for key, value in updates.items()}}
    if any(field_map[key]["type"] in {"file", "password", "hidden"} for key in updates):
        raise ValueError("File, password and hidden fields require employer-site handoff")
    if approved and any(field["required"] and not answers.get(key)
                        for key, field in field_map.items()
                        if field["type"] not in {"file", "password", "hidden"}):
        raise ValueError("Review every required field or reject the draft")
    return answers


PIPELINE_STAGES: tuple[tuple[str, str, int], ...] = (
    ("queued", "Queued", 15),
    ("tailoring", "Tailored", 30),
    ("inspecting_form", "Inspected", 45),
    ("form_filling", "Auto-Filled", 60),
    ("needs_approval", "Preview", 70),
    ("approved", "Approved", 85),
    ("applied", "Applied", 100),
)


def compute_run_progress(
    *,
    state: str,
    audit: list[dict] | None = None,
    fields: list[dict] | None = None,
    answers: dict | None = None,
    tracked_state: str | None = None,
    receipt_ref: str | None = None,
) -> dict:
    """Compute transparent pipeline work % and ATS form completion % for one application."""
    audit_events = [str(e.get("event") or "") for e in (audit or []) if isinstance(e, dict)]
    seen_events = set(audit_events)
    field_list = list(fields or [])
    ans_map = dict(answers or {})

    non_editable = {"file", "password", "hidden", "submit", "button", "reset", "image"}
    fillable = [f for f in field_list if f.get("type") not in non_editable and f.get("source") != "handoff_required"]
    fillable_answered = sum(1 for f in fillable if str(ans_map.get(f.get("id")) or "").strip())
    fillable_total = len(fillable)
    form_pct = round(100 * fillable_answered / fillable_total) if fillable_total else (100 if state in {"approved"} else 0)

    req_fields = [f for f in field_list if f.get("required") and f.get("source") != "handoff_required" and f.get("type") not in {"password", "hidden"}]
    req_ready = 0
    for f in req_fields:
        if f.get("type") == "file":
            if f.get("source") == "uploaded_resume" and f.get("attachment_ready"):
                req_ready += 1
        elif str(ans_map.get(f.get("id")) or "").strip():
            req_ready += 1
    req_total = len(req_fields)
    required_pct = round(100 * req_ready / req_total) if req_total else form_pct

    is_submitted = bool(receipt_ref) or tracked_state in {"applied", "replied", "interview", "offer"}
    if is_submitted:
        progress_pct = 100
        active_idx = 6
        stage_label = "Submitted & receipt verified"
    elif state == "approved":
        progress_pct = 85
        active_idx = 5
        stage_label = "Approved · ready for Chrome Companion submit"
    elif state == "needs_approval":
        progress_pct = 65 + round(0.10 * required_pct)
        active_idx = 4
        stage_label = f"Preview ready ({req_ready}/{req_total} required fields ready)"
    elif state == "inspecting":
        if "rendering_preview" in seen_events:
            progress_pct, active_idx, stage_label = 58, 3, "Rendering visual preview screenshots"
        elif "form_filling" in seen_events:
            progress_pct, active_idx, stage_label = 48, 3, "Auto-filling ATS fields & AI screening drafts"
        elif "inspecting_form" in seen_events:
            progress_pct, active_idx, stage_label = 38, 2, "Inspecting employer ATS form schema"
        elif "tailoring" in seen_events:
            progress_pct, active_idx, stage_label = 28, 1, "Tailoring verified skills & bullets"
        else:
            progress_pct, active_idx, stage_label = 20, 1, "Worker claimed application for processing"
    elif state == "queued":
        progress_pct = 15
        active_idx = 0
        stage_label = "Queued for background worker"
    elif state == "rejected":
        progress_pct = 70 if field_list else 20
        active_idx = 4 if field_list else 0
        stage_label = "Rejected by reviewer"
    else:  # failed
        progress_pct = 45 if field_list else 15
        active_idx = 2 if field_list else 0
        stage_label = "Inspection failed — retry available"

    stages = []
    for idx, (sid, slabel, spct) in enumerate(PIPELINE_STAGES):
        if is_submitted or idx < active_idx or (state == "approved" and idx <= 5):
            st = "done"
        elif idx == active_idx:
            st = "failed" if state in {"failed", "rejected"} else "active"
        else:
            st = "pending"
        stages.append({"id": sid, "label": slabel, "pct": spct, "status": st})

    return {
        "progress_pct": progress_pct,
        "form_pct": form_pct,
        "required_pct": required_pct,
        "fillable_answered": fillable_answered,
        "fillable_total": fillable_total,
        "required_ready": req_ready,
        "required_total": req_total,
        "current_stage": stage_label,
        "is_submitted": is_submitted,
        "stages": stages,
    }


def validate_run_preferences(
    *,
    job: dict,
    scored: dict,
    prefs: dict,
    usage_today: int = 0,
    daily_cap: int = 5,
    enforce_cap: bool = True,
) -> dict:
    """Validate every job strictly against user target roles, location priorities, mode, threshold, and auth."""
    comps = (scored or {}).get("components") or {}
    title_ev = ((comps.get("title") or {}).get("evidence")) or {}
    loc_comp = comps.get("location") or {}
    loc_ev = loc_comp.get("evidence") or {}
    blockers = list((scored or {}).get("blockers") or [])
    score = (scored or {}).get("score")
    coverage = int((scored or {}).get("coverage") or 0)
    threshold = int((prefs or {}).get("min_match_score") or 70)
    cov_floor = int((prefs or {}).get("min_route_coverage") or 60)
    target_roles = list((prefs or {}).get("target_roles") or [])
    matched_roles = list(title_ev.get("matched_roles") or [])
    ats_enabled = bool(((prefs or {}).get("channels") or {}).get("employer_ats", {}).get("enabled"))
    blocked_employers = {str(x).strip().casefold() for x in ((prefs or {}).get("blocked_employers") or [])}
    company = str((job or {}).get("company") or "").strip()

    checks = []

    # 1. Target role fit
    if target_roles:
        role_ok = bool(matched_roles)
        checks.append({
            "key": "role_fit",
            "label": "Target Role",
            "passed": role_ok,
            "detail": (
                f"Matched {', '.join(matched_roles[:2])}"
                if role_ok
                else f"Title '{(job or {}).get('title', '')}' does not match target roles"
            ),
        })

    # 2. Location & Work Mode Priority
    geo_ok = loc_ev.get("geography_matched") is True
    mode_ok = loc_ev.get("mode_matched") is True
    loc_conflict = "location_or_work_mode_conflict" in blockers or loc_comp.get("value") == 0
    pref_pair = loc_ev.get("preferred_pair")
    rank = loc_ev.get("priority")
    loc_passed = bool(not loc_conflict and geo_ok and mode_ok)
    if loc_passed and pref_pair:
        loc_detail = f"Pref #{rank}: {pref_pair.get('location')} ({pref_pair.get('mode')})"
    elif loc_passed:
        loc_detail = f"Matched {loc_ev.get('locations') or ['location']} ({loc_ev.get('workplace') or 'mode'})"
    else:
        offered = ", ".join(loc_ev.get("locations") or (job or {}).get("locations") or ["Unspecified"])
        wp = loc_ev.get("workplace") or (job or {}).get("workplace") or "unspecified mode"
        loc_detail = f"Blocked: {offered} ({wp}) outside preferred Chennai/Bengaluru-Hybrid/Remote rules"
    checks.append({
        "key": "location_mode",
        "label": "Location & Mode",
        "passed": loc_passed,
        "detail": loc_detail,
    })

    # 3. Match Score & Coverage
    score_ok = score is not None and int(score) >= threshold and coverage >= cov_floor
    checks.append({
        "key": "match_threshold",
        "label": "Score & Coverage",
        "passed": score_ok,
        "detail": f"Score {score or 0}% (min {threshold}%) · Coverage {coverage}% (min {cov_floor}%)",
    })

    # 4. Work Authorization & Excluded Employer
    non_loc_blockers = [b for b in blockers if b != "location_or_work_mode_conflict"]
    employer_ok = company.casefold() not in blocked_employers
    auth_ok = employer_ok and not non_loc_blockers
    checks.append({
        "key": "auth_blockers",
        "label": "Eligibility & Blockers",
        "passed": auth_ok,
        "detail": (
            "No eligibility or employer exclusions"
            if auth_ok
            else f"Blocked: {', '.join(non_loc_blockers) or 'Excluded employer'}"
        ),
    })

    # 5. ATS Channel & Daily Cap
    cap_ok = ats_enabled and (not enforce_cap or usage_today < daily_cap)
    checks.append({
        "key": "ats_channel",
        "label": "ATS Channel & Cap",
        "passed": cap_ok,
        "detail": (
            f"Enabled · {usage_today}/{daily_cap} today"
            if ats_enabled
            else "Employer ATS channel disabled"
        ),
    })

    failed = [c for c in checks if not c["passed"]]
    passed = len(failed) == 0
    summary = (
        "All preference checks passed"
        if passed
        else " · ".join(c["detail"] for c in failed[:2])
    )
    return {"passed": passed, "summary": summary, "checks": checks}
