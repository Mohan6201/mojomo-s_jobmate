from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import StringConstraints

from .auth import require_owner, require_same_origin
from .db import connect
from .dry_run_plan import compute_run_progress
from .llm import resolve_llm_config
from .matches import current_inputs
from .models import StrictModel
from .role_intelligence import infer_domain_profile
from .routing import REVISION
from .scoring import ALGORITHM, score_job
from .user_intent import build_career_brain, pending_decisions_for_owner, resolve_owner_decision

router = APIRouter(prefix="/api", tags=["Workspace"])
MUTATION = [Depends(require_same_origin)]


class DecisionResolveIn(StrictModel):
    decision_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    action: Literal["apply", "dismiss"] = "apply"
    value: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


def _autopilot_live_snapshot(db, owner: int, inputs, prefs: dict, as_of) -> dict:
    """Gather real-time Autopilot worker telemetry, per-application pipeline runs, and background feed."""
    revision = inputs[0] if inputs else None
    digest = inputs[3] if inputs else None
    owner_row = db.execute("SELECT previews_paused FROM owner WHERE id = %s", (owner,)).fetchone() or {}
    previews_paused = bool(owner_row.get("previews_paused"))
    mode = prefs.get("automation_mode") or ("review" if prefs.get("approval_required", True) else "autopilot")
    ats_channel = (prefs.get("channels") or {}).get("employer_ats") or {}
    ats_enabled = bool(ats_channel.get("enabled"))
    daily_limit = int(ats_channel.get("daily_limit") or 5)
    min_score = int(prefs.get("min_match_score") or 70)

    today_used = db.execute(
        """SELECT count(*)::int AS c FROM application_dry_runs
           WHERE owner_id = %s
             AND state NOT IN ('failed', 'rejected')
             AND (created_at AT TIME ZONE 'Asia/Kolkata')::date = (now() AT TIME ZONE 'Asia/Kolkata')::date""",
        (owner,),
    ).fetchone()["c"]

    route_stats = db.execute(
        """SELECT count(*) FILTER (WHERE route.strategy = 'DIRECT_ATS')::int AS direct_total,
                  count(*) FILTER (
                      WHERE route.strategy = 'DIRECT_ATS'
                        AND COALESCE(m.score, 0) >= %s
                        AND NOT EXISTS (
                            SELECT 1 FROM application_dry_runs d
                            WHERE d.owner_id = %s AND d.job_id = job.id
                        )
                        AND NOT EXISTS (
                            SELECT 1 FROM tracked_applications t
                            WHERE t.owner_id = %s AND t.company_title_hash = job.company_title_hash
                              AND t.receipt_ref IS NOT NULL
                        )
                  )::int AS direct_ready,
                  count(*) FILTER (WHERE COALESCE(m.score, 0) >= 45)::int AS score_45_plus,
                  max(m.score) AS best_score
           FROM job_matches m
           JOIN matchable_jobs job ON job.id = m.job_id AND job.signature = m.job_signature
           LEFT JOIN job_routes route
             ON route.profile_revision_id = m.profile_revision_id
            AND route.job_id = m.job_id
            AND route.preferences_hash = m.preferences_hash
            AND route.algorithm = m.algorithm
            AND route.strategy_revision = %s
           WHERE %s::bigint IS NOT NULL
             AND m.profile_revision_id = %s
             AND m.preferences_hash = %s
             AND m.algorithm = %s""",
        (min_score, owner, owner, REVISION, revision, revision, digest, ALGORITHM),
    ).fetchone() or {}

    try:
        workers = db.execute(
            "SELECT worker_name, phase, headline, detail, updated_at FROM worker_telemetry ORDER BY worker_name"
        ).fetchall()
    except Exception:
        workers = []

    counts_row = db.execute(
        """SELECT count(*) FILTER (WHERE state = 'queued')::int AS queued,
                  count(*) FILTER (WHERE state = 'inspecting')::int AS inspecting,
                  count(*) FILTER (WHERE state = 'needs_approval')::int AS needs_approval,
                  count(*) FILTER (WHERE state = 'approved')::int AS approved,
                  count(*) FILTER (WHERE state = 'rejected')::int AS rejected,
                  count(*) FILTER (WHERE state = 'failed')::int AS failed
           FROM application_dry_runs WHERE owner_id = %s""",
        (owner,),
    ).fetchone() or {}

    pipeline_runs = db.execute(
        """SELECT run.id, run.job_id, job.company, job.title, run.ats_type, run.destination,
                  run.state, run.reason, run.fields, run.answers, run.audit,
                  run.preflight, run.diagnostics, run.created_at, run.updated_at,
                  tracked.state AS tracked_state, tracked.receipt_ref
           FROM application_dry_runs run
           JOIN jobs job ON job.id = run.job_id
           LEFT JOIN LATERAL (
               SELECT t.state, t.receipt_ref
               FROM tracked_applications t
               WHERE t.owner_id = %s AND t.company_title_hash = job.company_title_hash
               ORDER BY t.updated_at DESC LIMIT 1
           ) tracked ON true
           WHERE run.owner_id = %s
           ORDER BY CASE run.state
               WHEN 'inspecting' THEN 0
               WHEN 'queued' THEN 1
               WHEN 'needs_approval' THEN 2
               WHEN 'approved' THEN 3
               WHEN 'failed' THEN 4
               ELSE 5
           END, run.updated_at DESC
           LIMIT 40""",
        (owner, owner),
    ).fetchall()

    ready_to_submit_count = 0
    for run in pipeline_runs:
        prog = compute_run_progress(
            state=run["state"],
            audit=run.get("audit"),
            fields=run.get("fields"),
            answers=run.get("answers"),
            tracked_state=run.get("tracked_state"),
            receipt_ref=run.get("receipt_ref"),
        )
        run.update(prog)
        reason_txt = run.get("reason") or ""
        stale_paused = run["state"] == "approved" and reason_txt.lower().startswith("autopilot paused")
        run["stale_paused"] = stale_paused
        run["clean_ready"] = run["state"] == "approved" and run.get("tracked_state") != "applied" and not stale_paused
        if run["clean_ready"]:
            ready_to_submit_count += 1
        run.pop("fields", None)
        run.pop("answers", None)

    feed = []
    for run in pipeline_runs[:14]:
        for step in (run.get("audit") or [])[-6:]:
            at = step.get("at") or run["updated_at"]
            feed.append({
                "id": f"dryrun-{run['id']}-{step.get('event')}-{at}",
                "kind": "application_step",
                "category": "application",
                "event": step.get("event") or run["state"],
                "title": f"{run['company']} — {run['title']}",
                "detail": step.get("detail") or run.get("reason") or f"Dry run state: {run['state']}",
                "status": run["state"],
                "at": at,
            })

    for row in db.execute(
        """SELECT r.id, COALESCE(j.company, '') AS company, COALESCE(j.title, '') AS title,
                  r.workflow_name, r.status, r.summary, COALESCE(r.finished_at, r.started_at) AS at
           FROM agent_runs r LEFT JOIN jobs j ON j.id = r.job_id
           WHERE r.owner_id = %s ORDER BY COALESCE(r.finished_at, r.started_at) DESC LIMIT 8""",
        (owner,),
    ).fetchall():
        feed.append({
            "id": f"agent-{row['id']}",
            "kind": "agent",
            "category": "application",
            "event": row["workflow_name"],
            "title": f"{row['company']} — {row['title']}".strip(" —") or row["workflow_name"],
            "detail": row["summary"],
            "status": row["status"],
            "at": row["at"],
        })

    for row in db.execute(
        """SELECT id, provider, sender, subject, parsed_count, created_at
           FROM job_alerts_inbox WHERE owner_id = %s
           ORDER BY created_at DESC LIMIT 6""",
        (owner,),
    ).fetchall():
        parsed = int(row.get("parsed_count") or 0)
        feed.append({
            "id": f"inbox-{row['id']}",
            "kind": "inbox_alert",
            "category": "inbox",
            "event": "gmail_alert",
            "title": row.get("subject") or "Job Alert Email",
            "detail": f"{row.get('sender') or 'Gmail'} · {parsed} job(s) extracted ({row.get('provider') or 'gmail'})",
            "status": "ok" if parsed > 0 else "needs_attention",
            "at": row["created_at"],
        })

    for row in db.execute(
        """SELECT id, event_type, actor, status, details, created_at
           FROM security_audit_logs WHERE owner_id = %s
           ORDER BY created_at DESC LIMIT 8""",
        (owner,),
    ).fetchall():
        det = row.get("details") or {}
        det_str = ", ".join(f"{k}={v}" for k, v in list(det.items())[:3]) if isinstance(det, dict) else ""
        feed.append({
            "id": f"audit-{row['id']}",
            "kind": "system",
            "category": "system",
            "event": row["event_type"],
            "title": row["event_type"].replace(".", " · "),
            "detail": det_str or f"Actor: {row['actor']}",
            "status": row["status"],
            "at": row["created_at"],
        })

    for row in db.execute(
        """SELECT id, channel, subject, status, error_message, created_at
           FROM notification_deliveries WHERE owner_id = %s
           ORDER BY created_at DESC LIMIT 6""",
        (owner,),
    ).fetchall():
        feed.append({
            "id": f"notif-{row['id']}",
            "kind": "alert",
            "category": "inbox",
            "event": row["channel"],
            "title": f"{row['channel'].title()} alert",
            "detail": row["error_message"] or row["subject"] or row["status"],
            "status": row["status"],
            "at": row["created_at"],
        })

    for row in db.execute(
        """SELECT source, board, observed_count, failures, error_category, last_attempt_at
           FROM ingestion_status
           WHERE last_attempt_at IS NOT NULL
           ORDER BY last_attempt_at DESC LIMIT 6"""
    ).fetchall():
        feed.append({
            "id": f"board-{row['source']}-{row['board']}",
            "kind": "board_sync",
            "category": "boards",
            "event": f"{row['source']}:{row['board']}",
            "title": f"Board sync · {row['board']} ({row['source']})",
            "detail": (
                f"Failed ({row['error_category']})"
                if row["failures"]
                else f"Observed {row['observed_count']} live roles"
            ),
            "status": "failed" if row["failures"] else "ok",
            "at": row["last_attempt_at"],
        })

    def _sort_key(item):
        val = item.get("at")
        if isinstance(val, datetime):
            return val.astimezone(timezone.utc)
        if isinstance(val, str):
            try:
                return datetime.fromisoformat(val.replace("Z", "+00:00")).astimezone(timezone.utc)
            except ValueError:
                pass
        return datetime.min.replace(tzinfo=timezone.utc)

    skipped_diagnostics = []
    if revision is not None:
        skipped_diagnostics = db.execute(
            """SELECT job.id AS job_id, job.company, job.title, job.ats_type, job.locations, job.workplace,
                      m.score, m.blockers, route.reason AS route_reason
               FROM job_matches m
               JOIN matchable_jobs job ON job.id = m.job_id AND job.signature = m.job_signature
               LEFT JOIN job_routes route
                 ON route.profile_revision_id = m.profile_revision_id
                AND route.job_id = m.job_id
                AND route.preferences_hash = m.preferences_hash
                AND route.algorithm = m.algorithm
                AND route.strategy_revision = %s
               WHERE m.profile_revision_id = %s
                 AND m.preferences_hash = %s
                 AND m.algorithm = %s
                 AND COALESCE(m.components #> '{title,evidence,matched_roles}', '[]'::jsonb) <> '[]'::jsonb
                 AND (route.strategy IS NULL OR route.strategy = 'SKIP')
               ORDER BY COALESCE(m.score, 0) DESC, job.id DESC
               LIMIT 8""",
            (REVISION, revision, digest, ALGORITHM),
        ).fetchall()

    feed.sort(key=_sort_key, reverse=True)
    return {
        "as_of": as_of,
        "automation_mode": mode,
        "previews_paused": previews_paused,
        "employer_ats_enabled": ats_enabled,
        "daily_limit": daily_limit,
        "today_used": today_used,
        "min_match_score": min_score,
        "direct_ats_ready_count": int(route_stats.get("direct_ready") or 0),
        "direct_ats_total_count": int(route_stats.get("direct_total") or 0),
        "score_45_plus_count": int(route_stats.get("score_45_plus") or 0),
        "best_live_score": int(route_stats["best_score"]) if route_stats.get("best_score") is not None else None,
        "workers": workers,
        "dry_run_counts": counts_row,
        "ready_to_submit_count": ready_to_submit_count,
        "pipeline_runs": pipeline_runs,
        "skipped_diagnostics": skipped_diagnostics,
        "background_feed": feed[:35],
    }


