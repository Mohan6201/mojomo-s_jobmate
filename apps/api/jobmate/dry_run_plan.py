import re
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

from .routing import ATS_HOSTS, allowed_destination

MAX_FIELDS = 60
PROFILE_LABELS = {
    "full name": "name", "name": "name", "email": "email", "email address": "email",
    "e-mail": "email", "phone": "phone", "phone number": "phone", "telephone": "phone",
}
TOTAL_EXPERIENCE_LABELS = {"total experience years", "total experience in years", "total years of experience"}
DECIMAL_TEXT = re.compile(r"[+-]?\d{1,4}(?:\.\d{1,6})?")
REVIEW_ONLY = {"hidden", "password", "submit", "button", "reset", "image", "file",
               "checkbox", "radio", "select", "textarea"}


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


def propose(fields, facts, preferences=None):
    prefs = preferences or {}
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
    result = []
    for index, field in enumerate(fields[:MAX_FIELDS], start=1):
        label = field["label"].strip().rstrip("*:").strip()
        kind = PROFILE_LABELS.get(label.casefold())
        proposed = values.get(kind) if kind and field["type"] not in REVIEW_ONLY else None
        adjustment = None
        label_words = " ".join(re.findall(r"[a-z]+", label.casefold()))
        answer_key = answer_fields.get(label.casefold().rstrip("?"))
        if prefs.get("reuse_answers") and answer_key and field["type"] in {"text", "textarea"}:
            proposed = prefs.get(answer_key, "").strip() or None
            kind = "saved_preference"
        if field["type"] == "number" and label_words in TOTAL_EXPERIENCE_LABELS:
            kind = "experience_years"
            proposed, adjustment = experience_proposal(values.get(kind), field)
        result.append({"id": str(index), "label": label or "Unlabeled field",
                       "type": field["type"], "required": field["required"],
                       "source": kind if proposed is not None else None, "proposal": proposed,
                       **({"adjustment": adjustment} if adjustment else {})})
    return result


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
