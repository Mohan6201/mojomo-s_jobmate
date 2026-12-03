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
SPECIALTIES = {"data", "database", "security", "network", "frontend", "backend", "mobile", "sales"}
JOB_TYPES = {"intern", "internship", "manager", "director", "head", "architect", "consultant"}


def role_parts(title):
    normalized = title.casefold()
    for pattern, replacement in ROLE_ALIASES:
        normalized = re.sub(pattern, replacement, normalized)
    for part in re.split(r"[/|;&]|\band\b", normalized):
        words = set(re.findall(r"[^\W_]+(?:[+#]+)?", part)) - QUALIFIERS
        if words & {"sre", "devops", "devsecops"} and not words & JOB_TYPES:
            words.add("engineer")
        if words:
            yield words


def role_matches(job, target):
    if (job & JOB_TYPES) != (target & JOB_TYPES):
        return False
    if (job & SPECIALTIES) - target:
        return False
    job_cloud, target_cloud = job & PROVIDERS, target & PROVIDERS
    if job_cloud and target_cloud and job_cloud.isdisjoint(target_cloud):
        return False
    wanted = target - PROVIDERS
    return bool(wanted) and wanted <= job


def matching_targets(title, targets):
    job_parts = list(role_parts(title))
    return [target for target in targets
            if any(role_matches(job, wanted) for wanted in role_parts(target) for job in job_parts)]
