from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .llm import complete_json, resolve_llm_config
from .matches import current_inputs
from .models import StrictModel
from .profile_routes import load_effective_details
from .role_intelligence import dynamic_interview_questions, infer_domain_profile
from .security_routes import record_audit

router = APIRouter(prefix="/api/interview-coach", tags=["AI Interview Coach"])
Owner = Annotated[int, Depends(require_owner)]
MUTATION = [Depends(require_same_origin)]


class CreateSessionIn(StrictModel):
    job_id: int | None = Field(None, ge=1)
    company: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    role_title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=220)] = ""
    jd_text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=12000)] = ""


class EvaluateAnswerIn(StrictModel):
    question_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    answer_text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=6000)]


def _load_candidate_context(db, owner_id: int) -> tuple[list[dict[str, Any]], dict[str, Any], list[str], list[str], str]:
    inputs = current_inputs(db, owner_id)
    facts = inputs[1] if inputs else []
    prefs = inputs[2] if inputs else {}
    details = load_effective_details(db, owner_id, facts)
    skills = [f["value"] for f in facts if f.get("kind") == "skill" and f.get("value")]
    for raw in details.get("skills") or []:
        if isinstance(raw, str) and raw.strip() and raw.strip() not in skills:
            skills.append(raw.strip())
    bullets = [f["value"] for f in facts if f.get("kind") == "experience" and f.get("value")]
    roles = list(prefs.get("target_roles") or [])
    headline = details.get("headline") or details.get("current_role_title") or (roles[0] if roles else "Candidate")
    return facts, dict(details), skills[:24], bullets[:12], headline


