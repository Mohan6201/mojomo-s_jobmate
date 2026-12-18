from __future__ import annotations

from collections import Counter
from decimal import Decimal
import hashlib
import math
import re

from .locations import countries_of, geography_match, location_key
from .resume import estimate_experience_months
from .roles import matching_targets

ALGORITHM = "match-v4:aws-domain-aware-v2"
WEIGHTS = {"embedding": 25, "skills": 25, "title": 15, "experience": 15,
           "location": 15, "salary": 5}
WORD = re.compile(r"[a-z0-9]+(?:[+#]+)?", re.I)
STOP = set("a an and are as at be for from in is it of on or that the to with you your".split())
SKILLS = (
    "ACM", "AKS", "ALB", "Ansible", "Argo Rollouts", "ArgoCD", "Aurora", "AWS", "Azure",
    "Azure DevOps", "Bash", "Bitbucket", "Boto3", "CI/CD", "CloudFormation", "CloudFront",
    "CloudWatch", "CodeBuild", "CodeCommit", "CodePipeline", "Datadog", "DevSecOps",
    "Docker", "DynamoDB", "EC2", "ECR", "ECS", "EKS", "FastAPI", "Fargate", "FinOps",
    "GCP", "Git", "GitHub Actions", "GitLab CI", "GKE", "Golang", "Grafana", "HAProxy",
    "Helm", "IAM", "Istio", "Java", "Jenkins", "Kafka", "Kubernetes", "Kustomize",
    "Lambda", "Linux", "Loki", "Microservices", "MySQL", "New Relic", "Nginx", "Node.js",
    "OpenShift", "OpenTelemetry", "PagerDuty", "PostgreSQL", "Prometheus", "Python",
    "RabbitMQ", "RDS", "React", "Redis", "REST API", "Route 53", "S3", "Secrets Manager",
    "Snowflake", "SonarQube", "Splunk", "SQL", "Terraform", "Terragrunt", "Trivy",
    "TypeScript", "Vault", "VPC", "Windows Server",
)
ALIASES = {
    "amazon web services": "aws",
    "aws iam": "iam",
    "amazon rds": "rds",
    "amazon cloudwatch": "cloudwatch",
    "application load balancer": "alb",
    "aws secrets manager": "secrets manager",
    "amazon route 53": "route 53",
    "route 53 dns records": "route 53",
    "amazon s3": "s3",
    "aws ec2": "ec2",
    "amazon ecs": "ecs",
    "amazon eks": "eks",
    "amazon cloudfront": "cloudfront",
    "aws fargate": "fargate",
    "amazon vpc": "vpc",
    "amazon dynamodb": "dynamodb",
    "amazon aurora": "aurora",
    "aws codepipeline": "codepipeline",
    "aws codebuild": "codebuild",
    "aws codecommit": "codecommit",
    "amazon ecr": "ecr",
    "aws acm": "acm",
    "aws certificate manager": "acm",
    "google cloud": "gcp",
    "google cloud platform": "gcp",
    "google kubernetes engine": "gke",
    "azure kubernetes service": "aks",
    "ado": "azure devops",
    "k8s": "kubernetes",
    "helm charts": "helm",
    "docker compose": "docker",
    "prometheus monitoring": "prometheus",
    "postgres": "postgresql",
    "go language": "golang",
    "cicd": "ci cd",
    "ci/cd": "ci cd",
    "continuous integration": "ci cd",
    "gh actions": "github actions",
    "gitlab ci cd": "gitlab ci",
    "shell": "bash",
    "shell scripting": "bash",
    "linux administration": "linux",
    "linux admin": "linux",
    "ecs fargate": "fargate",
    "aws lambda": "lambda",
    "site reliability engineer": "sre",
    "site reliability": "sre",
    "infrastructure as code": "terraform",
    "iac": "terraform",
    "india remote": "india",
    "remote india": "india",
    "united states": "usa",
}
AWS_SIGNALS = {
    "aws", "ec2", "ecs", "eks", "fargate", "iam", "rds", "s3", "codepipeline",
    "codebuild", "codecommit", "cloudwatch", "cloudfront", "route 53", "alb",
    "vpc", "lambda", "secrets manager", "ecr", "aurora", "dynamodb", "acm",
}
AZURE_SIGNALS = {"azure", "azure devops", "aks"}
GCP_SIGNALS = {"gcp", "gke"}
LEVELS = {"intern": 0, "junior": 1, "associate": 1, "mid": 2,
          "senior": 3, "staff": 4, "principal": 5, "lead": 4}
