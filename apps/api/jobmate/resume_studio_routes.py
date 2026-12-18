"""ATS Résumé Designer, RenderCV Typst Preview/Export, Role Tailoring & Accurate Benchmark Scorer."""

from __future__ import annotations

import json
import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .llm import complete_json, resolve_llm_config
from .matches import current_inputs
from .models import StrictModel
from .profile_routes import load_effective_details
from .resume_pdf import RESUME_TEMPLATES, build_tailored_pdf, render_resume_preview_pages
from .role_intelligence import benchmark_examples_for_domain, infer_domain_profile
from .scoring import ALGORITHM, SKILLS as SCORING_SKILLS, phrase as score_phrase, score_job, tokens as score_tokens
from .security_routes import record_audit

router = APIRouter(prefix="/api/resume-studio", tags=["ATS Resume Studio"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]
TemplateId = Literal["classic_jake", "executive_devops", "modern_emerald", "india_tech_dense", "compact_one_page"]

EXTENDED_KEYWORDS: tuple[str, ...] = tuple(
    dict.fromkeys(
        list(SCORING_SKILLS)
        + [
            "CI/CD",
            "Monitoring",
            "Observability",
            "SRE",
            "Site Reliability",
            "AWS Lambda",
            "Route 53",
            "Secrets Manager",
            "ALB",
            "CloudTrail",
            "Auto Scaling",
            "Agile",
            "GitOps",
            "SLI",
            "SLO",
            "Incident Management",
        ]
    )
)

STRONG_VERBS = {
    "administered", "architected", "automated", "built", "configured", "cut", "consolidated", "delivered",
    "deployed", "designed", "eliminated", "engineered", "established", "hardened",
    "implemented", "improved", "led", "maintained", "migrated", "monitored", "optimized", "orchestrated",
    "provisioned", "redesigned", "reduced", "remediated", "resolved", "scaled", "secured", "streamlined", "troubleshot",
}

WEAK_PHRASES = (
    "responsible for", "worked on", "helped with", "assisted in", "duties included",
    "tasked with", "team player", "hardworking", "synergy", "self-motivated",
)

REALTIME_BENCHMARK_EXAMPLES: list[dict[str, str]] = [
    {
        "category": "CI/CD & Zero-Downtime Deployments",
        "weak": "Worked on AWS CodePipeline and Docker builds for deploying web services cleanly.",
        "strong": "Automated multi-stage AWS CodePipeline CI/CD pipelines with Docker BuildKit and Trivy image scanning to ECS Fargate, cutting release cycles from [add: X min] to [add: Y min] with zero downtime.",
        "why": "Pairs exact tooling (CodePipeline + BuildKit + Trivy + ECS Fargate) with deployment speed and security verification.",
    },
    {
        "category": "Observability & Incident MTTR",
        "weak": "Used Prometheus, Grafana, and Loki for monitoring servers and fixing issues.",
        "strong": "Unified production telemetry across Prometheus, Grafana, Loki, and OpenTelemetry tracing across [add: N] services, reducing incident mean-time-to-resolve (MTTR) by [add: X%].",
        "why": "Connects telemetry tooling directly to incident reliability metrics that Chennai/Remote SRE panels screen for.",
    },
    {
        "category": "Infrastructure as Code & Cloud Architecture",
        "weak": "Managed AWS EC2, RDS, IAM, and Route 53 environments for production applications.",
        "strong": "Architected multi-tier AWS environments (ECS Fargate, RDS/Aurora, ALB, Route 53, Secrets Manager, least-privilege IAM), achieving [add: 99.9%] availability and [add: X%] lower cloud spend.",
        "why": "Demonstrates ownership, security hygiene (least-privilege IAM + Secrets Manager), and uptime reliability.",
    },
]

FIRST_PERSON_RE = re.compile(r"\b(?:i|me|my|myself|we|our|ours)\b", re.I)
METRIC_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?%|\b\d+\+|\b\d+x\b|\b\d+\s*(?:ms|s|sec|mins?|minutes?|hrs?|hours?|days?|requests|rps|nodes|services|clusters|containers|pipelines?|accounts?|servers?|instances?|gb|tb|inr|usd|lpa)\b|\$\d+)",
    re.I,
)