def build_coach_kit(
    *,
    company: str,
    role_title: str,
    jd_text: str,
    skills: list[str],
    bullets: list[str],
    headline: str,
    llm_cfg: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], str]:
    """Generate 5 job-tailored interview questions plus 3-min quick flashcards."""
    model_used = "deterministic"
    if llm_cfg:
        prompt = (
            f"Candidate: {headline}. Verified skills: {', '.join(skills[:16])}.\n"
            f"Verified resume bullets: {bullets[:6]}\n"
            f"Target role: {role_title} at {company}.\n"
            f"Job description excerpt: {jd_text[:2800]}\n\n"
            "Return JSON ONLY with keys `questions` (array of exactly 5 objects: "
            "`id` 'q1'..'q5', `category`, `question`, `tip`, `rubric`) and `flashcards` "
            "(array of 4 objects: `title`, `prompt`, `anchor`).\n"
            "Ground tips and flashcard anchors strictly in the candidate's verified skills/bullets; "
            "if a metric or domain detail is missing, note `[add: your metric]`."
        )
        try:
            payload, model_used = complete_json(
                prompt,
                system="You are an interview coach. Return valid JSON only and never invent employer metrics.",
                config=llm_cfg,
                timeout=16,
            )
            raw_qs = payload.get("questions") or []
            raw_cards = payload.get("flashcards") or []
            if isinstance(raw_qs, list) and len(raw_qs) >= 5:
                questions = [
                    {
                        "id": str(q.get("id") or f"q{idx}"),
                        "category": str(q.get("category") or "Execution")[:60],
                        "question": str(q.get("question") or "").strip()[:500],
                        "tip": str(q.get("tip") or "Use Situation -> Action -> Quantified Result.")[:360],
                        "rubric": str(q.get("rubric") or "Clarity, ownership, concrete metrics.")[:240],
                        "score": None,
                        "keep": "",
                        "fix": "",
                        "follow_up": "",
                        "user_answer": "",
                        "stronger_answer": "",
                        "missing_metrics": [],
                    }
                    for idx, q in enumerate(raw_qs[:5], start=1)
                    if str(q.get("question") or "").strip()
                ]
                flashcards = [
                    {
                        "title": str(c.get("title") or f"Card {idx}")[:80],
                        "prompt": str(c.get("prompt") or "")[:240],
                        "anchor": str(c.get("anchor") or "")[:360],
                    }
                    for idx, c in enumerate(raw_cards[:5], start=1)
                    if str(c.get("prompt") or c.get("anchor") or "").strip()
                ]
                if len(questions) == 5:
                    return questions, flashcards, model_used
        except Exception:
            model_used = "deterministic"

    domain = infer_domain_profile([role_title], skills=skills)
    base_qs = dynamic_interview_questions(
        {"title": role_title, "company": company},
        skills[:8],
        [],
        domain,
    )
    templates = [
        ("Role & Architecture", f"Walk me through the hardest {skills[0] if skills else role_title} production problem you owned end-to-end and how you verified the fix."),
        ("System Reliability", f"For {role_title} at {company}, how do you prevent silent failures during deployment or peak load?"),
        ("Cross-Team Ownership", "Tell me about a time a design decision sparked pushback. What trade-offs did you measure and how did you align stakeholders?"),
        ("Execution Speed", f"Which accomplishment from your background best proves you can ramp quickly in {company}'s stack ({', '.join(skills[:3]) or role_title})?"),
        ("Gaps & Growth", f"Where would your first 30 days as {role_title} focus to turn any unverified requirements in this JD into shipped wins?"),
    ]
    questions = []
    for idx in range(5):
        src_q = base_qs[idx] if idx < len(base_qs) else None
        cat, fallback_q = templates[idx]
        q_text = src_q["question"] if src_q and src_q.get("question") else fallback_q
        q_tip = src_q.get("focus") if src_q and src_q.get("focus") else "Anchor on concrete actions you personally led + before/after numbers."
        questions.append(
            {
                "id": f"q{idx + 1}",
                "category": cat,
                "question": q_text,
                "tip": q_tip,
                "rubric": "Specific ownership, concrete tooling, measurable impact.",
                "score": None,
                "keep": "",
                "fix": "",
                "follow_up": "",
                "user_answer": "",
                "stronger_answer": "",
                "missing_metrics": [],
            }
        )
    flashcards = [
        {
            "title": "60-Second Intro Pitch",
            "prompt": f"Why you for {role_title} at {company}",
            "anchor": f"{headline} experienced with {', '.join(skills[:5]) or role_title}. Highlight: {bullets[0] if bullets else '[add: top shipped project]'}",
        },
        {
            "title": "Top Verified Proof",
            "prompt": "Lead with concrete evidence from your résumé",
            "anchor": bullets[1] if len(bullets) > 1 else (bullets[0] if bullets else "[add: measurable impact + latency/cost gain]"),
        },
        {
            "title": "Must-Mention Stack",
            "prompt": "Keywords to weave naturally into answers",
            "anchor": ", ".join(skills[:8]) or role_title,
        },
        {
            "title": "Questions to Ask Them",
            "prompt": "Closing question showing senior ownership",
            "anchor": f"What bottleneck in {company}'s {role_title} roadmap needs solving in the first 90 days?",
        },
    ]
    return questions, flashcards, model_used


