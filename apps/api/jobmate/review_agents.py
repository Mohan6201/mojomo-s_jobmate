CHECKS = {
    "eligibility": "Verify the eligibility conflicts before applying.",
    "skill_evidence": "Identify one approved project that demonstrates a requested skill.",
    "missing_information": "Verify requirements that the posting does not disclose.",
    "route": "Read the recommended route and confirm the employer’s requirements.",
    "form": "Review an employer form preview before preparing answers.",
}


def fit_agent(match):
    components = match["components"]
    skills = components.get("skills", {}).get("evidence", {}).get("matched_approved", [])
    return {
        "score": match["score"], "coverage": match["coverage"], "verified_skills": skills,
        "unverified": [key for key, value in components.items() if value["value"] is None],
        "blockers": match["blockers"], "rationale": match["rationale"],
    }


def route_agent(match):
    route = match.get("route") or {}
    return {"strategy": route.get("strategy"), "reason": route.get("reason"),
            "can_preview": route.get("strategy") == "DIRECT_ATS"}


def review_agent(fit, route):
    checks = []
    if fit["blockers"]:
        checks.append("eligibility")
    if fit["verified_skills"]:
        checks.append("skill_evidence")
    if fit["unverified"]:
        checks.append("missing_information")
    checks.append("route")
    if route["can_preview"]:
        checks.append("form")
    return checks