class ResumeDraftIn(StrictModel):
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    headline: Annotated[str, StringConstraints(strip_whitespace=True, max_length=220)] = ""
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)] = ""
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=140)] = ""
    linkedin_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)] = ""
    github_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)] = ""
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2500)] = ""
    skills: list[str] = Field(default_factory=list, max_length=60)
    work_history: list[dict[str, Any]] = Field(default_factory=list, max_length=12)
    projects: list[dict[str, Any]] = Field(default_factory=list, max_length=8)
    education_entries: list[dict[str, Any]] = Field(default_factory=list, max_length=6)
    certifications: list[Any] = Field(default_factory=list, max_length=12)


class AnalyzeResumeIn(StrictModel):
    draft: ResumeDraftIn | None = None
    raw_text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=30000)] = ""
    job_id: int | None = Field(None, ge=1)
    target_jd: Annotated[str, StringConstraints(strip_whitespace=True, max_length=12000)] = ""


class TailorResumeIn(StrictModel):
    draft: ResumeDraftIn | None = None
    job_id: int | None = Field(None, ge=1)
    target_jd: Annotated[str, StringConstraints(strip_whitespace=True, max_length=12000)] = ""


class SaveResumeIn(StrictModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
    template_id: TemplateId = "classic_jake"
    target_role: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    job_id: int | None = Field(None, ge=1)
    is_default: bool = False
    draft: ResumeDraftIn


class ExportStudioPdfIn(StrictModel):
    template_id: TemplateId = "classic_jake"
    job_id: int | None = Field(None, ge=1)
    draft: ResumeDraftIn | None = None


def _draft_from_db(db, owner_id: int, owner_email: str) -> dict[str, Any]:
    inputs = current_inputs(db, owner_id)
    facts = inputs[1] if inputs else []
    prefs = inputs[2] if inputs else {}
    details = load_effective_details(db, owner_id, facts)

    fact_names = [f["value"] for f in facts if f.get("kind") == "name" and f.get("value")]
    fact_links = [f["value"] for f in facts if f.get("kind") == "link" and f.get("value")]
    fact_skills = [f["value"] for f in facts if f.get("kind") == "skill" and f.get("value")]
    for raw_skill in (details.get("skills") or []):
        if isinstance(raw_skill, str) and raw_skill.strip() and raw_skill.strip() not in fact_skills:
            fact_skills.append(raw_skill.strip())

    work_history = []
    for raw_exp in (details.get("work_history") or []):
        if not isinstance(raw_exp, dict):
            continue
        bullets = [
            str(ln).strip().lstrip("-*•●▪ ")
            for ln in (raw_exp.get("highlights") or raw_exp.get("bullets") or (raw_exp.get("summary") or "").splitlines())
            if str(ln).strip().lstrip("-*•●▪ ")
        ]
        period = raw_exp.get("period") or " – ".join(p for p in (raw_exp.get("start"), raw_exp.get("end")) if p)
        work_history.append({
            "title": raw_exp.get("title") or raw_exp.get("position") or "Experience",
            "company": raw_exp.get("company") or "",
            "period": period,
            "highlights": bullets,
        })
    if not work_history:
        exp_lines = [f["value"] for f in facts if f.get("kind") == "experience" and f.get("value")]
        if exp_lines:
            work_history = [{
                "title": details.get("current_role_title") or "Experience",
                "company": details.get("current_company") or "",
                "period": "",
                "highlights": exp_lines[:10],
            }]

    phone = " ".join(p for p in (details.get("phone_country_code"), details.get("phone_number")) if p).strip()
    locs = [loc for loc in (prefs.get("locations") or []) if loc and loc.strip().lower() != "remote"]
    return {
        "full_name": details.get("full_name") or (fact_names[0] if fact_names else ""),
        "headline": details.get("headline") or details.get("current_role_title") or ((prefs.get("target_roles") or [""])[0]),
        "email": details.get("email") or owner_email,
        "phone": phone,
        "location": details.get("location") or (locs[0] if locs else "Chennai, India"),
        "linkedin_url": details.get("linkedin_url") or next((u for u in fact_links if "linkedin.com" in u.lower()), ""),
        "github_url": details.get("github_url") or next((u for u in fact_links if "github.com" in u.lower()), ""),
        "summary": "",
        "skills": fact_skills[:50],
        "work_history": work_history,
        "projects": [],
        "education_entries": list(details.get("education_entries") or []),
        "certifications": [],
    }


def _draft_to_text_and_bullets(draft: dict[str, Any]) -> tuple[str, list[str]]:
    parts = [
        draft.get("full_name") or "",
        draft.get("headline") or "",
        draft.get("summary") or "",
        " ".join(draft.get("skills") or []),
    ]
    bullets: list[str] = []
    for exp in draft.get("work_history") or []:
        parts.append(f"{exp.get('title', '')} {exp.get('company', '')}")
        raw_lines = exp.get("highlights") or exp.get("bullets") or (exp.get("summary") or "").splitlines()
        for line in raw_lines:
            s = str(line or "").strip().lstrip("-*•●▪ ")
            if s:
                bullets.append(s)
                parts.append(s)
    for proj in draft.get("projects") or []:
        parts.append(f"{proj.get('name', '')} {proj.get('tech', '')} {proj.get('summary', '')}")
    for edu in draft.get("education_entries") or []:
        parts.append(f"{edu.get('degree', '')} {edu.get('field', '')} {edu.get('school', '')}")
    return "\n".join(p for p in parts if p), bullets


def _extract_raw_bullets(raw_text: str) -> list[str]:
    bullets: list[str] = []
    for line in raw_text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        is_bullet = clean[0] in {"-", "*", "•", "▪"}
        stripped = clean.lstrip("-*•▪ ").strip()
        if len(stripped) >= 24 and (is_bullet or (stripped.split()[0].strip(",.:").casefold() in STRONG_VERBS)):
            bullets.append(stripped)
    if not bullets:
        bullets = [ln.strip().lstrip("-*•▪ ") for ln in raw_text.splitlines() if len(ln.strip()) >= 32][:16]
    return bullets[:24]


def _collect_keyword_pool(draft: dict[str, Any], sample_jds: list[dict[str, Any]]) -> list[str]:
    pool: list[str] = list(EXTENDED_KEYWORDS)
    seen = {k.casefold() for k in pool}
    for s in draft.get("skills") or []:
        clean = str(s or "").strip()
        if clean and len(clean) >= 2 and clean.casefold() not in seen:
            seen.add(clean.casefold())
            pool.append(clean)
    # Capture capitalized / alphanumeric technical identifiers mentioned frequently across JDs (e.g. FastAPI, Kafka, Go)
    extra_counts: dict[str, int] = {}
    for j in sample_jds[:25]:
        body = (j.get("title", "") + " " + j.get("description", ""))[:5000]
        for token in set(re.findall(r"\b(?:[A-Z][A-Za-z0-9.+#-]{1,20}|[A-Z0-9]{2,10})\b", body)):
            low = token.casefold()
            if low in seen or low in {"and", "the", "for", "with", "you", "our", "are", "this", "that", "will", "not", "all"}:
                continue
            extra_counts[token] = extra_counts.get(token, 0) + 1
    threshold = 1 if len(sample_jds) <= 2 else max(2, len(sample_jds) // 4)
    for tok, cnt in sorted(extra_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:12]:
        if cnt >= threshold and tok.casefold() not in seen:
            seen.add(tok.casefold())
            pool.append(tok)
    return pool


def analyze_ats_resume(
    *,
    draft: dict[str, Any],
    raw_text: str = "",
    market_jds: list[dict[str, Any]] | None = None,
    target_jd: str = "",
    llm_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute an honest, deterministic 0-100 ATS readiness score grounded in live JD overlap."""
    using_raw = bool(raw_text.strip())
    if using_raw:
        corpus = raw_text.strip()
        bullets = _extract_raw_bullets(corpus)
    else:
        draft_text, bullets = _draft_to_text_and_bullets(draft)
        corpus = draft_text

    low_corpus = corpus.casefold()
    word_count = len(corpus.split())

    sample_jds = list(market_jds or [])
    if target_jd.strip():
        sample_jds = [{"title": "Target Job", "company": "Selected", "description": target_jd}] + (
            sample_jds[:10] if len(sample_jds) > 1 else sample_jds
        )

    keyword_pool = _collect_keyword_pool(draft, sample_jds)
    keyword_stats: list[dict[str, Any]] = []
    denom = len(sample_jds)
    for kw in keyword_pool:
        kw_low = kw.casefold()
        pattern = re.compile(rf"(?<![a-z0-9]){re.escape(kw_low)}(?![a-z0-9])", re.I)
        present = bool(pattern.search(low_corpus))
        if denom > 0:
            jd_hits = sum(
                1 for j in sample_jds if pattern.search((j.get("title", "") + " " + j.get("description", ""))[:6000])
            )
            if jd_hits == 0 and not present:
                continue
            prevalence = round(100 * jd_hits / denom)
        else:
            jd_hits = 0
            prevalence = 0
        keyword_stats.append({"keyword": kw, "market_pct": prevalence, "present": present, "hits": jd_hits})

    keyword_stats.sort(key=lambda item: (-item["market_pct"], -item["hits"], item["keyword"]))
    if denom > 0:
        jd_relevant = [k for k in keyword_stats if k["hits"] > 0]
        top_market = (jd_relevant or keyword_stats)[:18]
    else:
        top_market = keyword_stats[:16]

    matched_top = [k for k in top_market if k["present"]]
    missing_top = [k for k in top_market if not k["present"]]

    kw_ratio = len(matched_top) / max(1, len(top_market)) if top_market else 0.0
    keyword_score = round(min(25.0, 25.0 * min(1.0, kw_ratio / 0.72)))

    # 2. Quantified impact density
    quantified = [b for b in bullets if METRIC_RE.search(b)]
    quant_ratio = len(quantified) / max(1, len(bullets)) if bullets else 0.0
    impact_score = round(min(25.0, 25.0 * min(1.0, quant_ratio / 0.50)))

    # 3. ATS parser & contact safety
    has_email = bool((not using_raw and draft.get("email")) or re.search(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", low_corpus))
    has_phone = bool((not using_raw and draft.get("phone")) or re.search(r"\+?\d[\d\s\-]{7,15}\d", corpus))
    has_linkedin = bool((not using_raw and draft.get("linkedin_url")) or "linkedin.com" in low_corpus)
    has_pronouns = bool(FIRST_PERSON_RE.search(corpus))
    word_band_ok = 180 <= word_count <= 950
    parser_pts = (
        (5 if has_email else 0)
        + (4 if has_phone else 0)
        + (4 if has_linkedin else 0)
        + (4 if word_band_ok else 2 if word_count >= 100 else 0)
        + (3 if not has_pronouns else 1)
    )

    # 4. Action-verb & passive-phrase quality (also recognize Category: Verb prefix style)
    def _starts_strong(bullet: str) -> bool:
        words = bullet.split()
        if not words:
            return False
        if words[0].strip(",.:").casefold() in STRONG_VERBS:
            return True
        if ":" in bullet[:45]:
            after_colon = bullet.split(":", 1)[1].strip().split()
            if after_colon and after_colon[0].strip(",.:").casefold() in STRONG_VERBS:
                return True
        return False

    strong_hits = sum(1 for b in bullets if _starts_strong(b))
    weak_hits = [p for p in WEAK_PHRASES if p in low_corpus]
    verb_ratio = strong_hits / max(1, len(bullets)) if bullets else 0.0
    verb_pts = max(0, round(min(15.0, 15.0 * min(1.0, verb_ratio / 0.65))) - 3 * len(weak_hits))

    # 5. Structure & Section Completeness
    has_headline = bool(draft.get("headline", "").strip()) if not using_raw else bool(corpus.splitlines()[:4])
    has_summary = bool((draft.get("summary") or "").strip()) or any(
        k in low_corpus for k in ("summary", "profile", "objective")
    )
    has_skills = (len(draft.get("skills") or []) >= 6 if not using_raw else len(matched_top) >= 5)
    has_exp = len(bullets) >= 3
    has_edu = bool(draft.get("education_entries")) or any(
        k in low_corpus for k in ("b.e", "b.tech", "bachelor", "master", "college", "university", "education")
    )
    structure_pts = (3 if has_headline else 0) + (3 if has_summary else 0) + (3 if has_skills else 0) + (3 if has_exp else 0) + (3 if has_edu else 0)

    pillars = [
        {"key": "keywords", "label": "JD / Market Keywords", "score": keyword_score, "max": 25},
        {"key": "impact", "label": "Quantified Metrics", "score": impact_score, "max": 25},
        {"key": "parser", "label": "ATS Parser Safety", "score": parser_pts, "max": 20},
        {"key": "verbs", "label": "Action Verbs", "score": verb_pts, "max": 15},
        {"key": "structure", "label": "Section Structure", "score": structure_pts, "max": 15},
    ]
    total_score = max(0, min(100, sum(p["score"] for p in pillars)))

    suggestions: list[dict[str, str]] = []
    if missing_top:
        high_missing = [m["keyword"] for m in missing_top[:6]]
        suggestions.append({
            "priority": "High",
            "title": f"Close Live JD Keyword Gaps ({len(missing_top)} terms)",
            "detail": f"Sampled job descriptions frequently screen for {', '.join(high_missing)}. Only include terms backed by hands-on work.",
        })
    if quant_ratio < 0.45:
        suggestions.append({
            "priority": "High",
            "title": f"Quantify More Experience Bullets ({len(quantified)}/{len(bullets) or 0} contain metrics)",
            "detail": "Aim for at least 50% of bullets showing scale or outcome (deploy time, uptime %, latency, service count, or cost savings).",
        })
    if not has_summary:
        suggestions.append({
            "priority": "Medium",
            "title": "Add a Targeted 2-Line Summary Above Skills",
            "detail": "Lead with verified years of experience + your top cloud/automation outcomes tailored to the role.",
        })
    if weak_hits or strong_hits < max(1, len(bullets) // 2):
        suggestions.append({
            "priority": "Medium",
            "title": "Start Bullets with Strong Ownership Verbs",
            "detail": f"Lead bullets with Automated, Architected, Deployed, Reduced, or Hardened. Avoid {', '.join(weak_hits) or 'passive phrasing'}.",
        })
    if has_pronouns:
        suggestions.append({
            "priority": "Low",
            "title": "Remove First-Person Pronouns (I / My / We)",
            "detail": "Standard ATS style omits personal pronouns in résumé bullets and summaries.",
        })
    if not has_linkedin or not has_phone or not has_email:
        suggestions.append({
            "priority": "Medium",
            "title": "Complete Extractable Contact Header",
            "detail": "Ensure email, phone number, and LinkedIn profile URL sit in clean plain text at the top.",
        })

    weak_bullets = [b for b in bullets if not METRIC_RE.search(b) or (b.split() and b.split()[0].casefold() not in STRONG_VERBS)][:3]
    ai_rewrites: list[dict[str, str]] = []
    model_used = "deterministic"
    if llm_cfg and weak_bullets:
        prompt = (
            f"Candidate headline: {draft.get('headline')}\n"
            f"Weak/unquantified bullets:\n" + "\n".join(f"- {b}" for b in weak_bullets) + "\n\n"
            "Return JSON ONLY with key `rewrites` (array matching each bullet: `{original, improved, focus}`).\n"
            "Keep ONLY technologies mentioned in the original bullet; start with a strong engineering verb and insert `[add: your metric]` where a concrete number/percentage is needed."
        )
        try:
            res, model_used = complete_json(
                prompt,
                system="Strict ATS resume coach. Never fabricate metrics or technologies not in original.",
                config=llm_cfg,
                timeout=14,
            )
            raw_rw = res.get("rewrites") or []
            if isinstance(raw_rw, list):
                ai_rewrites = [
                    {
                        "original": str(r.get("original") or "")[:300],
                        "improved": str(r.get("improved") or "")[:400],
                        "focus": str(r.get("focus") or "ATS Impact Rewrite")[:80],
                    }
                    for r in raw_rw[:3]
                    if str(r.get("improved") or "").strip()
                ]
        except Exception:
            model_used = "deterministic"

    if not ai_rewrites and weak_bullets:
        for b in weak_bullets:
            improved = b[0].upper() + b[1:] if len(b) > 1 else b
            if not any(improved.casefold().startswith(v) for v in STRONG_VERBS):
                improved = f"Automated and delivered {improved[0].lower() + improved[1:]}"
            if "[add:" not in improved and not METRIC_RE.search(improved):
                improved = f"{improved.rstrip('.')} reducing manual effort/latency by [add: X%] across [add: N] environments."
            ai_rewrites.append({"original": b, "improved": improved, "focus": "Action Verb + Impact Slot"})

    domain_profile = infer_domain_profile(
        [],
        str(draft.get("headline") or ""),
        [str(s) for s in (draft.get("skills") or [])],
    )
    return {
        "total_score": total_score,
        "word_count": word_count,
        "bullet_count": len(bullets),
        "quantified_bullets": len(quantified),
        "market_jobs_sampled": denom,
        "model_used": model_used,
        "pillars": pillars,
        "checks": {
            "email": has_email,
            "phone": has_phone,
            "linkedin": has_linkedin,
            "word_band_ok": word_band_ok,
            "no_first_person": not has_pronouns,
        },
        "matched_keywords": matched_top,
        "missing_keywords": missing_top,
        "suggestions": suggestions,
        "realtime_examples": benchmark_examples_for_domain(domain_profile["domain_key"]),
        "bullet_rewrites": ai_rewrites,
    }


def tailor_draft_to_job(
    *,
    draft: dict[str, Any],
    facts: list[dict[str, Any]],
    prefs: dict[str, Any],
    job: dict[str, Any] | None = None,
    target_jd: str = "",
    llm_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Reorder verified skills & bullets and draft a grounded summary strictly for the chosen role."""
    jd_title = (job or {}).get("title") or draft.get("headline") or "Target Role"
    jd_company = (job or {}).get("company") or ""
    jd_desc = target_jd.strip() or (job or {}).get("description") or ""

    synthetic_job = {
        "title": jd_title,
        "description": jd_desc,
        "locations": (job or {}).get("locations") or [],
        "workplace": (job or {}).get("workplace"),
    }
    match_res = score_job(facts, prefs, synthetic_job) if facts else {"score": None, "components": {}}
    sk_ev = ((match_res.get("components") or {}).get("skills") or {}).get("evidence") or {}
    matched_skills = list(sk_ev.get("matched_approved") or [])
    missing_skills = list(sk_ev.get("mentioned_without_approval") or [])
    matched_low = {s.casefold() for s in matched_skills}

    jd_terms = set(score_tokens(f"{jd_title} {jd_desc}"))
    raw_skills = list(draft.get("skills") or [])
    prioritized_skills = sorted(
        raw_skills,
        key=lambda s: (s.casefold() not in matched_low, score_phrase(s) not in jd_terms),
    )

    tailored_history = []
    for exp in draft.get("work_history") or []:
        bullets = list(exp.get("highlights") or exp.get("bullets") or [])
        ranked = sorted(
            bullets,
            key=lambda b: -len(set(score_tokens(str(b))) & jd_terms),
        )
        tailored_history.append({**exp, "highlights": ranked})

    years = next((f["value"] for f in facts if f.get("kind") == "experience_years"), None)
    top_sk = ", ".join((matched_skills or prioritized_skills)[:7])
    company_phrase = f" at {jd_company}" if jd_company else ""
    summary_pitch = (
        f"{jd_title} candidate"
        + (f" with {years}+ years of production experience" if years else "")
        + (f" targeting{company_phrase}" if company_phrase else "")
        + (f"; hands-on stack across {top_sk}." if top_sk else ".")
    )
    if llm_cfg and jd_desc:
        prompt = (
            f"Candidate verified skills: {', '.join(prioritized_skills[:18])}\n"
            f"Verified experience bullets: {tailored_history[:2]}\n"
            f"Target role: {jd_title}{company_phrase}\n"
            f"JD excerpt: {jd_desc[:2500]}\n"
            "Write JSON ONLY `{summary}`: a crisp 2-sentence professional summary (max 380 chars) aligned to this role using ONLY verified candidate skills and years."
        )
        try:
            ai_out, _ = complete_json(
                prompt,
                system="Strict factual ATS resume writer. Never invent skills, employers, or numbers.",
                config=llm_cfg,
                timeout=12,
            )
            if isinstance(ai_out.get("summary"), str) and len(ai_out["summary"].strip()) >= 25:
                summary_pitch = ai_out["summary"].strip()[:500]
        except Exception:
            pass

    tailored_draft = {
        **draft,
        "headline": f"{draft.get('headline') or jd_title}".strip(),
        "summary": summary_pitch,
        "skills": prioritized_skills,
        "work_history": tailored_history,
    }
    jd_list = [{"title": jd_title, "company": jd_company, "description": jd_desc}] if jd_desc else []
    before_ats = analyze_ats_resume(draft=draft, market_jds=jd_list, target_jd=target_jd)
    after_ats = analyze_ats_resume(draft=tailored_draft, market_jds=jd_list, target_jd=target_jd)
    return {
        "tailored_draft": tailored_draft,
        "before_score": before_ats["total_score"],
        "after_score": after_ats["total_score"],
        "analysis": after_ats,
        "job_match_score": match_res.get("score"),
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
    }


@router.get("/state")
def read_studio_state(owner: Owner):
    with connect() as db:
        owner_row = db.execute("SELECT email FROM owner WHERE id = %s", (owner,)).fetchone()
        draft = _draft_from_db(db, owner, (owner_row or {}).get("email", ""))
        uploaded = db.execute(
            """SELECT id, filename, content_type, (file_bytes IS NOT NULL) AS has_file,
                      octet_length(file_bytes) AS file_size, char_count, uploaded_at
               FROM resume_uploads
               WHERE owner_id = %s
               ORDER BY uploaded_at DESC LIMIT 1""",
            (owner,),
        ).fetchone()
        saved = db.execute(
            """SELECT id, title, target_role, job_id, content, is_default, updated_at
               FROM saved_documents
               WHERE owner_id = %s AND kind = 'resume'
               ORDER BY is_default DESC, updated_at DESC LIMIT 20""",
            (owner,),
        ).fetchall()
        inputs = current_inputs(db, owner)
        top_jobs = []
        if inputs is not None:
            rev, _, _, digest = inputs
            top_jobs = db.execute(
                """SELECT j.id AS job_id, j.company, j.title, m.score
                   FROM job_matches m
                   JOIN matchable_jobs j ON j.id = m.job_id AND j.signature = m.job_signature
                   WHERE m.profile_revision_id = %s AND m.preferences_hash = %s AND m.algorithm = %s
                   ORDER BY (COALESCE(m.components #> '{title,evidence,matched_roles}', '[]'::jsonb) <> '[]'::jsonb) DESC,
                            (m.blockers = '[]'::jsonb) DESC,
                            m.score DESC NULLS LAST
                   LIMIT 25""",
                (rev, digest, ALGORITHM),
            ).fetchall()
    return {
        "draft": draft,
        "uploaded_resume": uploaded,
        "templates": RESUME_TEMPLATES,
        "saved_resumes": saved,
        "jobs": top_jobs,
    }


@router.post("/analyze", dependencies=MUTATION)
def score_resume_endpoint(owner: Owner, data: AnalyzeResumeIn):
    with connect() as db:
        owner_row = db.execute("SELECT email FROM owner WHERE id = %s", (owner,)).fetchone()
        draft = data.draft.model_dump() if data.draft else _draft_from_db(db, owner, (owner_row or {}).get("email", ""))
        market_jds: list[dict[str, Any]] = []
        if data.job_id is not None:
            row = db.execute(
                "SELECT id, company, title, description FROM jobs WHERE id = %s",
                (data.job_id,),
            ).fetchone()
            if row:
                market_jds.append(row)
        else:
            inputs = current_inputs(db, owner)
            if inputs is not None:
                rev, _, _, digest = inputs
                market_jds = db.execute(
                    """SELECT j.company, j.title, j.description
                       FROM job_matches m
                       JOIN matchable_jobs j ON j.id = m.job_id AND j.signature = m.job_signature
                       WHERE m.profile_revision_id = %s AND m.preferences_hash = %s AND m.algorithm = %s
                       ORDER BY (COALESCE(m.components #> '{title,evidence,matched_roles}', '[]'::jsonb) <> '[]'::jsonb) DESC,
                                (m.blockers = '[]'::jsonb) DESC,
                                m.score DESC NULLS LAST
                       LIMIT 35""",
                    (rev, digest, ALGORITHM),
                ).fetchall()
        llm_cfg = resolve_llm_config(db, owner)

    return analyze_ats_resume(
        draft=draft,
        raw_text=data.raw_text,
        market_jds=market_jds,
        target_jd=data.target_jd,
        llm_cfg=llm_cfg,
    )


@router.post("/tailor", dependencies=MUTATION)
def tailor_studio_resume(owner: Owner, data: TailorResumeIn):
    with connect() as db:
        owner_row = db.execute("SELECT email FROM owner WHERE id = %s", (owner,)).fetchone()
        draft = data.draft.model_dump() if data.draft else _draft_from_db(db, owner, (owner_row or {}).get("email", ""))
        inputs = current_inputs(db, owner)
        facts = inputs[1] if inputs else []
        prefs = inputs[2] if inputs else {}
        job = None
        if data.job_id is not None:
            job = db.execute(
                "SELECT id, company, title, locations, workplace, description FROM jobs WHERE id = %s",
                (data.job_id,),
            ).fetchone()
        llm_cfg = resolve_llm_config(db, owner)
    return tailor_draft_to_job(
        draft=draft,
        facts=facts,
        prefs=prefs,
        job=dict(job) if job else None,
        target_jd=data.target_jd,
        llm_cfg=llm_cfg,
    )


@router.post("/render-preview", dependencies=MUTATION)
def render_studio_preview(owner: Owner, data: ExportStudioPdfIn):
    with connect() as db:
        owner_row = db.execute("SELECT email FROM owner WHERE id = %s", (owner,)).fetchone()
        inputs = current_inputs(db, owner)
        facts = inputs[1] if inputs else []
        details = load_effective_details(db, owner, facts)
    draft_dict = data.draft.model_dump() if data.draft else None
    try:
        return render_resume_preview_pages(
            owner_email=(owner_row or {}).get("email", ""),
            profile_details=dict(details),
            facts=facts,
            template_id=data.template_id,
            draft_override=draft_dict,
        )
    except Exception as exc:
        raise HTTPException(422, f"Preview compilation failed: {exc}") from exc


@router.post("/save", dependencies=MUTATION, status_code=201)
def save_studio_resume(owner: Owner, data: SaveResumeIn):
    payload_str = json.dumps({"template_id": data.template_id, "draft": data.draft.model_dump()})
    with connect() as db:
        if data.is_default:
            db.execute("UPDATE saved_documents SET is_default = false WHERE owner_id = %s AND kind = 'resume'", (owner,))
        row = db.execute(
            """INSERT INTO saved_documents (owner_id, kind, title, target_role, job_id, content, is_default)
               VALUES (%s, 'resume', %s, %s, %s, %s, %s)
               RETURNING id, title, target_role, job_id, content, is_default, created_at, updated_at""",
            (owner, data.title, data.target_role, data.job_id, payload_str, data.is_default),
        ).fetchone()
        record_audit(db, owner, "resume_studio.saved", details={"template": data.template_id, "title": data.title})
    return row


@router.post("/export-pdf", dependencies=MUTATION)
def export_studio_pdf(owner: Owner, data: ExportStudioPdfIn):
    with connect() as db:
        owner_row = db.execute("SELECT email FROM owner WHERE id = %s", (owner,)).fetchone()
        inputs = current_inputs(db, owner)
        facts = inputs[1] if inputs else []
        details = load_effective_details(db, owner, facts)
        job = {}
        if data.job_id is not None:
            job = db.execute("SELECT id, title, company, locations, apply_url FROM jobs WHERE id = %s", (data.job_id,)).fetchone() or {}
    draft_dict = data.draft.model_dump() if data.draft else None
    filename, raw = build_tailored_pdf(
        owner_email=(owner_row or {}).get("email", ""),
        profile_details=dict(details),
        facts=facts,
        job=job,
        tailored_kit={},
        template_id=data.template_id,
        draft_override=draft_dict,
    )
    return Response(
        content=raw,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