def evaluate_practice_answer(
    *,
    company: str,
    role_title: str,
    question: dict[str, Any],
    answer_text: str,
    skills: list[str],
    bullets: list[str],
    llm_cfg: dict[str, Any] | None,
) -> tuple[dict[str, Any], str]:
    """Score an answer 0-10 and rewrite using verified resume facts with explicit [add: metric] placeholders."""
    model_used = "deterministic"
    if llm_cfg:
        prompt = (
            f"Role: {role_title} at {company}\n"
            f"Question ({question.get('category')}): {question.get('question')}\n"
            f"Candidate answer: {answer_text[:3000]}\n"
            f"Verified skills: {', '.join(skills[:14])}\n"
            f"Verified resume bullets: {bullets[:6]}\n\n"
            "Return valid JSON ONLY with keys:\n"
            "- `score`: number 0.0 to 10.0\n"
            "- `keep`: 1-2 sentences on what was strong\n"
            "- `fix`: 1-2 sentences on what was missing or vague\n"
            "- `follow_up`: 1 likely follow-up question the interviewer will ask next\n"
            "- `stronger_answer`: 3-5 sentence rewrite in the candidate's own voice anchored in verified facts; "
            "for any missing exact numbers/percentages, insert explicit `[add: your metric]` placeholders instead of inventing numbers\n"
            "- `missing_metrics`: array of short metric placeholders the user should fill in."
        )
        try:
            res, model_used = complete_json(
                prompt,
                system="Strict STAR interview grader. Never invent fake numbers or unverified employers.",
                config=llm_cfg,
                timeout=16,
            )
            raw_score = float(res.get("score", 6.5))
            return {
                "score": round(max(0.0, min(10.0, raw_score)), 1),
                "keep": str(res.get("keep") or "")[:400],
                "fix": str(res.get("fix") or "")[:400],
                "follow_up": str(res.get("follow_up") or "")[:300],
                "stronger_answer": str(res.get("stronger_answer") or "")[:1400],
                "missing_metrics": [str(m)[:80] for m in (res.get("missing_metrics") or [])][:5],
            }, model_used
        except Exception:
            model_used = "deterministic"

    words = answer_text.split()
    has_numbers = any(any(ch.isdigit() for ch in w) for w in words)
    has_ownership = any(w.lower().strip(",.") in {"i", "built", "led", "designed", "automated", "reduced", "migrated"} for w in words)
    matched_terms = [s for s in skills[:10] if s.lower() in answer_text.lower()]

    score = 4.5
    if len(words) >= 35:
        score += 1.5
    if len(words) >= 70:
        score += 0.8
    if has_numbers:
        score += 1.4
    if has_ownership:
        score += 1.0
    if matched_terms:
        score += min(0.8, 0.4 * len(matched_terms))
    score = round(min(9.5, score), 1)

    keep_parts = []
    if has_ownership:
        keep_parts.append("Clear first-person ownership of the engineering work.")
    if matched_terms:
        keep_parts.append(f"Grounded technical depth mentioning {', '.join(matched_terms[:3])}.")
    if not keep_parts:
        keep_parts.append("Direct response staying relevant to the prompt.")

    fix_parts = []
    missing_metrics: list[str] = []
    if not has_numbers:
        fix_parts.append("No quantified before/after outcome (latency, uptime, deploy time, or cost delta).")
        missing_metrics.append("[add: quantified before/after metric]")
    if len(words) < 40:
        fix_parts.append("Expand the specific architecture trade-off and how you validated the fix in production.")
    if not matched_terms and skills:
        fix_parts.append(f"Tie explicitly to core stack skills ({', '.join(skills[:3])}).")
    if not fix_parts:
        fix_parts.append("Tighten the closing takeaway to connect directly to team impact.")

    anchor_bullet = bullets[0] if bullets else f"production work with {', '.join(skills[:3]) or role_title}"
    metric_tag = " cutting cycle time/incidents by [add: your metric]" if not has_numbers else ""
    stronger = (
        f"In my recent work ({anchor_bullet}), I owned the end-to-end design and rollout{metric_tag}. "
        f"{answer_text.strip().rstrip('.')} — ensuring safe rollback checks and monitoring across "
        f"{', '.join(matched_terms or skills[:3]) or role_title} so the team could ship reliably."
    )
    return {
        "score": score,
        "keep": " ".join(keep_parts),
        "fix": " ".join(fix_parts),
        "follow_up": "What single metric or alert told you the change succeeded in production, and what did you trade off?",
        "stronger_answer": stronger[:1400],
        "missing_metrics": missing_metrics,
    }, model_used


@router.get("/sessions")
def list_sessions(owner: Owner):
    with connect() as db:
        rows = db.execute(
            """SELECT id, job_id, company, role_title, jd_excerpt, questions, flashcards,
                      overall_score, created_at, updated_at
               FROM interview_coach_sessions
               WHERE owner_id = %s
               ORDER BY updated_at DESC
               LIMIT 25""",
            (owner,),
        ).fetchall()
    return {"sessions": rows}


