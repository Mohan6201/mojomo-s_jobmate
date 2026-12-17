from typing import Annotated

from fastapi import APIRouter, Depends

from .auth import public_origin, require_owner
from .db import connect
from .google_oidc import google_settings
from .llm import resolve_llm_config
from .vault import list_secret_summaries

router = APIRouter(prefix="/api", tags=["Integrations"])
Owner = Annotated[int, Depends(require_owner)]


@router.get("/integrations")
def read_integrations(owner: Owner):
    with connect() as db:
        google_cfg = google_settings(public_origin(), db=db)
        account = db.execute(
            "SELECT email, role, google_subject IS NOT NULL AS google_linked, previews_paused FROM owner WHERE id = %s",
            (owner,),
        ).fetchone()
        boards = db.execute(
            """SELECT count(*) AS total,
                      count(*) FILTER (WHERE b.enabled) AS enabled,
                      count(*) FILTER (WHERE COALESCE(s.failures, 0) > 0 AND COALESCE(s.error_category, '') <> 'http_429') AS failing,
                      count(*) FILTER (WHERE COALESCE(s.failures, 0) > 0 AND s.error_category = 'http_429') AS rate_limited,
                      max(s.last_success_at) AS last_sync_at
               FROM job_boards AS b
               LEFT JOIN ingestion_status AS s ON s.source = b.source AND s.board = b.board"""
        ).fetchone()
        active_jobs = db.execute("SELECT count(*) AS count FROM matchable_jobs").fetchone()["count"]
        dry_runs = db.execute(
            """SELECT count(*) FILTER (WHERE state = 'queued') AS queued,
                      count(*) FILTER (WHERE state = 'needs_approval') AS needs_approval,
                      count(*) FILTER (WHERE state = 'approved') AS approved
               FROM application_dry_runs WHERE owner_id = %s""",
            (owner,),
        ).fetchone()
        outreach = db.execute(
            "SELECT count(*) AS drafts FROM outreach_drafts WHERE owner_id = %s",
            (owner,),
        ).fetchone()
        secrets_map = list_secret_summaries(db, owner)
        llm_cfg = resolve_llm_config(db, owner)
        alert_count = db.execute(
            "SELECT COALESCE(sum(parsed_count), 0) AS ingested FROM job_alerts_inbox WHERE owner_id = %s",
            (owner,),
        ).fetchone()["ingested"]
        agent_runs = db.execute(
            "SELECT count(*) AS total FROM agent_runs WHERE owner_id = %s",
            (owner,),
        ).fetchone()["total"]

        shared_google_client = bool(
            google_cfg
            or (secrets_map.get("google_oauth_app") or {}).get("configured")
            or db.execute(
                "SELECT 1 FROM owner_secrets WHERE owner_id = 1 AND category = 'google_oauth_app' LIMIT 1"
            ).fetchone()
        )
        role = (account or {}).get("role") or ("admin" if owner == 1 else "member")

    tg = secrets_map.get("telegram") or {}
    wa = secrets_map.get("whatsapp") or {}
    gm = secrets_map.get("gmail") or {}
    az = secrets_map.get("adzuna_in") or {}
    sp = secrets_map.get("serpapi_jobs") or {}

    return {
        "google_oauth": {
            "configured": google_cfg is not None,
            "linked": bool(account and account["google_linked"]),
            "owner_email": (account or {}).get("email") or (google_cfg.owner_email if google_cfg else None),
            "role": role,
        },
        "llm": {
            "configured": llm_cfg is not None,
            "provider": llm_cfg["provider"] if llm_cfg else None,
            "model": llm_cfg["model"] if llm_cfg else None,
            "masked_hint": (secrets_map.get("llm") or {}).get("masked_hint", ""),
        },
        "gmail": {
            "configured": bool(gm.get("configured")),
            "mode": (gm.get("metadata") or {}).get("mode"),
            "email": (gm.get("metadata") or {}).get("email"),
            "enabled": (gm.get("metadata") or {}).get("enabled", True),
            "alerts_ingested": alert_count,
            "oauth_ready": shared_google_client,
            "oauth_redirect_uri": f"{public_origin()}/api/channels/gmail/oauth/callback",
        },
        "telegram": {
            "configured": bool(tg.get("configured")),
            "paired": bool((tg.get("metadata") or {}).get("paired")),
            "bot_username": (tg.get("metadata") or {}).get("bot_username"),
            "pair_code": (tg.get("metadata") or {}).get("pair_code"),
            "chat_id_hint": (tg.get("metadata") or {}).get("chat_id_hint"),
            "enabled": (tg.get("metadata") or {}).get("enabled", True),
        },
        "whatsapp": {
            "configured": bool(wa.get("configured")),
            "mode": (wa.get("metadata") or {}).get("mode"),
            "to_hint": (wa.get("metadata") or {}).get("to_hint"),
            "enabled": (wa.get("metadata") or {}).get("enabled", True),
        },
        "adzuna_in": {
            "configured": bool(az.get("configured")),
            "app_id_hint": (az.get("metadata") or {}).get("app_id_hint"),
            "last_sync_at": (az.get("metadata") or {}).get("last_sync_at"),
            "last_count": (az.get("metadata") or {}).get("last_count", 0),
        },
        "serpapi_jobs": {
            "configured": bool(sp.get("configured")),
            "key_hint": (sp.get("metadata") or {}).get("key_hint"),
            "last_sync_at": (sp.get("metadata") or {}).get("last_sync_at"),
            "last_count": (sp.get("metadata") or {}).get("last_count", 0),
        },
        "agents": {
            "runs_total": agent_runs,
        },
        "ingestion": {
            "board_count": boards["total"],
            "enabled_boards": boards["enabled"],
            "failing_boards": boards["failing"],
            "rate_limited_boards": boards["rate_limited"],
            "active_jobs": active_jobs,
            "last_sync_at": boards["last_sync_at"],
        },
        "dry_run": {
            "paused": bool(account and account["previews_paused"]),
            "queued": dry_runs["queued"],
            "needs_approval": dry_runs["needs_approval"],
            "approved": dry_runs["approved"],
        },
        "outreach": {
            "saved_drafts": outreach["drafts"],
        },
        "extension": {
            "name": "Jobmate Companion",
            "version": "0.4.0",
            "supported_hosts": [
                "boards.greenhouse.io",
                "job-boards.greenhouse.io",
                "jobs.lever.co",
                "jobs.eu.lever.co",
                "jobs.ashbyhq.com",
                "*.myworkdayjobs.com",
                "jobs.smartrecruiters.com",
                "www.linkedin.com",
                "www.naukri.com",
            ],
        },
    }