YEARS = r"(\d{1,2}(?:\.\d{1,2})?)"
POSTING_YEARS = re.compile(
    rf"(?m)(?:^|[•.!?;:]\s*|\b(?:minimum(?: of)?|at least|must have)\s+)"
    rf"{YEARS}(?:\s*[-–]\s*\d{{1,2}}(?:\.\d{{1,2}})?)?\+?\s+years?\s+(?:of\s+)?"
    r"(?:[a-z]+[ -]){0,5}experience\b", re.I)
VERIFIED_YEARS = re.compile(rf"^{YEARS}\s*(?:years?)?$", re.I)
MONEY = re.compile(
    r"\b(INR|USD|EUR|GBP|CAD|AUD|SGD)\s+(\d[\d,]{0,14}(?:\.\d{1,2})?)"
    r"(?:\s*[-–]\s*(?:\1\s+)?(\d[\d,]{0,14}(?:\.\d{1,2})?))?"
    r"\s*(?:per\s+(?:year|annum)|/\s*(?:year|yr)|annual(?:ly)?|p\.a\.)(?!\w)", re.I)


CANONICAL_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Cloud / DevOps / SRE", (
        "devops", "sre", "site reliability", "cloud", "platform engineer", "infrastructure",
        "kubernetes", "terraform", "aws", "azure", "gcp", "release engineer", "production engineer",
        "build engineer", "observability", "linux", "sysadmin", "systems engineer",
    )),
    ("Cybersecurity / AppSec", (
        "security", "appsec", "devsecops", "soc", "iam", "infosec", "zero trust",
        "penetration", "vulnerability", "cyber", "threat",
    )),
    ("Data / AI / ML", (
        "data engineer", "data scientist", "machine learning", "ml", "ai", "llm", "genai",
        "analytics", "mlops", "data analyst", "snowflake", "spark", "airflow", "dbt", "etl",
    )),
    ("Frontend / Design", (
        "frontend", "front-end", "front end", "react", "next.js", "ui engineer", "ux engineer",
        "design engineer", "angular", "vue", "typescript", "web designer", "product designer", "ux designer",
    )),
    ("Backend / Platform", (
        "backend", "back-end", "back end", "full stack", "fullstack", "software engineer",
        "software developer", "sde", "golang", "python engineer", "java developer", "distributed systems",
        "api engineer", "microservices", "database", "dba",
    )),
    ("Product / Leadership", (
        "product manager", "product owner", "program manager", "project manager",
        "engineering manager", "scrum master", "technical writer",
    )),
)


def classify_job_taxonomy(title: str, description: str = "") -> dict[str, str]:
    """Standardize raw ATS title and JD text into canonical LinkedIn-style Category & Seniority."""
    t_low = f" {(title or '').casefold()} "
    d_low = f" {(description or '')[:2000].casefold()} "

    if re.search(r"\b(intern|internship|graduate|trainee|apprentice)\b", t_low):
        seniority = "entry"
    elif re.search(r"\b(vp|vice president|director|head of|engineering manager|em|manager)\b", t_low):
        seniority = "management"
    elif re.search(r"\b(staff|principal|distinguished|architect|fellow|sr\.?\s*staff)\b", t_low):
        seniority = "staff"
    elif re.search(r"\b(sr\.?|senior|lead|iii|sde\s*3|sde-3|l5)\b", t_low):
        seniority = "senior"
    elif re.search(r"\b(jr\.?|junior|associate|entry|sde\s*1|sde-1|i)\b", t_low):
        seniority = "entry"
    else:
        seniority = "mid"

    category = "Engineering / Other"
    best_hits = 0
    for cat_name, keywords in CANONICAL_CATEGORIES:
        t_hits = sum(3 for kw in keywords if f" {kw} " in t_low or (len(kw) >= 4 and kw in t_low))
        d_hits = sum(1 for kw in keywords if kw in d_low)
        total_hits = t_hits + min(3, d_hits)
        if total_hits > best_hits:
            best_hits = total_hits
            category = cat_name

    return {"category": category, "seniority": seniority}