@router.get("/summary")
def read_summary(owner: Annotated[int, Depends(require_owner)]):
    with connect() as db:
        inputs = current_inputs(db, owner)
        revision = inputs[0] if inputs else None
        facts = inputs[1] if inputs else []
        prefs = inputs[2] if inputs else {}
        digest = inputs[3] if inputs else None
        details = db.execute("SELECT headline FROM profile_details WHERE owner_id = %s", (owner,)).fetchone() or {}
        source_counts = db.execute(
            "SELECT ats_type, count(*)::int AS count FROM matchable_jobs GROUP BY ats_type ORDER BY count DESC"
        ).fetchall()
        stage_counts = db.execute(
            """SELECT count(*) FILTER (WHERE state = 'interview') AS interviewing,
                      count(*) FILTER (WHERE state = 'offer') AS offers
               FROM tracked_applications WHERE owner_id = %s""",
            (owner,),
        ).fetchone()

        summary = db.execute(
            """
            WITH latest_jobs AS (
                SELECT job.id, job.company, job.title, job.first_seen_at, job.description,
                       job.locations, job.workplace, job.signature
                FROM matchable_jobs AS job
                ORDER BY job.first_seen_at DESC, job.id DESC LIMIT 10
            ),
            recent_activity AS (
                SELECT app.id AS application_id, app.company, app.title, event.state,
                       event.occurred_at, event.id AS event_id
                FROM application_tracking_events AS event
                JOIN tracked_applications AS app ON app.id = event.application_id
                WHERE app.owner_id = %(owner)s
                ORDER BY event.occurred_at DESC, event.id DESC
                LIMIT 10
            ),
            top_profile_matches AS (
                SELECT job.id AS job_id, job.company, job.title, job.locations, job.workplace,
                       job.first_seen_at, scored.score, scored.coverage,
                       COALESCE(scored.components #> '{title,evidence,matched_roles}', '[]'::jsonb) AS matched_roles,
                       COALESCE(scored.components #> '{skills,evidence,matched_approved}', '[]'::jsonb) AS matched_skills,
                       scored.blockers,
                       route.strategy AS route_strategy
                FROM job_matches AS scored
                JOIN matchable_jobs AS job
                  ON job.id = scored.job_id AND job.signature = scored.job_signature
                LEFT JOIN job_routes AS route
                  ON route.profile_revision_id = scored.profile_revision_id
                 AND route.job_id = scored.job_id
                 AND route.preferences_hash = scored.preferences_hash
                 AND route.algorithm = scored.algorithm
                 AND route.strategy_revision = %(strategy_rev)s
                WHERE %(revision)s::bigint IS NOT NULL
                  AND scored.profile_revision_id = %(revision)s
                  AND scored.preferences_hash = %(digest)s
                  AND scored.algorithm = %(algorithm)s
                ORDER BY (COALESCE(scored.components #> '{title,evidence,matched_roles}', '[]'::jsonb) <> '[]'::jsonb) DESC,
                         (jsonb_array_length(COALESCE(scored.components #> '{skills,evidence,matched_approved}', '[]'::jsonb)) > 0) DESC,
                         (scored.blockers = '[]'::jsonb) DESC,
                         scored.score DESC NULLS LAST,
                         scored.coverage DESC,
                         job.id DESC
                LIMIT 8
            )
            SELECT now() AS as_of,
                (SELECT count(*) FROM matchable_jobs) AS active_job_count,
                (SELECT count(*) FROM matchable_jobs
                 WHERE first_seen_at >= now() - interval '24 hours') AS new_listing_count,
                (SELECT max(last_success_at) FROM ingestion_status) AS last_sync_at,
                (SELECT count(*) FROM application_dry_runs
                 WHERE owner_id = %(owner)s AND state = 'needs_approval') AS awaiting_review_count,
                (SELECT count(*) FROM tracked_applications
                 WHERE owner_id = %(owner)s) AS total_tracked_count,
                (SELECT count(*) FROM tracked_applications
                 WHERE owner_id = %(owner)s AND receipt_ref IS NOT NULL
                   AND applied_on = (now() AT TIME ZONE 'Asia/Kolkata')::date) AS submitted_today_count,
                (SELECT count(*) FROM job_matches AS scored
                 JOIN matchable_jobs AS job
                   ON job.id = scored.job_id AND job.signature = scored.job_signature
                 WHERE %(revision)s::bigint IS NOT NULL
                   AND scored.profile_revision_id = %(revision)s
                   AND scored.preferences_hash = %(digest)s
                   AND scored.algorithm = %(algorithm)s
                   AND COALESCE(scored.components #> '{title,evidence,matched_roles}', '[]'::jsonb) <> '[]'::jsonb) AS preferred_match_count,
                (SELECT count(*) FROM job_matches AS scored
                 JOIN matchable_jobs AS job
                   ON job.id = scored.job_id AND job.signature = scored.job_signature
                 WHERE %(revision)s::bigint IS NOT NULL
                   AND scored.profile_revision_id = %(revision)s
                   AND scored.preferences_hash = %(digest)s
                   AND scored.algorithm = %(algorithm)s
                   AND jsonb_array_length(COALESCE(scored.components #> '{skills,evidence,matched_approved}', '[]'::jsonb)) > 0) AS skill_match_count,
                (SELECT coalesce(jsonb_agg(to_jsonb(m)), '[]') FROM top_profile_matches AS m) AS top_matches,
                (SELECT coalesce(jsonb_agg(to_jsonb(job) ORDER BY first_seen_at DESC, id DESC), '[]')
                 FROM (
                     SELECT recent.id, recent.company, recent.title, recent.first_seen_at,
                            recent.description, recent.locations, recent.workplace, scored.score,
                            scored.job_id IS NOT NULL AS has_score
                     FROM latest_jobs AS recent
                     LEFT JOIN job_matches AS scored ON scored.job_id = recent.id
                       AND scored.job_signature = recent.signature
                       AND scored.profile_revision_id = %(revision)s
                       AND scored.preferences_hash = %(digest)s AND scored.algorithm = %(algorithm)s
                     ORDER BY recent.first_seen_at DESC, recent.id DESC LIMIT 10
                 ) AS job) AS recent_listings,
                (SELECT coalesce(jsonb_agg(to_jsonb(activity) ORDER BY occurred_at DESC, event_id DESC), '[]')
                 FROM recent_activity AS activity) AS application_activity,
                (SELECT r.filename FROM profile_revisions AS p
                 LEFT JOIN resume_uploads AS r ON r.id = p.resume_id
                 WHERE p.id = %(revision)s) AS resume_filename
            """,
            {
                "owner": owner,
                "revision": revision,
                "digest": digest,
                "algorithm": ALGORITHM,
                "strategy_rev": REVISION,
            },
        ).fetchone()
        summary["autopilot_live"] = _autopilot_live_snapshot(db, owner, inputs, prefs, summary["as_of"])
        brain = build_career_brain(db, owner)
        decisions = pending_decisions_for_owner(db, owner, brain=brain)
        llm_cfg = resolve_llm_config(db, owner)
        secret_rows = db.execute(
            "SELECT provider, masked_hint, updated_at FROM owner_secrets WHERE owner_id = %s",
            (owner,),
        ).fetchall()
        secret_map = {r["provider"]: r for r in secret_rows}
        inbox_stats = db.execute(
            """SELECT count(*)::int AS total,
                      coalesce(sum(parsed_count), 0)::int AS parsed_jobs,
                      count(*) FILTER (
                          WHERE parsed_count = 0
                            AND (sender ILIKE '%%naukri%%' OR subject ILIKE '%%career opportunity%%' OR subject ILIKE '%%nvite%%')
                      )::int AS pending_naukri_zero,
                      max(created_at) AS latest_at
               FROM job_alerts_inbox WHERE owner_id = %s""",
            (owner,),
        ).fetchone() or {}
        audit_latest = db.execute(
            "SELECT max(updated_at) AS latest_at FROM linkedin_profile_audits WHERE owner_id = %s",
            (owner,),
        ).fetchone() or {}
        doc_count = (db.execute(
            "SELECT count(*)::int AS c FROM saved_documents WHERE owner_id = %s AND kind = 'resume'",
            (owner,),
        ).fetchone() or {}).get("c", 0)
        draft_count = (db.execute(
            "SELECT count(*)::int AS c FROM outreach_drafts WHERE owner_id = %s",
            (owner,),
        ).fetchone() or {}).get("c", 0)
        ext_tokens = (db.execute(
            "SELECT count(*)::int AS c FROM api_tokens WHERE owner_id = %s AND revoked_at IS NULL",
            (owner,),
        ).fetchone() or {}).get("c", 0)
        llm_model = (llm_cfg or {}).get("model") or ""
        summary["integrations_health"] = {
            "llm": {
                "configured": llm_cfg is not None,
                "provider": (llm_cfg or {}).get("provider"),
                "model": llm_model,
                "quota_risk": llm_model in {"gemini-4-hydrogen", "gemini-4-carbon"},
            },
            "gmail": {
                "configured": "gmail" in secret_map,
                "hint": (secret_map.get("gmail") or {}).get("masked_hint") or "",
                "inbox_total": int(inbox_stats.get("total") or 0),
                "parsed_jobs": int(inbox_stats.get("parsed_jobs") or 0),
                "pending_naukri_zero": int(inbox_stats.get("pending_naukri_zero") or 0),
                "latest_at": inbox_stats.get("latest_at"),
            },
            "telegram": {"configured": "telegram" in secret_map},
            "whatsapp": {"configured": "whatsapp" in secret_map},
            "extension_connected": ext_tokens > 0,
            "linkedin_audit_at": audit_latest.get("latest_at"),
            "tailored_resume_count": int(doc_count),
            "outreach_draft_count": int(draft_count),
        }

    for job in summary["recent_listings"]:
        has_score = job.pop("has_score")
        if inputs and not has_score:
            job["score"] = score_job(facts, prefs, job)["score"]
        del job["description"]

    name = next((f["value"] for f in facts if f["kind"] == "name"), None)
    skills = [f["value"] for f in facts if f["kind"] == "skill"]
    years = next((f["value"] for f in facts if f["kind"] == "experience_years"), None)
    ident = brain["identity"]
    domain_profile = infer_domain_profile(prefs.get("target_roles"), details.get("headline", ""), skills)
    summary["role_profile"] = domain_profile
    summary["career_brain"] = ident
    summary["pending_decisions"] = decisions
    summary["source_breakdown"] = source_counts
    summary["funnel"] = {
        "active_jobs": summary["active_job_count"],
        "preferred_matches": summary["preferred_match_count"],
        "skill_aligned": summary["skill_match_count"],
        "tracked": summary["total_tracked_count"],
        "interviewing": (stage_counts or {}).get("interviewing", 0),
        "offers": (stage_counts or {}).get("offers", 0),
    }
    summary["profile_snapshot"] = {
        "has_profile": bool(inputs),
        "revision": revision,
        "name": name or ident.get("name"),
        "experience_years": years or ident.get("experience_years"),
        "skill_count": ident.get("skill_count") or len(skills),
        "target_roles": prefs.get("target_roles", []),
        "locations": prefs.get("locations", []),
        "work_modes": prefs.get("work_modes", []),
        "resume_filename": summary.pop("resume_filename", None) or ident.get("resume_filename"),
    }
    return summary


@router.post("/summary/resolve-decision", dependencies=MUTATION)
def resolve_summary_decision(owner: Annotated[int, Depends(require_owner)], data: DecisionResolveIn):
    with connect() as db:
        result = resolve_owner_decision(db, owner, data.decision_id, action=data.action, value=data.value)
    return result
