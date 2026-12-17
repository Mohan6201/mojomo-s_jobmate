from __future__ import annotations

from typing import Any

DOMAIN_RULES = (
    (
        "cloud_devops",
        "DevOps, SRE & Cloud Infrastructure",
        {
            "devops", "sre", "site reliability", "cloud", "aws", "azure", "gcp",
            "kubernetes", "docker", "terraform", "ansible", "ci/cd", "infrastructure",
            "platform", "linux", "prometheus", "grafana", "helm",
        },
        ["CI/CD reliability", "infrastructure-as-code", "incident observability", "cloud security & IAM"],
    ),
    (
        "data_ai",
        "AI, ML & Data Engineering",
        {
            "data", "ml", "machine learning", "ai", "llm", "genai", "pytorch",
            "tensorflow", "spark", "airflow", "dbt", "snowflake", "rag", "analytics",
        },
        ["data pipeline SLAs", "model evaluation", "latency/throughput tuning", "feature reproducibility"],
    ),
    (
        "frontend_ui",
        "Frontend & Design Engineering",
        {
            "frontend", "react", "next.js", "typescript", "css", "tailwind", "ui",
            "ux", "accessibility", "design system", "animation", "vue", "angular",
        },
        ["Core Web Vitals & CLS", "accessible component systems", "state synchronization", "render performance"],
    ),
    (
        "security",
        "Cybersecurity & AppSec",
        {
            "security", "appsec", "devsecops", "soc", "iam", "pentest", "siem",
            "zero trust", "vulnerability", "compliance",
        },
        ["threat modeling", "least-privilege IAM", "vulnerability remediation", "incident response"],
    ),
    (
        "backend_fullstack",
        "Backend & Full-Stack Engineering",
        {
            "backend", "full stack", "fullstack", "software", "python", "java",
            "golang", "go", "node", "postgres", "microservices", "api", "distributed",
        },
        ["API latency & idempotency", "database indexing", "distributed failure modes", "service observability"],
    ),
    (
        "product_design",
        "Product & Design Leadership",
        {
            "product manager", "product owner", "ux designer", "product design",
            "roadmap", "figma", "user research", "growth",
        },
        ["prioritization frameworks", "experiment metrics", "cross-functional discovery", "outcome ownership"],
    ),
)