def phrase(value):
    normalized = " ".join(WORD.findall(value.casefold()))
    return ALIASES.get(normalized, normalized)


def contains(text, part):
    return bool(part) and f" {part} " in f" {text} "


def tokens(value):
    return [token for token in WORD.findall(value.lower()) if token not in STOP]


def vector(text):
    words = tokens(text)[:2500]
    values = Counter(words)
    values.update(f"{a} {b}" for a, b in zip(words, words[1:]))
    result = Counter()
    for term, frequency in values.items():
        key = hashlib.blake2b(term.encode(), digest_size=4).digest()
        slot = int.from_bytes(key, "little") % 1024
        result[slot] += (1 if key[-1] % 2 == 0 else -1) * (1 + math.log(frequency))
    return result


def cosine(left, right):
    magnitude = math.sqrt(sum(v * v for v in left.values()) * sum(v * v for v in right.values()))
    return max(0., min(1., sum(v * right[k] for k, v in left.items()) / magnitude)) if magnitude else None


def component(name, value, evidence):
    return {"weight": WEIGHTS[name], "value": None if value is None else round(value, 4),
            "evidence": evidence, "confidence": "unavailable" if value is None else
            ("estimate" if name in {"embedding", "skills", "title"} else "explicit")}


def skill_component(profile, description):
    approved = {}
    for fact in profile:
        if fact["kind"] == "skill":
            for skill in re.split(r"[,;|•]", fact["value"]):
                if key := phrase(skill):
                    approved.setdefault(key, skill.strip())
    catalog = {phrase(skill): skill for skill in SKILLS}
    catalog.update(approved)
    text = phrase(description)
    recognized = {
        key for key in catalog if contains(text, key) or any(
            alias_target == key and contains(text, alias) for alias, alias_target in ALIASES.items())
    }
    matched = sorted(recognized & approved.keys())
    missing = sorted(recognized - approved.keys())
    evidence = {"matched_approved": [approved[key] for key in matched],
                "mentioned_without_approval": [catalog[key] for key in missing]}
    if not recognized:
        val = None
    elif not matched:
        val = 0.0
    elif len(matched) == 1:
        val = min(0.55, 1.0 / (len(recognized) + 0.8)) if len(recognized) <= 2 else len(matched) / (len(recognized) + 1.0)
    else:
        depth_bonus = min(0.14, 0.02 * max(0, len(matched) - 3))
        val = min(1.0, (len(matched) / len(recognized)) + depth_bonus)
    return component("skills", val, evidence)


def infer_preferred_clouds(profile, preferences) -> set[str]:
    explicit = set()
    for role in (preferences.get("target_roles") or []):
        role_low = f" {phrase(str(role))} "
        for cloud in ("aws", "azure", "gcp"):
            if f" {cloud} " in role_low:
                explicit.add(cloud)
    if explicit:
        return explicit
    skill_keys = {phrase(f["value"]) for f in profile if f.get("kind") == "skill" and f.get("value")}
    aws_hits = len(skill_keys & AWS_SIGNALS)
    azure_hits = len(skill_keys & AZURE_SIGNALS)
    gcp_hits = len(skill_keys & GCP_SIGNALS)
    if aws_hits >= 2 and azure_hits == 0 and gcp_hits == 0:
        return {"aws"}
    if azure_hits >= 2 and aws_hits == 0 and gcp_hits == 0:
        return {"azure"}
    if gcp_hits >= 2 and aws_hits == 0 and azure_hits == 0:
        return {"gcp"}
    return set()


