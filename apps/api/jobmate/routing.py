from __future__ import annotations

from datetime import timezone
from urllib.parse import urlsplit

REVISION = "route-v1"
MIN_COVERAGE = 60
CONTACT_WINDOW_DAYS = 21
ATS_HOSTS = {
    "greenhouse": {"job-boards.greenhouse.io", "boards.greenhouse.io"},
    "lever": {"jobs.lever.co", "jobs.eu.lever.co"},
    "ashby": {"jobs.ashbyhq.com"},
}
PORTAL_HOSTS = {
    "linkedin": {"www.linkedin.com", "linkedin.com"},
    "naukri": {"www.naukri.com", "naukri.com"},
    "internshala": {"internshala.com", "www.internshala.com"},
}


def allowed_destination(value, hosts):
    try:
        parsed = urlsplit(value or "")
    except ValueError:
        return None
    if parsed.scheme == "https" and parsed.netloc in hosts and parsed.path.strip("/"):
        return value
    return None


def decide(job, preferences, contacts, usage, already_applied, now):
    channels = preferences["channels"]
    threshold = preferences["min_match_score"]
    coverage_floor = preferences.get("min_route_coverage", MIN_COVERAGE)
    direct_url = allowed_destination(job["apply_url"], ATS_HOSTS.get(job["ats_type"], set()))
    publication = job.get("source_timestamp")
    kind = job.get("source_timestamp_kind")
    age = None
    if publication is not None and kind in {"first_published", "last_published"}:
        elapsed = (now - publication).total_seconds()
        if elapsed >= 0:
            age = elapsed / 86_400

    budgets = {}
    for channel, settings in sorted(channels.items()):
        applications = usage.get((channel, "application"), 0)
        outreach = usage.get((channel, "outreach"), 0)
        budgets[channel] = {
            "enabled": settings["enabled"],
            "application_limit": settings["daily_limit"],
            "application_used": applications,
            "outreach_limit": settings["outreach_limit"],
            "outreach_used": outreach,
        }

    def available(channel, task):
        budget = budgets.get(channel)
        return budget and budget["enabled"] and budget[f"{task}_used"] < budget[f"{task}_limit"]

    evidence = {
        "score": job["score"], "threshold": threshold, "coverage": job["coverage"],
        "minimum_coverage": coverage_floor, "blockers": job["blockers"], "ats_type": job["ats_type"],
        "has_verified_ats_url": direct_url is not None,
        "has_verified_referrer": any(contact["kind"] == "referrer" for contact in contacts),
        "has_verified_recruiter": any(contact["kind"] == "recruiter" for contact in contacts),
        "has_verified_portal": any(contact["kind"] == "portal" for contact in contacts),
        "source_timestamp": publication.astimezone(timezone.utc).isoformat() if publication else None,
        "source_timestamp_kind": kind, "publication_age_days": round(age, 2) if age is not None else None,
        "already_applied": already_applied, "approval_required": preferences["approval_required"],
        "action_budgets": budgets, "advisory_only": True,
    }

    def decision(strategy, reason, channel=None, destination=None, fallback=None):
        return {"strategy": strategy, "channel": channel, "reason": reason,
                "destination": destination, "fallback": fallback, "evidence": evidence}

    if not job["active"]:
        return decision("SKIP", "The posting is closed.")
    if already_applied:
        return decision("SKIP", "A confirmed application already exists for this company and role.")
    blocked = {value.strip().casefold() for value in preferences.get("blocked_employers", [])}
    if job["company"].strip().casefold() in blocked:
        return decision("SKIP", "The employer is excluded in your preferences.")
    if job["blockers"]:
        return decision("SKIP", "The match has eligibility blockers. Review the score breakdown.")
    if job["score"] is None or job["score"] < threshold:
        return decision("SKIP", "The job did not reach your match threshold.")
    if job["coverage"] < coverage_floor:
        return decision("SKIP", "There is not enough verified evidence to recommend an application route.")

    direct_available = bool(direct_url and available("employer_ats", "application"))
    fallback = ({"strategy": "DIRECT_ATS", "channel": "employer_ats", "destination": direct_url}
                if direct_available else None)
    if age is not None and age <= CONTACT_WINDOW_DAYS:
        for kind, strategy, reason in (
            ("referrer", "REFERRAL_FIRST", "A verified referrer is available for this recent posting."),
            ("recruiter", "EMAIL_RECRUITER", "A verified recruiter is available for this recent posting."),
        ):
            for contact in sorted(contacts, key=lambda item: (item["channel"] != "email", item["channel"])):
                if contact["kind"] == kind and available(contact["channel"], "outreach"):
                    return decision(strategy, reason, contact["channel"], fallback=fallback)
    if direct_available:
        return decision("DIRECT_ATS", "The employer ATS is verified, enabled, and within the daily cap.",
                        "employer_ats", direct_url)
    for contact in sorted(contacts, key=lambda item: item["channel"]):
        channel = contact["channel"]
        if contact["kind"] == "portal" and available(channel, "application"):
            url = allowed_destination(contact.get("destination"), PORTAL_HOSTS.get(channel, set()))
            if url:
                return decision("PORTAL_APPLY", "Use the verified portal link for a manual handoff.", channel, url)
    if direct_url is None and job["ats_type"] not in ATS_HOSTS:
        return decision(
            "SKIP",
            f"External board ({job['ats_type']}) — review and apply manually from Matches (auto-fill supports Greenhouse, Lever & Ashby).",
        )
    if direct_url is not None and not available("employer_ats", "application"):
        return decision("SKIP", "Employer ATS channel is disabled or daily ATS limit is reached.")
    return decision("SKIP", "No verified route is currently enabled and within its daily cap.")
