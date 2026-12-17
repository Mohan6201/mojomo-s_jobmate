from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from psycopg.types.json import Jsonb

from ..channels.telegram import send_telegram_alert
from ..channels.whatsapp import send_whatsapp_alert
from ..llm import complete_json, resolve_llm_config
from ..profile_routes import load_effective_details
from ..role_intelligence import dynamic_interview_questions, infer_domain_profile
from ..scoring import score_job

LOG = logging.getLogger("jobmate.agents")


class AgentState(TypedDict, total=False):
    owner_id: int
    job_id: int
    notify: bool
    db: Any
    job: dict[str, Any]
    facts: list[dict[str, Any]]
    details: dict[str, Any]
    prefs: dict[str, Any]
    contacts: list[dict[str, Any]]
    match_data: dict[str, Any]
    llm_config: dict[str, Any] | None
    steps: list[dict[str, Any]]
    blockers: list[dict[str, str]]
    tailored_kit: dict[str, Any]
    interview_prep: dict[str, Any]
    notifications: list[dict[str, Any]]
    summary: str
    status: str


def _detect_deterministic_blockers(description: str, facts: list[dict[str, Any]], prefs: dict[str, Any], match_data: dict[str, Any]) -> list[dict[str, str]]:
    blockers: list[dict[str, str]] = []
    lower = (description or "").lower()

    # Clearance / citizenship gates
    if any(term in lower for term in ("ts/sci", "security clearance", "us citizen only", "u.s. citizen")):
        auth_countries = {a.get("country") for a in (prefs.get("work_authorization") or []) if a.get("status") == "authorized"}
        if "US" not in auth_countries:
            blockers.append({
                "severity": "high",
                "code": "citizenship_clearance",
                "reason": "Posting mentions US citizenship or security clearance requirement.",
            })

    # YOE sanity check
    req_years = [int(m.group(1)) for m in re.finditer(r"\b(\d{1,2})\+?\s*(?:years|yrs)\b", lower)]
    cand_years = next((float(f["value"]) for f in facts if f.get("kind") == "experience_years"), None)
    if req_years and cand_years is not None:
        max_req = max(y for y in req_years if y <= 20) if any(y <= 20 for y in req_years) else None
        if max_req and max_req >= cand_years + 3:
            blockers.append({
                "severity": "medium",
                "code": "yoe_stretch",
                "reason": f"Posting requests {max_req}+ years while your verified baseline is {cand_years:g} years.",
            })

    for b in match_data.get("blockers") or []:
        if isinstance(b, str) and b.strip():
            blockers.append({"severity": "medium", "code": "match_blocker", "reason": b.strip()})

    return blockers[:6]


def _scout_node(state: AgentState) -> AgentState:
    db = state["db"]
    owner_id = state["owner_id"]
    job_id = state["job_id"]
    steps = list(state.get("steps") or [])

    job = db.execute(
        """SELECT j.id, j.apply_url, j.company, j.title, j.locations, j.workplace, j.description, j.ats_type, j.first_seen_at,
                  (SELECT min(o.source_timestamp) FROM job_observations o WHERE o.job_id = j.id AND o.expired_at IS NULL) AS posted_at
           FROM jobs j WHERE j.id = %s""",
        (job_id,),
    ).fetchone()
    if not job:
        return {"status": "failed", "summary": f"Job #{job_id} not found", "steps": steps}

    rev = db.execute(
        "SELECT facts FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
        (owner_id,),
    ).fetchone()
    facts = (rev or {}).get("facts") or []
    details = load_effective_details(db, owner_id, facts)
    pref_row = db.execute("SELECT settings FROM preferences WHERE owner_id = %s", (owner_id,)).fetchone()
    prefs = (pref_row or {}).get("settings") or {}
    contacts = db.execute(
        """SELECT full_name, title, email, linkedin_url, relationship
           FROM candidate_contacts
           WHERE owner_id = %s AND lower(company) = lower(%s)
           LIMIT 5""",
        (owner_id, job["company"]),
    ).fetchall()
    llm_config = resolve_llm_config(db, owner_id)

    steps.append({
        "agent": "ScoutAgent",
        "status": "done",
        "detail": f"Loaded '{job['title']}' at {job['company']} ({job['ats_type']}), {len(contacts)} referral contacts.",
    })
    return {
        "job": dict(job),
        "facts": facts,
        "details": dict(details),
        "prefs": prefs,
        "contacts": [dict(c) for c in contacts],
        "llm_config": llm_config,
        "steps": steps,
    }


