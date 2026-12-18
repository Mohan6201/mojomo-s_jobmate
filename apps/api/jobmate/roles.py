"""Identify saved target roles from job titles."""

import re

ROLE_ALIASES = (
    (r"\bsite reliability (?:engineers?|engineering)\b", "sre engineer"),
    (r"\bsre\b(?! engineer)", "sre engineer"),
    (r"\bdev[ -]?ops\b", "devops"),
    (r"\bdev[ -]?sec[ -]?ops\b", "devsecops"),
    (r"\b(?:engineers|engineering|eng)\b", "engineer"),
    (r"\barchitects\b", "architect"),
    (r"\bamazon web services\b", "aws"),
    (r"\bgoogle cloud(?: platform)?\b", "gcp"),
)
PROVIDERS = {"aws", "azure", "gcp"}
QUALIFIERS = {
    "sr", "senior", "jr", "junior", "associate", "staff", "principal", "lead",
    "mid", "level", "remote", "hybrid", "onsite", "contract", "permanent",
    "i", "ii", "iii", "iv", "1", "2", "3", "4",
}
HARD_SPECIALTIES = {
    "dba", "atlassian", "jira", "confluence", "salesforce", "servicenow", "sap", "oracle",
    "workday", "erp", "crm", "sales", "presales", "qa", "sdet", "support", "helpdesk",
    "desktop", "mainframe", "embedded", "firmware", "blockchain", "game",
    "procurement", "recruiting", "recruiter", "talent", "marketing", "finance", "legal", "hr", "accounting",
}
SPECIALTIES = HARD_SPECIALTIES | {
    "data", "database", "security", "network", "frontend", "backend", "mobile", "ios", "android",
}
JOB_TYPES = {"intern", "internship", "manager", "director", "head", "architect", "consultant"}
ROLE_NOUNS = {"engineer", "developer", "architect", "manager", "director", "consultant", "specialist", "administrator"}


def role_parts(title, *, inherit_role_noun: bool = False):
    normalized = title.casefold()
    for pattern, replacement in ROLE_ALIASES:
        normalized = re.sub(pattern, replacement, normalized)
    raw_parts = []
    for part in re.split(r"[/|;&]|\band\b", normalized):
        words = set(re.findall(r"[^\W_]+(?:[+#]+)?", part)) - QUALIFIERS
        if words & {"sre", "devops", "devsecops"} and not words & JOB_TYPES:
            words.add("engineer")
        if words:
            raw_parts.append(words)
    if inherit_role_noun and len(raw_parts) > 1:
        trailing_nouns = raw_parts[-1] & ROLE_NOUNS
        if trailing_nouns:
            for words in raw_parts:
                if not (words & ROLE_NOUNS):
                    words.update(trailing_nouns)
    yield from raw_parts


def role_matches(job, target, preferred_clouds=None):
    if (job & JOB_TYPES) != (target & JOB_TYPES):
        return False
    if (job & SPECIALTIES) - target:
        return False
    job_cloud, target_cloud = job & PROVIDERS, target & PROVIDERS
    if job_cloud and target_cloud and job_cloud.isdisjoint(target_cloud):
        return False
    if job_cloud and not target_cloud and preferred_clouds and job_cloud.isdisjoint(preferred_clouds):
        return False
    wanted = target - PROVIDERS
    return bool(wanted) and wanted <= job


def matching_targets(title, targets, *, preferred_clouds=None):
    job_parts = list(role_parts(title))
    title_hard_specialties = {w for part in job_parts for w in (part & HARD_SPECIALTIES)}
    explicit_clouds = set(preferred_clouds or ())
    for target in targets or ():
        for part in role_parts(target, inherit_role_noun=True):
            explicit_clouds.update(part & PROVIDERS)
    matched = []
    for target in (targets or ()):
        target_parts = list(role_parts(target, inherit_role_noun=True))
        if not any(
            role_matches(job, wanted, preferred_clouds=explicit_clouds)
            and not (title_hard_specialties - wanted)
            for wanted in target_parts
            for job in job_parts
        ):
            continue
        matched.append(target)
    return matched