def title_component(title, preferences, *, preferred_clouds=None):
    target_roles = preferences.get("target_roles", [])
    if not target_roles:
        return component("title", None, {"title": title})
    job_words = set(tokens(phrase(title)))
    job_levels = sorted(LEVELS[word] for word in job_words if word in LEVELS)
    job_role = job_words - LEVELS.keys()
    matched_roles = matching_targets(title, target_roles, preferred_clouds=preferred_clouds)
    best = (-1, "")
    for role in target_roles:
        wanted = set(tokens(phrase(role)))
        levels = sorted(LEVELS[word] for word in wanted if word in LEVELS)
        wanted -= LEVELS.keys()
        similarity = len(wanted & job_role) / len(wanted | job_role) if wanted | job_role else 0.
        similarity = max(.85, similarity) if role in matched_roles else min(.4, similarity)
        if levels and job_levels:
            similarity *= max(.4, 1. - .2 * abs(levels[-1] - job_levels[-1]))
        if similarity > best[0]:
            best = (similarity, role)
    return component("title", best[0], {"title": title, "closest_target": best[1],
                                        "matched_roles": matched_roles})


def _infer_workplace(workplace, offered, description):
    if workplace:
        return workplace
    for value in offered:
        toks = set(tokens(value))
        if "remote" in toks:
            return "remote"
        if "hybrid" in toks:
            return "hybrid"
        if "onsite" in toks or "on site" in value.casefold():
            return "onsite"
    desc = description or ""
    if re.search(
        r"\bwork(?:ing)?\s*(?:mode|type|model|arrangement)\s*[:\-]\s*hybrid\b"
        r"|\bhybrid\s+(?:work(?:ing)?\s*(?:model|environment|arrangement)|work\b|mode\b|role\b|schedule\b|setup\b|position\b)"
        r"|\bwork\s+in\s+a\s+hybrid\b",
        desc,
        re.I,
    ):
        return "hybrid"
    if re.search(r"\b(?:fully\s+remote|remote[-\s]?first|100%\s+remote|work\s+from\s+home)\b", desc, re.I):
        return "remote"
    if re.search(r"\b(?:work\s*(?:mode|type|model|arrangement)\s*[:\-]\s*on[- ]?site|100%\s+on[- ]?site|on[- ]?site\s+only|in[- ]?office)\b", desc, re.I):
        return "onsite"
    if any(re.search(r"\bin[- ]?office\b", val, re.I) for val in offered):
        return "onsite"
    return None


def location_component(job, preferences):
    offered = job["locations"]
    workplace = _infer_workplace(job.get("workplace"), offered, job.get("description", ""))
    wanted = preferences.get("locations", [])
    modes = preferences.get("work_modes", [])
    allowed_countries = {c for loc in wanted for c in countries_of(location_key(loc))}
    for auth in (preferences.get("work_authorization") or []):
        if auth.get("status") == "authorized" and auth.get("country"):
            c_map = {"IN": "india", "US": "united states", "UK": "united kingdom", "GB": "united kingdom", "DE": "germany", "SE": "sweden", "ES": "spain", "IE": "ireland", "CA": "canada", "AU": "australia", "SG": "singapore"}
            mapped = c_map.get(str(auth["country"]).upper())
            if mapped:
                allowed_countries.add(mapped)
    mode_check = workplace in modes if modes and workplace else None
    geographic_check = geography_match(
        offered,
        wanted,
        workplace,
        allowed_countries=allowed_countries,
        title=job.get("title", ""),
        description=job.get("description", ""),
    )
    checks = [value for value in (mode_check, geographic_check) if value is not None]
    incomplete = bool(modes and mode_check is None or wanted and geographic_check is None)
    score = 0. if False in checks else 1. if checks and not incomplete else None
    evidence = {"locations": offered, "workplace": workplace, "preferred_locations": wanted,
                "preferred_modes": modes, "geography_matched": geographic_check, "mode_matched": mode_check}
    priorities = preferences.get("location_priorities", [])
    if priorities:
        if score == 0.:
            return component("location", 0., evidence)
        outcomes = []
        matched_office_ranks: list[tuple[int, dict]] = []
        for rank, pair in enumerate(priorities, 1):
            geo = geography_match(
                offered,
                [pair["location"]],
                workplace,
                allowed_countries=allowed_countries,
                title=job.get("title", ""),
                description=job.get("description", ""),
            )
            mode = workplace == pair["mode"] if workplace else None
            if geo is True and mode is True:
                weighted = max(0.75, 1.0 - 0.05 * (rank - 1))
                evidence.update(priority=rank, preferred_pair=pair, geography_matched=True, mode_matched=True)
                return component("location", weighted, evidence)
            if geo is True and workplace is None and pair["mode"] in {"hybrid", "onsite"}:
                matched_office_ranks.append((rank, pair))
            outcomes.append(False if False in (geo, mode) else None)
        # If city matches and BOTH hybrid and onsite are allowed for that city, an unspecified
        # workplace tag is safely office-compatible rather than leaving location unverified.
        if len({p["mode"] for _, p in matched_office_ranks}) >= 2:
            rank, pair = matched_office_ranks[-1]
            weighted = max(0.75, 1.0 - 0.05 * (rank - 1))
            evidence.update(priority=rank, preferred_pair=pair, geography_matched=True, mode_matched=True, inferred_office=True)
            return component("location", weighted, evidence)
        score = None if None in outcomes else 0.
        evidence.update(priority=None)
    return component("location", score, evidence)