def _evaluator_node(state: AgentState) -> AgentState:
    if state.get("status") == "failed":
        return {}
    job = state["job"]
    facts = state["facts"]
    prefs = state["prefs"]
    steps = list(state.get("steps") or [])

    score_res = score_job(facts, prefs, {
        "title": job["title"],
        "description": job["description"],
        "locations": job["locations"] or [],
        "workplace": job["workplace"],
    })
    blockers = _detect_deterministic_blockers(job["description"], facts, prefs, score_res)

    skills_ev = ((score_res.get("components") or {}).get("skills") or {}).get("evidence") or {}
    verdict = {
        "score": score_res.get("score") or 0,
        "coverage": score_res.get("coverage") or 0,
        "matched_skills": skills_ev.get("matched_approved") or [],
        "missing_skills": skills_ev.get("mentioned_without_approval") or [],
        "rationale": score_res.get("rationale") or "",
        "mode": "deterministic",
    }

    if state.get("llm_config"):
        skills_text = ", ".join(f["value"] for f in facts if f.get("kind") == "skill")[:600]
        prompt = (
            f"Candidate verified skills: {skills_text}\n"
            f"Headline: {state['details'].get('headline', '')}\n"
            f"Target role: {job['title']} at {job['company']}\n"
            f"Job description excerpt:\n{job['description'][:3500]}\n\n"
            "Return valid JSON with keys: "
            "'fit_verdict' (short 2-sentence honest fit summary), "
            "'blockers' (array of {severity: 'high'|'medium'|'low', code: string, reason: string}), "
            "'priority_gaps' (array of up to 4 skills to highlight)."
        )
        try:
            ai_out, model_used = complete_json(
                prompt,
                system="You evaluate job fit strictly from provided candidate facts and job description. Never fabricate skills.",
                config=state["llm_config"],
            )
            if isinstance(ai_out.get("fit_verdict"), str):
                verdict["rationale"] = ai_out["fit_verdict"].strip()
            if isinstance(ai_out.get("blockers"), list):
                for item in ai_out["blockers"][:4]:
                    if isinstance(item, dict) and item.get("reason"):
                        blockers.append({
                            "severity": str(item.get("severity", "medium"))[:16],
                            "code": str(item.get("code", "ai_blocker"))[:40],
                            "reason": str(item["reason"])[:220],
                        })
            verdict["mode"] = model_used
        except Exception as exc:
            LOG.warning("LLM evaluator fallback: %s", exc)

    steps.append({
        "agent": "EvaluatorBlockerAgent",
        "status": "done",
        "detail": f"Fit {verdict['score']}% ({verdict['mode']}) · {len(blockers)} blocker flags.",
    })
    return {"match_data": verdict, "blockers": blockers, "steps": steps}


def _tailor_prep_node(state: AgentState) -> AgentState:
    if state.get("status") == "failed":
        return {}
    job = state["job"]
    facts = state["facts"]
    details = state["details"]
    match_data = state["match_data"]
    steps = list(state.get("steps") or [])

    matched = match_data.get("matched_skills") or [f["value"] for f in facts if f.get("kind") == "skill"][:6]
    missing = match_data.get("missing_skills") or []
    candidate_name = details.get("full_name") or next((f["value"] for f in facts if f.get("kind") == "name"), "Candidate")
    prefs = state.get("prefs") or {}
    all_skills = [f["value"] for f in facts if f.get("kind") == "skill"]
    domain_profile = infer_domain_profile(prefs.get("target_roles"), details.get("headline", ""), all_skills)
    domain_label = domain_profile["domain_label"]

    tailored_kit: dict[str, Any] = {
        "pitch": (
            f"{candidate_name} brings verified experience in {', '.join(matched[:5]) or domain_label}, "
            f"directly aligned with {job['company']}'s {job['title']} requirements."
        ),
        "highlighted_skills": matched[:8],
        "missing_keywords": missing[:6],
        "tailored_bullets": [
            f"Delivered production initiatives using {', '.join(matched[:3]) or domain_label} matching {job['title']}.",
            f"Applied {domain_profile['focus_topics'][0]} and {domain_profile['focus_topics'][1]} practices relevant to {job['company']}.",
        ],
        "domain_label": domain_label,
        "mode": "deterministic",
    }
    interview_prep: dict[str, Any] = {
        "domain_label": domain_label,
        "focus_areas": matched[:5] + missing[:3],
        "questions": dynamic_interview_questions(job, matched, missing, domain_profile),
        "mode": "deterministic",
    }

    if state.get("llm_config"):
        verified_exp = "\n".join(str(x) for x in (details.get("work_history") or [])[:3])
        prompt = (
            f"Candidate: {candidate_name}\nHeadline: {details.get('headline', '')}\n"
            f"Verified skills: {', '.join(matched[:10])}\nVerified experience: {verified_exp[:1200]}\n"
            f"Job: {job['title']} at {job['company']}\nDescription:\n{job['description'][:3200]}\n\n"
            "Return valid JSON with:\n"
            "- pitch: 2-sentence truthful positioning statement\n"
            "- tailored_bullets: array of 4 concise ATS impact bullets using ONLY verified skills/experience\n"
            "- questions: array of 4 {question: string, tip: string} tailored specifically to this job."
        )
        try:
            ai_out, model_used = complete_json(
                prompt,
                system="You are an ATS résumé & technical interview coach. Never invent employers, tools, or metrics.",
                config=state["llm_config"],
            )
            if isinstance(ai_out.get("pitch"), str) and ai_out["pitch"].strip():
                tailored_kit["pitch"] = ai_out["pitch"].strip()
            if isinstance(ai_out.get("tailored_bullets"), list) and ai_out["tailored_bullets"]:
                tailored_kit["tailored_bullets"] = [str(b)[:280] for b in ai_out["tailored_bullets"][:5]]
            if isinstance(ai_out.get("questions"), list) and ai_out["questions"]:
                interview_prep["questions"] = [
                    {"question": str(q.get("question", ""))[:280], "tip": str(q.get("tip", ""))[:280]}
                    for q in ai_out["questions"][:5]
                    if isinstance(q, dict) and q.get("question")
                ]
            tailored_kit["mode"] = model_used
            interview_prep["mode"] = model_used
        except Exception as exc:
            LOG.warning("LLM tailor/prep fallback: %s", exc)

    steps.append({
        "agent": "TailorPrepAgent",
        "status": "done",
        "detail": f"Built tailored bullets & {len(interview_prep['questions'])} interview questions ({tailored_kit['mode']}).",
    })
    return {"tailored_kit": tailored_kit, "interview_prep": interview_prep, "steps": steps}