CURATED_BOARD_PACKS: dict[str, dict[str, Any]] = {
    "chennai_india_devops": {
        "id": "chennai_india_devops",
        "title": "Chennai & India Hybrid/Remote Tech (Verified)",
        "domain_key": "cloud_devops",
        "description": "robots.txt-verified Chennai & India engineering feeds (Contentstack, Tekion, ValGenesis, MongoDB, Zscaler, Zeta, Grafana, Twilio).",
        "boards": [
            {"source": "greenhouse", "board": "contentstack", "company": "Contentstack", "poll_interval_seconds": 300},
            {"source": "ashby", "board": "tekion", "company": "Tekion", "poll_interval_seconds": 300},
            {"source": "lever", "board": "valgenesis", "company": "ValGenesis", "poll_interval_seconds": 600},
            {"source": "lever", "board": "zeta", "company": "Zeta (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "mongodb", "company": "MongoDB (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "zscaler", "company": "Zscaler (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "grafanalabs", "company": "Grafana Labs (Remote)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "twilio", "company": "Twilio (Remote/India)", "poll_interval_seconds": 600},
        ],
    },
    "india_mncs_gcc": {
        "id": "india_mncs_gcc",
        "title": "India MNCs, GCCs & Product Hubs (Verified Direct ATS)",
        "domain_key": "cloud_devops",
        "description": "Verified direct career feeds for Salesforce India, Okta, Zscaler, Databricks, Stripe, Rubrik, Celonis, Coinbase, Samsara, LaunchDarkly, Paytm, Meesho, CRED, Zeta & Coupa.",
        "boards": [
            {"source": "workday", "board": "salesforce.wd12.myworkdayjobs.com|salesforce|External_Career_Site|India", "company": "Salesforce (India)", "poll_interval_seconds": 1200},
            {"source": "greenhouse", "board": "okta", "company": "Okta (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "zscaler", "company": "Zscaler (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "databricks", "company": "Databricks (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "stripe", "company": "Stripe (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "rubrik", "company": "Rubrik (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "celonis", "company": "Celonis (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "elastic", "company": "Elastic (India/Remote)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "coinbase", "company": "Coinbase (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "samsara", "company": "Samsara (India)", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "launchdarkly", "company": "LaunchDarkly (India)", "poll_interval_seconds": 900},
            {"source": "lever", "board": "paytm", "company": "Paytm (India)", "poll_interval_seconds": 900},
            {"source": "lever", "board": "meesho", "company": "Meesho (Bengaluru)", "poll_interval_seconds": 900},
            {"source": "lever", "board": "cred", "company": "CRED (Bengaluru)", "poll_interval_seconds": 900},
            {"source": "lever", "board": "zeta", "company": "Zeta (India)", "poll_interval_seconds": 600},
            {"source": "lever", "board": "coupa", "company": "Coupa (India)", "poll_interval_seconds": 900},
        ],
    },
    "remote_feeds_pack": {
        "id": "remote_feeds_pack",
        "title": "Free Global-Remote & India DevOps/SRE Feeds",
        "domain_key": "cloud_devops",
        "description": "Keyless live DevOps/SRE remote streams from Himalayas, Jobicy (India + DevOps), We Work Remotely RSS & Workable.",
        "boards": [
            {"source": "himalayas", "board": "devops", "company": "Himalayas DevOps Feed", "poll_interval_seconds": 900},
            {"source": "jobicy", "board": "india", "company": "Jobicy India Remote", "poll_interval_seconds": 900},
            {"source": "jobicy", "board": "devops", "company": "Jobicy DevOps Remote", "poll_interval_seconds": 900},
            {"source": "weworkremotely", "board": "remote-devops-sysadmin-jobs", "company": "WeWorkRemotely DevOps", "poll_interval_seconds": 900},
        ],
    },
    "cloud_devops": {
        "id": "cloud_devops",
        "title": "Cloud, DevOps & SRE Leaders",
        "domain_key": "cloud_devops",
        "description": "High-velocity engineering orgs posting SRE, Cloud, Platform & Infrastructure roles directly on Greenhouse/Ashby/Remotive.",
        "boards": [
            {"source": "greenhouse", "board": "gitlab", "company": "GitLab", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "cloudflare", "company": "Cloudflare", "poll_interval_seconds": 300},
            {"source": "greenhouse", "board": "datadog", "company": "Datadog", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "grafanalabs", "company": "Grafana Labs", "poll_interval_seconds": 600},
            {"source": "ashby", "board": "linear", "company": "Linear", "poll_interval_seconds": 600},
            {"source": "remotive", "board": "devops", "company": "Remotive DevOps", "poll_interval_seconds": 600},
        ],
    },
    "fullstack_product": {
        "id": "fullstack_product",
        "title": "Backend, Full-Stack & Frontend SaaS",
        "domain_key": "backend_fullstack",
        "description": "Modern SaaS leaders for Software, Backend, Frontend & Product Engineering roles.",
        "boards": [
            {"source": "greenhouse", "board": "stripe", "company": "Stripe", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "figma", "company": "Figma", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "vercel", "company": "Vercel", "poll_interval_seconds": 600},
            {"source": "remotive", "board": "software-dev", "company": "Remotive Software Dev", "poll_interval_seconds": 600},
        ],
    },
    "ai_data": {
        "id": "ai_data",
        "title": "AI, ML & Data Infrastructure",
        "domain_key": "data_ai",
        "description": "AI labs & data platform companies hiring ML, LLM & Data Engineers.",
        "boards": [
            {"source": "greenhouse", "board": "anthropic", "company": "Anthropic", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "databricks", "company": "Databricks", "poll_interval_seconds": 600},
            {"source": "greenhouse", "board": "scaleai", "company": "Scale AI", "poll_interval_seconds": 600},
            {"source": "remotive", "board": "data", "company": "Remotive Data", "poll_interval_seconds": 900},
        ],
    },
    "security_qa": {
        "id": "security_qa",
        "title": "Security, AppSec & Quality",
        "domain_key": "security",
        "description": "Security-first teams hiring DevSecOps, AppSec & QA automation engineers.",
        "boards": [
            {"source": "greenhouse", "board": "snyk", "company": "Snyk", "poll_interval_seconds": 900},
            {"source": "greenhouse", "board": "crowdstrike", "company": "CrowdStrike", "poll_interval_seconds": 900},
            {"source": "remotive", "board": "qa", "company": "Remotive QA", "poll_interval_seconds": 900},
        ],
    },
}


def infer_domain_profile(
    target_roles: list[str] | None = None,
    headline: str = "",
    skills: list[str] | None = None,
) -> dict[str, Any]:
    roles = [r.strip() for r in (target_roles or []) if r and r.strip()]
    corpus = " ".join(roles + [headline] + (skills or [])).casefold()
    best_key = "general"
    best_label = roles[0] if roles else "Personalized Career Radar"
    best_topics = ["system reliability", "measurable impact", "architecture trade-offs", "cross-team collaboration"]
    best_hits = 0

    for key, label, tokens, topics in DOMAIN_RULES:
        role_hits = sum(2 for tok in tokens if any(tok in r.casefold() for r in roles))
        skill_hits = sum(1 for tok in tokens if tok in corpus)
        total = role_hits + skill_hits
        if total > best_hits:
            best_hits = total
            best_key = key
            best_label = label
            best_topics = topics

    return {
        "domain_key": best_key,
        "domain_label": best_label,
        "target_roles": roles,
        "focus_topics": best_topics,
    }


def recommended_packs_for_user(
    target_roles: list[str] | None = None,
    headline: str = "",
    skills: list[str] | None = None,
) -> dict[str, Any]:
    profile = infer_domain_profile(target_roles, headline, skills)
    domain_key = profile["domain_key"]
    packs = []
    for pack in CURATED_BOARD_PACKS.values():
        recommended = (
            pack["domain_key"] == domain_key
            or (domain_key == "frontend_ui" and pack["id"] == "fullstack_product")
            or (domain_key == "product_design" and pack["id"] == "fullstack_product")
        )
        packs.append({**pack, "recommended": recommended})
    packs.sort(key=lambda p: (not p["recommended"], p["title"]))
    return {"profile": profile, "packs": packs}


def dynamic_interview_questions(
    job: dict[str, Any],
    matched_skills: list[str],
    missing_skills: list[str],
    domain_profile: dict[str, Any],
) -> list[dict[str, str]]:
    role_title = job.get("title") or "this role"
    company = job.get("company") or "the team"
    primary_skill = matched_skills[0] if matched_skills else (domain_profile["target_roles"][0] if domain_profile.get("target_roles") else "your core stack")
    secondary_skill = matched_skills[1] if len(matched_skills) > 1 else domain_profile["focus_topics"][0]
    gap_skill = missing_skills[0] if missing_skills else domain_profile["focus_topics"][1]
    topic_a, topic_b = domain_profile["focus_topics"][0], domain_profile["focus_topics"][-1]

    return [
        {
            "question": f"Walk through a real high-impact project or incident involving {primary_skill} and how it prepares you for {role_title} at {company}.",
            "tip": "Frame clearly: Baseline Problem -> Constraints -> Architecture/Action -> Quantified Outcome.",
        },
        {
            "question": f"How do you design {topic_a} and handle failure or scale bottlenecks when working with {secondary_skill}?",
            "tip": "Mention trade-offs, rollback/safety mechanisms, and how you verify production behavior.",
        },
        {
            "question": f"This role mentions {gap_skill}. How does your experience in {', '.join(matched_skills[:2]) or primary_skill} transfer cleanly, and how would you ramp fast?",
            "tip": "Anchor honestly in fundamentals you already own and cite adjacent production systems you've shipped.",
        },
        {
            "question": f"What standards do you enforce around {topic_b} across reviews, testing, and production releases?",
            "tip": f"Tie your answer back to collaborating across teams at a company like {company}.",
        },
    ]