@router.post("/sessions", dependencies=MUTATION, status_code=201)
def create_session(owner: Owner, data: CreateSessionIn, request: Request):
    with connect() as db:
        _, _, skills, bullets, headline = _load_candidate_context(db, owner)
        company = data.company
        role_title = data.role_title
        jd_text = data.jd_text
        if data.job_id is not None:
            job = db.execute(
                "SELECT id, company, title, description FROM jobs WHERE id = %s",
                (data.job_id,),
            ).fetchone()
            if not job:
                raise HTTPException(404, "Job not found")
            company = company or job["company"]
            role_title = role_title or job["title"]
            jd_text = jd_text or (job.get("description") or "")
        if not company or not role_title:
            raise HTTPException(422, "Select a job or provide both company and role title")

        llm_cfg = resolve_llm_config(db, owner)
        questions, flashcards, model_used = build_coach_kit(
            company=company,
            role_title=role_title,
            jd_text=jd_text,
            skills=skills,
            bullets=bullets,
            headline=headline,
            llm_cfg=llm_cfg,
        )
        row = db.execute(
            """INSERT INTO interview_coach_sessions
                   (owner_id, job_id, company, role_title, jd_excerpt, questions, flashcards)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               RETURNING id, job_id, company, role_title, jd_excerpt, questions, flashcards,
                         overall_score, created_at, updated_at""",
            (owner, data.job_id, company, role_title, jd_text[:1500], Jsonb(questions), Jsonb(flashcards)),
        ).fetchone()
        record_audit(db, owner, "interview_coach.created", details={"company": company, "model": model_used}, request=request)
    return {**row, "model_used": model_used}


@router.post("/sessions/{session_id}/evaluate", dependencies=MUTATION)
def evaluate_question(owner: Owner, session_id: UUID, data: EvaluateAnswerIn):
    with connect() as db:
        row = db.execute(
            """SELECT id, company, role_title, questions
               FROM interview_coach_sessions
               WHERE id = %s AND owner_id = %s FOR UPDATE""",
            (session_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Interview session not found")
        questions = list(row["questions"] or [])
        target = next((q for q in questions if q.get("id") == data.question_id), None)
        if not target:
            raise HTTPException(404, "Question not found in session")

        _, _, skills, bullets, _ = _load_candidate_context(db, owner)
        llm_cfg = resolve_llm_config(db, owner)
        feedback, model_used = evaluate_practice_answer(
            company=row["company"],
            role_title=row["role_title"],
            question=target,
            answer_text=data.answer_text,
            skills=skills,
            bullets=bullets,
            llm_cfg=llm_cfg,
        )
        target["user_answer"] = data.answer_text
        target["score"] = feedback["score"]
        target["keep"] = feedback["keep"]
        target["fix"] = feedback["fix"]
        target["follow_up"] = feedback["follow_up"]
        target["stronger_answer"] = feedback["stronger_answer"]
        target["missing_metrics"] = feedback["missing_metrics"]

        scored = [q["score"] for q in questions if q.get("score") is not None]
        overall = round(sum(scored) / len(scored), 1) if scored else None

        updated = db.execute(
            """UPDATE interview_coach_sessions
               SET questions = %s, overall_score = %s, updated_at = now()
               WHERE id = %s
               RETURNING id, job_id, company, role_title, jd_excerpt, questions, flashcards,
                         overall_score, created_at, updated_at""",
            (Jsonb(questions), overall, session_id),
        ).fetchone()
    return {**updated, "model_used": model_used}


@router.delete("/sessions/{session_id}", dependencies=MUTATION, status_code=204)
def delete_session(owner: Owner, session_id: UUID):
    with connect() as db:
        row = db.execute(
            "DELETE FROM interview_coach_sessions WHERE id = %s AND owner_id = %s RETURNING id",
            (session_id, owner),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Interview session not found")
