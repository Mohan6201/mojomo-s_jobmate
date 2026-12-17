"""Publication-grade ATS PDF & PNG résumé engine powered by RenderCV + Typst."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any
from urllib.parse import urlsplit

from fpdf import FPDF

os.environ.setdefault("XDG_CACHE_HOME", tempfile.gettempdir())
os.environ.setdefault("HOME", tempfile.gettempdir())

_UNICODE_MAP = str.maketrans(
    {
        "\u2014": "-",
        "\u2013": "-",
        "\u2212": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u00b7": "|",
        "\u2026": "...",
        "\u00a0": " ",
    }
)


def _latin(value: Any) -> str:
    text = str(value or "").translate(_UNICODE_MAP)
    text = " ".join(text.split())
    return text.encode("latin-1", "replace").decode("latin-1")


def _safe_filename(company: str, title: str) -> str:
    base = f"{company}_{title}" if company or title else "Tailored_Resume"
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("_")[:72]
    return f"{cleaned or 'Tailored_Resume'}.pdf"


RESUME_TEMPLATES: list[dict[str, str]] = [
    {
        "id": "classic_jake",
        "rendercv_theme": "sb2nov",
        "name": "Jake's / sb2nov Engineering",
        "tag": "RenderCV · 99% ATS",
        "description": "MIT/Big-Tech sb2nov Typst layout with crisp section rules, right-aligned dates, and native selectable PDF text.",
    },
    {
        "id": "executive_devops",
        "rendercv_theme": "engineeringclassic",
        "name": "Engineering Classic Lead",
        "tag": "RenderCV · Senior/SRE",
        "description": "Left-aligned executive engineering header and clear leadership hierarchy built with RenderCV Typst typography.",
    },
    {
        "id": "modern_emerald",
        "rendercv_theme": "moderncv",
        "name": "ModernCV Clean Slate",
        "tag": "RenderCV · Clean",
        "description": "Balanced ModernCV typographic layout with clean accent section bars and structured skills.",
    },
    {
        "id": "india_tech_dense",
        "rendercv_theme": "engineeringresumes",
        "name": "EngineeringResumes Stack-First",
        "tag": "RenderCV · India/Global",
        "description": "Industry-standard EngineeringResumes Typst format leading with categorized stack right above experience.",
    },
    {
        "id": "compact_one_page",
        "rendercv_theme": "harvard",
        "name": "Harvard Compact 1-Pager",
        "tag": "RenderCV · 1-Page Dense",
        "description": "Dense Harvard Typst template tuned with clean optical margins to fit 4-8 years cleanly on one page.",
    },
]

_THEME_MAP = {t["id"]: t["rendercv_theme"] for t in RESUME_TEMPLATES}


def _categorize_skills(skills: list[str]) -> list[tuple[str, list[str]]]:
    buckets: dict[str, list[str]] = {
        "Cloud & Infrastructure": [],
        "Containers, Orchestration & CI/CD": [],
        "Observability & Security": [],
        "Languages, Data & Systems": [],
    }
    for skill in skills:
        low = skill.casefold()
        if any(k in low for k in ("aws", "azure", "gcp", "terraform", "cloudformation", "ec2", "s3", "route 53", "cloudfront", "alb", "vpc", "iam", "lambda", "fargate", "rds")):
            buckets["Cloud & Infrastructure"].append(skill)
        elif any(k in low for k in ("docker", "kubernetes", "k8s", "eks", "ecs", "ecr", "helm", "argocd", "jenkins", "codepipeline", "codebuild", "github actions", "bitbucket", "buildkit", "ansible", "ci/cd", "istio")):
            buckets["Containers, Orchestration & CI/CD"].append(skill)
        elif any(k in low for k in ("prometheus", "grafana", "loki", "tempo", "opentelemetry", "cloudwatch", "trivy", "secrets manager", "openvpn", "datadog", "sonarqube", "vault")):
            buckets["Observability & Security"].append(skill)
        else:
            buckets["Languages, Data & Systems"].append(skill)
    return [(label, vals) for label, vals in buckets.items() if vals]


def _extract_username(url: str, host_hint: str) -> str:
    raw = (url or "").strip()
    if not raw or host_hint not in raw.casefold():
        return ""
    parsed = urlsplit(raw if "://" in raw else f"https://{raw}")
    parts = [p for p in parsed.path.split("/") if p]
    if host_hint == "linkedin" and len(parts) >= 2 and parts[0] in {"in", "pub"}:
        return parts[1][:80]
    if parts:
        return parts[-1][:80]
    return ""


def _clean_md_text(value: str) -> str:
    text = " ".join(str(value or "").replace("\u2022", "-").split())
    return text.strip()


def _resolve_resume_fields(
    *,
    owner_email: str,
    profile_details: dict[str, Any] | None = None,
    facts: list[dict[str, Any]] | None = None,
    job: dict[str, Any] | None = None,
    tailored_kit: dict[str, Any] | None = None,
    draft_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    details = dict(profile_details or {})
    if draft_override:
        for k, v in draft_override.items():
            if v is not None and v != "":
                details[k] = v
    facts = facts or []
    job = job or {}
    kit = tailored_kit or {}

    fact_names = [f["value"] for f in facts if f.get("kind") == "name" and f.get("value")]
    fact_links = [f["value"] for f in facts if f.get("kind") == "link" and f.get("value")]
    fact_skills = [f["value"] for f in facts if f.get("kind") == "skill" and f.get("value")]
    if details.get("skills"):
        merged: list[str] = []
        for raw_skill in details.get("skills") or []:
            if isinstance(raw_skill, str) and raw_skill.strip() and raw_skill.strip() not in merged:
                merged.append(raw_skill.strip())
        for fs in fact_skills:
            if fs not in merged:
                merged.append(fs)
        fact_skills = merged
    fact_bullets = [f["value"] for f in facts if f.get("kind") == "experience" and f.get("value")]

    phone = details.get("phone") or " ".join(
        p for p in (details.get("phone_country_code"), details.get("phone_number")) if p
    ).strip()
    full_name = (
        details.get("full_name")
        or " ".join(p for p in (details.get("first_name"), details.get("last_name")) if p).strip()
        or (fact_names[0] if fact_names else "Candidate Profile")
    )
    headline = details.get("headline") or details.get("current_role_title") or job.get("title") or ""
    email = (details.get("email") or owner_email or "").strip()
    linkedin_url = (details.get("linkedin_url") or next((u for u in fact_links if "linkedin.com" in u.lower()), "")).strip()
    github_url = (details.get("github_url") or next((u for u in fact_links if "github.com" in u.lower()), "")).strip()
    location = (details.get("location") or "").strip()
    summary = (kit.get("summary_pitch") or details.get("summary") or "").strip()

    work_history = list(details.get("work_history") or [])
    if not work_history and fact_bullets:
        work_history = [
            {
                "title": headline or "Experience Highlights",
                "company": details.get("current_company") or "Production Experience",
                "period": "",
                "highlights": fact_bullets[:10],
            }
        ]

    projects = list(details.get("projects") or [])
    education = list(details.get("education_entries") or [])
    if not education:
        edu_facts = [f["value"] for f in facts if f.get("kind") == "education" and f.get("value")]
        if edu_facts:
            education = [{"degree": ef} for ef in edu_facts[:4]]

    return {
        "full_name": full_name,
        "headline": headline,
        "email": email,
        "phone": phone,
        "location": location,
        "linkedin_url": linkedin_url,
        "github_url": github_url,
        "summary": summary,
        "skills": fact_skills,
        "work_history": work_history,
        "projects": projects,
        "education": education,
        "certifications": list(details.get("certifications") or []),
    }


def _to_rendercv_payload(resolved: dict[str, Any], template_id: str) -> dict[str, Any]:
    theme = _THEME_MAP.get(template_id, "sb2nov")
    cv: dict[str, Any] = {
        "name": _clean_md_text(resolved["full_name"]) or "Candidate",
    }
    if resolved["headline"]:
        cv["headline"] = _clean_md_text(resolved["headline"])
    if resolved["location"]:
        cv["location"] = _clean_md_text(resolved["location"])
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", resolved["email"]):
        cv["email"] = resolved["email"]

    custom_connections: list[dict[str, str]] = []
    phone_raw = (resolved["phone"] or "").strip()
    if phone_raw:
        normalized_phone = re.sub(r"[^\d+]", "", phone_raw)
        if re.fullmatch(r"\+\d{9,15}", normalized_phone):
            cv["phone"] = normalized_phone
        else:
            custom_connections.append({"fontawesome_icon": "phone", "placeholder": _clean_md_text(phone_raw)})

    socials: list[dict[str, str]] = []
    li_user = _extract_username(resolved["linkedin_url"], "linkedin")
    if li_user:
        socials.append({"network": "LinkedIn", "username": li_user})
    elif resolved["linkedin_url"].startswith("https://"):
        custom_connections.append({"fontawesome_icon": "linkedin", "placeholder": "LinkedIn", "url": resolved["linkedin_url"]})

    gh_user = _extract_username(resolved["github_url"], "github")
    if gh_user:
        socials.append({"network": "GitHub", "username": gh_user})
    elif resolved["github_url"].startswith("https://"):
        custom_connections.append({"fontawesome_icon": "github", "placeholder": "GitHub", "url": resolved["github_url"]})

    if socials:
        cv["social_networks"] = socials
    if custom_connections:
        cv["custom_connections"] = custom_connections

    sections: dict[str, list[Any]] = {}
    if resolved["summary"]:
        sections["summary"] = [_clean_md_text(resolved["summary"])]

    skills_entries = [
        {"label": category, "details": ", ".join(_clean_md_text(v) for v in vals)}
        for category, vals in _categorize_skills(resolved["skills"])
    ]

    if template_id == "india_tech_dense" and skills_entries:
        sections["technical_skills"] = skills_entries

    if resolved["work_history"]:
        exp_entries = []
        for exp in resolved["work_history"][:8]:
            raw_lines = exp.get("highlights") or exp.get("bullets") or (exp.get("summary") or "").splitlines()
            bullets = [
                _clean_md_text(str(b).lstrip("-*•●▪ "))
                for b in raw_lines
                if _clean_md_text(str(b).lstrip("-*•●▪ "))
            ]
            entry: dict[str, Any] = {
                "company": _clean_md_text(exp.get("company") or "Engineering Team"),
                "position": _clean_md_text(exp.get("title") or exp.get("position") or "Engineer"),
            }
            period = exp.get("period") or " – ".join(p for p in (exp.get("start"), exp.get("end")) if p)
            if period:
                entry["date"] = _clean_md_text(period)
            if exp.get("location"):
                entry["location"] = _clean_md_text(exp["location"])
            if not bullets and exp.get("summary"):
                entry["summary"] = _clean_md_text(exp["summary"])
            if bullets:
                entry["highlights"] = bullets[:10]
            exp_entries.append(entry)
        sections["experience"] = exp_entries

    if resolved["projects"]:
        proj_entries = []
        for proj in resolved["projects"][:6]:
            highlights = [
                _clean_md_text(str(h).lstrip("-*• "))
                for h in (proj.get("highlights") or [])
                if _clean_md_text(str(h).lstrip("-*• "))
            ]
            item: dict[str, Any] = {
                "name": _clean_md_text(proj.get("name") or "Project"),
            }
            if proj.get("tech") or proj.get("summary"):
                item["summary"] = _clean_md_text(
                    " — ".join(p for p in (proj.get("tech"), proj.get("summary")) if p)
                )
            if highlights:
                item["highlights"] = highlights
            proj_entries.append(item)
        if proj_entries:
            sections["projects"] = proj_entries

    if template_id != "india_tech_dense" and skills_entries:
        sections["skills"] = skills_entries

    if resolved["education"]:
        edu_entries = []
        for edu in resolved["education"][:5]:
            entry: dict[str, Any] = {
                "institution": _clean_md_text(edu.get("school") or edu.get("institution") or "University"),
                "area": _clean_md_text(edu.get("field") or edu.get("area") or edu.get("degree") or "Computer Science"),
            }
            if edu.get("degree"):
                entry["degree"] = _clean_md_text(edu["degree"])
            if edu.get("year") or edu.get("date"):
                entry["date"] = _clean_md_text(edu.get("year") or edu.get("date"))
            if edu.get("location"):
                entry["location"] = _clean_md_text(edu["location"])
            edu_entries.append(entry)
        if edu_entries:
            sections["education"] = edu_entries

    if resolved["certifications"]:
        certs = [_clean_md_text(str(c)) for c in resolved["certifications"] if _clean_md_text(str(c))]
        if certs:
            sections["certifications"] = [{"bullet": c} for c in certs[:8]]

    if not sections:
        sections["profile"] = ["Verified candidate profile"]

    cv["sections"] = sections
    return {
        "cv": cv,
        "design": {"theme": theme},
        "locale": {"language": "english"},
        "settings": {
            "render_command": {
                "dont_generate_markdown": True,
                "dont_generate_html": True,
            }
        },
    }


def _compile_with_rendercv(
    resolved: dict[str, Any],
    template_id: str,
    *,
    include_pngs: bool = False,
) -> tuple[bytes, list[str]]:
    import yaml
    from rendercv.renderer.pdf_png import generate_pdf, generate_png
    from rendercv.renderer.typst import generate_typst
    from rendercv.schema.rendercv_model_builder import build_rendercv_dictionary_and_model

    os.environ.setdefault("XDG_CACHE_HOME", tempfile.gettempdir())
    os.environ.setdefault("HOME", tempfile.gettempdir())

    tmp_dir = Path(tempfile.mkdtemp(prefix="jm-rcv-"))
    try:
        yaml_path = tmp_dir / "resume.yaml"
        payload = _to_rendercv_payload(resolved, template_id)
        yaml_text = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
        yaml_path.write_text(yaml_text, encoding="utf-8")

        _, model = build_rendercv_dictionary_and_model(yaml_text, input_file_path=yaml_path)
        typst_path = generate_typst(model)
        pdf_path = generate_pdf(model, typst_path)
        if pdf_path is None or not pdf_path.is_file():
            raise RuntimeError("RenderCV did not output a PDF")
        pdf_bytes = pdf_path.read_bytes()

        preview_urls: list[str] = []
        if include_pngs:
            png_paths = generate_png(model, typst_path) or []
            for p in png_paths[:4]:
                if p.is_file():
                    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                    preview_urls.append(f"data:image/png;base64,{b64}")
        return pdf_bytes, preview_urls
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _fpdf_fallback(resolved: dict[str, Any]) -> bytes:
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.set_margins(14, 14, 14)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 8, _latin(resolved["full_name"]), new_x="LMARGIN", new_y="NEXT")
    if resolved["headline"]:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 5.5, _latin(resolved["headline"]), new_x="LMARGIN", new_y="NEXT")
    contact = " | ".join(
        p for p in (resolved["email"], resolved["phone"], resolved["location"], resolved["linkedin_url"], resolved["github_url"]) if p
    )
    if contact:
        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(0, 4.5, _latin(contact), new_x="LMARGIN", new_y="NEXT")
    if resolved["summary"]:
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 5, "SUMMARY", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9.5)
        pdf.multi_cell(0, 4.6, _latin(resolved["summary"]), new_x="LMARGIN", new_y="NEXT")
    if resolved["work_history"]:
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 5, "EXPERIENCE", new_x="LMARGIN", new_y="NEXT")
        for exp in resolved["work_history"]:
            pdf.set_font("Helvetica", "B", 9.5)
            period = exp.get("period") or " - ".join(p for p in (exp.get("start"), exp.get("end")) if p)
            pdf.multi_cell(0, 4.8, _latin(" | ".join(p for p in (exp.get("title"), exp.get("company"), period) if p)), new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 9.2)
            raw_lines = exp.get("highlights") or exp.get("bullets") or (exp.get("summary") or "").splitlines()
            for b in raw_lines:
                pdf.multi_cell(0, 4.5, _latin(f"- {str(b).lstrip('-*•●▪ ')}"), new_x="LMARGIN", new_y="NEXT")
    if resolved["skills"]:
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 5, "SKILLS", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9.3)
        pdf.multi_cell(0, 4.5, _latin(", ".join(resolved["skills"])), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def build_tailored_pdf(
    *,
    owner_email: str,
    profile_details: dict[str, Any] | None = None,
    facts: list[dict[str, Any]] | None = None,
    job: dict[str, Any] | None = None,
    tailored_kit: dict[str, Any] | None = None,
    template_id: str = "classic_jake",
    draft_override: dict[str, Any] | None = None,
) -> tuple[str, bytes]:
    """Generate a selectable-text ATS PDF via RenderCV + Typst (with FPDF fallback)."""
    resolved = _resolve_resume_fields(
        owner_email=owner_email,
        profile_details=profile_details,
        facts=facts,
        job=job,
        tailored_kit=tailored_kit,
        draft_override=draft_override,
    )
    job = job or {}
    try:
        pdf_bytes, _ = _compile_with_rendercv(resolved, template_id, include_pngs=False)
    except Exception:
        pdf_bytes = _fpdf_fallback(resolved)
    return _safe_filename(job.get("company", ""), job.get("title", "")), pdf_bytes


def render_resume_preview_pages(
    *,
    owner_email: str,
    profile_details: dict[str, Any] | None = None,
    facts: list[dict[str, Any]] | None = None,
    template_id: str = "classic_jake",
    draft_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compile real Typst PDF + PNG page preview images so the UI shows pixel-exact pages."""
    resolved = _resolve_resume_fields(
        owner_email=owner_email,
        profile_details=profile_details,
        facts=facts,
        draft_override=draft_override,
    )
    pdf_bytes, pages = _compile_with_rendercv(resolved, template_id, include_pngs=True)
    return {
        "template_id": template_id,
        "engine": "rendercv-typst",
        "page_count": len(pages),
        "pdf_bytes": len(pdf_bytes),
        "pages": pages,
    }