def experience_component(profile, description):
    confirmed = []
    for fact in profile:
        if fact["kind"] in {"experience_years", "experience"}:
            if match := VERIFIED_YEARS.fullmatch(fact["value"].strip()):
                confirmed.append(Decimal(match[1]))
    if not confirmed:
        estimated_months = estimate_experience_months(profile)
        if estimated_months > 0:
            confirmed.append(Decimal(str(round(estimated_months / 12, 1))))
    candidates = {Decimal(match[1]) for match in POSTING_YEARS.finditer(description)}
    have = confirmed[0] if len(set(confirmed)) == 1 else None
    required = next(iter(candidates)) if len(candidates) == 1 else None
    score = min(1., float(have / required)) if have is not None and required and required > 0 else None
    evidence = {"confirmed_years": float(have) if have is not None else None,
                "posting_minimum_years": float(required) if required is not None else None}
    return component("experience", score, evidence)


def salary_component(description, preferences):
    floor = preferences.get("minimum_salary")
    choices = set()
    for match in MONEY.finditer(description):
        lower = Decimal(match[2].replace(",", ""))
        upper = Decimal((match[3] or match[2]).replace(",", ""))
        if lower > 0 and upper >= lower:
            choices.add((match[1].upper(), lower, upper))
    score = None
    evidence = {"preference": floor}
    if len(choices) == 1:
        currency, lower, upper = next(iter(choices))
        evidence.update(currency=currency, annual_min=float(lower), annual_max=float(upper))
        if floor and currency == floor["currency"]:
            score = 1. if lower >= floor["annual_amount"] else (
                0. if upper < floor["annual_amount"] else .5)
    return component("salary", score, evidence)