def _dispatch_node(state: AgentState) -> AgentState:
    if state.get("status") == "failed":
        return {}
    db = state["db"]
    owner_id = state["owner_id"]
    job = state["job"]
    match_data = state["match_data"]
    steps = list(state.get("steps") or [])
    notifications: list[dict[str, Any]] = []

    if state.get("notify"):
        subject = f"Jobmate Radar ({match_data.get('score', 0)}% fit): {job['title']} — {job['company']}"
        body = (
            f"Source: {job['ats_type']}\n"
            f"Matched skills: {', '.join(match_data.get('matched_skills', [])[:5]) or 'N/A'}\n"
            f"Blockers: {len(state.get('blockers') or [])}\n\n"
            f"{state['tailored_kit'].get('pitch', '')}\n\nApply: {job['apply_url']}"
        )
        tg = send_telegram_alert(db, owner_id, subject=subject, body=body, job_id=job["id"], apply_url=job["apply_url"])
        wa = send_whatsapp_alert(db, owner_id, subject=subject, body=body, job_id=job["id"])
        notifications.extend([{"channel": "telegram", **tg}, {"channel": "whatsapp", **wa}])
        sent_channels = [n["channel"] for n in notifications if n.get("status") == "sent"]
        detail = f"Dispatched alerts via {', '.join(sent_channels)}" if sent_channels else "Alerts skipped (no paired Telegram/WhatsApp)"
    else:
        detail = "Ready in workspace (external push not requested)"

    steps.append({"agent": "DispatchAgent", "status": "done", "detail": detail})
    high_blockers = sum(1 for b in (state.get("blockers") or []) if b.get("severity") == "high")
    final_status = "needs_attention" if high_blockers > 0 else "completed"
    summary = f"{job['company']} — {job['title']}: {match_data.get('score', 0)}% fit, {len(state.get('blockers') or [])} blockers."
    return {
        "notifications": notifications,
        "steps": steps,
        "status": final_status,
        "summary": summary,
    }


def _build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("scout", _scout_node)
    graph.add_node("evaluator", _evaluator_node)
    graph.add_node("tailor_prep", _tailor_prep_node)
    graph.add_node("dispatch", _dispatch_node)
    graph.add_edge(START, "scout")
    graph.add_edge("scout", "evaluator")
    graph.add_edge("evaluator", "tailor_prep")
    graph.add_edge("tailor_prep", "dispatch")
    graph.add_edge("dispatch", END)
    return graph.compile()


JOB_AGENT_GRAPH = _build_graph()


def run_job_agents(db, owner_id: int, job_id: int, *, notify: bool = False, workflow_name: str = "job_copilot") -> dict[str, Any]:
    result = JOB_AGENT_GRAPH.invoke({
        "owner_id": owner_id,
        "job_id": job_id,
        "notify": notify,
        "db": db,
        "steps": [],
    })
    row = db.execute(
        """INSERT INTO agent_runs
               (owner_id, job_id, workflow_name, status, summary, steps, blockers, tailored_kit, interview_prep, finished_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
           RETURNING id, job_id, workflow_name, status, summary, steps, blockers, tailored_kit, interview_prep, started_at, finished_at""",
        (
            owner_id,
            job_id if result.get("job") else None,
            workflow_name,
            result.get("status", "completed"),
            result.get("summary", ""),
            Jsonb(result.get("steps") or []),
            Jsonb(result.get("blockers") or []),
            Jsonb(result.get("tailored_kit") or {}),
            Jsonb(result.get("interview_prep") or {}),
        ),
    ).fetchone()
    return {**row, "notifications": result.get("notifications") or []}