def score_job(profile, preferences, job):
    # Only approved, non-contact facts enter the local encoder.
    profile_text = " ".join(fact["value"] for fact in profile if fact["kind"] in {"skill", "experience", "education"})
    job_text = job["title"] + " " + job["description"]
    raw_cos = cosine(vector(profile_text), vector(job_text))
    emb_val = None if raw_cos is None else min(1.0, raw_cos / 0.22)
    preferred_clouds = infer_preferred_clouds(profile, preferences)
    components = {
        "embedding": component("embedding", emb_val,
                               {"encoder": "hashed-token-bigrams-1024-v1",
                                "raw_cosine": None if raw_cos is None else round(raw_cos, 4)}),
        "skills": skill_component(profile, job_text),
        "title": title_component(job["title"], preferences, preferred_clouds=preferred_clouds),
        "experience": experience_component(profile, job["description"]),
        "location": location_component(job, preferences),
        "salary": salary_component(job["description"], preferences),
    }
    known = [item for item in components.values() if item["value"] is not None]
    coverage = sum(item["weight"] for item in known)
    score = round(100 * sum(item["value"] * item["weight"] for item in known) / coverage) if coverage else None
    approved_skill_count = sum(1 for fact in profile if fact.get("kind") == "skill" and fact.get("value"))
    if (
        score is not None
        and approved_skill_count >= 3
        and components["skills"]["value"] is None
        and not components["skills"]["evidence"]["matched_approved"]
    ):
        # Prevent thin 1-2 sentence alert stubs with zero technical overlap from outscoring real matched JDs.
        score = min(score, 52)
    blockers = []
    if components["location"]["value"] == 0:
        blockers.append("location_or_work_mode_conflict")
    if components["salary"]["value"] == 0:
        blockers.append("published_salary_below_minimum")
    countries = {item["country"] for item in preferences.get("work_authorization", [])
                 if item["status"] == "requires_sponsorship"}
    locations = {phrase(value) for value in job["locations"]}
    if countries and re.search(r"\b(?:no visa sponsorship|(?:we )?(?:do not|cannot) (?:offer|provide|sponsor) (?:visa )?sponsorship)\b",
                               job["description"], re.I):
        if "US" in countries and any(contains(place, "usa") or contains(place, "united states") for place in locations):
            blockers.append("explicit_us_sponsorship_conflict")
        if "IN" in countries and any(contains(place, "india") for place in locations):
            blockers.append("explicit_india_sponsorship_conflict")
    matched = components["skills"]["evidence"]["matched_approved"]
    taxonomy = classify_job_taxonomy(job["title"], job["description"])
    job_corpus = phrase(job_text)
    avoid_list = [str(k).strip() for k in (preferences.get("avoid_keywords") or []) if str(k).strip()]
    for avoid in avoid_list:
        avoid_norm = phrase(avoid)
        if avoid_norm and (contains(job_corpus, avoid_norm) or avoid.casefold() in job_text.casefold()):
            blockers.append("avoid_keyword_conflict")
            break
    target_sen = [str(s).strip() for s in (preferences.get("target_seniorities") or []) if str(s).strip()]
    if target_sen and taxonomy["seniority"] not in target_sen:
        blockers.append("seniority_mismatch")
    target_cats = [str(c).strip() for c in (preferences.get("target_categories") or []) if str(c).strip()]
    if target_cats and taxonomy["category"] not in target_cats:
        blockers.append("category_mismatch")
    must_haves = [phrase(s) for s in (preferences.get("must_have_skills") or []) if phrase(s)]
    if must_haves:
        matched_norm = {phrase(m) for m in matched}
        if not any(contains(job_corpus, mh) or mh in matched_norm for mh in must_haves):
            blockers.append("missing_must_have_skill")
    if preferred_clouds:
        title_norm = phrase(job["title"])
        title_clouds = {c for c in ("aws", "azure", "gcp") if contains(title_norm, c) or (c == "azure" and contains(title_norm, "azure devops")) or (c == "gcp" and contains(title_norm, "gke"))}
        desc_has_aws = any(contains(job_corpus, sig) for sig in AWS_SIGNALS)
        desc_has_azure = any(contains(job_corpus, sig) for sig in AZURE_SIGNALS)
        desc_has_gcp = any(contains(job_corpus, sig) for sig in GCP_SIGNALS)
        if title_clouds and title_clouds.isdisjoint(preferred_clouds):
            blockers.append("cloud_provider_mismatch")
        elif "aws" in preferred_clouds and (desc_has_azure or desc_has_gcp) and not desc_has_aws:
            blockers.append("cloud_provider_mismatch")

    rationale = (f"Approved skills found: {', '.join(matched)[:250]}." if matched
                 else "No approved skill overlap was verified.")
    unknown = [name for name, item in components.items() if item["value"] is None]
    if unknown:
        rationale += " Unverified criteria: " + ", ".join(unknown) + "."
    if blockers:
        rationale += " Review blockers: " + ", ".join(blockers) + "."
    return {"score": score, "coverage": coverage, "components": components,
            "blockers": blockers, "rationale": rationale, "taxonomy": taxonomy}
