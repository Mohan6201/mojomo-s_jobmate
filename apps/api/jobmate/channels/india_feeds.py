"""Adzuna India (country=in) live Chennai / Bengaluru-Hybrid / Remote feed ingestion."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import re
from typing import Any

import requests

from ..matches import current_inputs, rebuild_unscored
from ..vault import load_secret, mask_secret, save_secret

ADZUNA_SEARCH_URL = "https://api.adzuna.com/v1/api/jobs/in/search/{page}"


def _clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    return " ".join(text.split())[:15000]


def _detect_workplace(title: str, description: str, location_name: str) -> str | None:
    corpus = f"{title} {location_name} {description[:1500]}".casefold()
    if "hybrid" in corpus:
        return "hybrid"
    if "work from home" in corpus or "fully remote" in corpus or "remote" in title.casefold() or location_name.casefold() == "remote":
        return "remote"
    if "on-site" in corpus or "onsite" in corpus or "work from office" in corpus:
        return "onsite"
    return "onsite" if "chennai" in location_name.casefold() else None


def save_adzuna_config(db, owner_id: int, app_id: str, app_key: str, enabled: bool = True) -> dict[str, Any]:
    clean_id = app_id.strip()
    clean_key = app_key.strip()
    if not clean_id or not clean_key:
        raise ValueError("Adzuna App ID and App Key are required")
    probe = requests.get(
        ADZUNA_SEARCH_URL.format(page=1),
        params={"app_id": clean_id, "app_key": clean_key, "what": "DevOps", "where": "Chennai", "results_per_page": 1},
        timeout=10,
    )
    if probe.status_code != 200:
        raise ValueError(f"Adzuna API verification failed (HTTP {probe.status_code})")
    payload = {"app_id": clean_id, "app_key": clean_key, "enabled": enabled}
    metadata = {"enabled": enabled, "app_id_hint": mask_secret(clean_id, 4, 2), "updated_at": datetime.now(timezone.utc).isoformat()}
    save_secret(db, owner_id, "adzuna_in", payload, masked_hint=f"Adzuna IN ({mask_secret(clean_id, 4, 2)})", metadata=metadata)
    return metadata


def sync_adzuna_india_jobs(db, owner_id: int) -> dict[str, Any]:
    secret, meta = load_secret(db, owner_id, "adzuna_in")
    if not secret or not secret.get("app_id") or not secret.get("app_key"):
        raise ValueError("Connect Adzuna India API (App ID & Key from developer.adzuna.com) in Settings first")

    inputs = current_inputs(db, owner_id)
    prefs = inputs[2] if inputs else {}
    roles = list(prefs.get("target_roles") or ["DevOps Engineer", "Site Reliability Engineer", "Cloud Engineer"])
    role_query = " OR ".join(roles[:3])

    searches = [
        {"what": "DevOps OR SRE OR Cloud Engineer", "where": "Chennai", "max_days_old": 14, "results_per_page": 25},
        {"what": "DevOps OR SRE Hybrid", "where": "Bengaluru", "max_days_old": 14, "results_per_page": 20},
        {"what": role_query[:120], "where": "India", "title_only": "DevOps SRE Cloud Platform", "max_days_old": 14, "results_per_page": 15},
    ]

    inserted = 0
    seen_urls: set[str] = set()
    for query_params in searches:
        try:
            res = requests.get(
                ADZUNA_SEARCH_URL.format(page=1),
                params={
                    "app_id": secret["app_id"],
                    "app_key": secret["app_key"],
                    "sort_by": "date",
                    **query_params,
                },
                timeout=12,
            )
            if res.status_code != 200:
                continue
            results = res.json().get("results") or []
        except Exception:
            continue

        for item in results:
            apply_url = str(item.get("redirect_url") or "").strip().split("?")[0]
            if not apply_url.startswith("https://") or apply_url in seen_urls:
                continue
            seen_urls.add(apply_url)
            title = str(item.get("title") or "").strip()[:500]
            company = str((item.get("company") or {}).get("display_name") or "Direct Employer").strip()[:200]
            loc_name = str((item.get("location") or {}).get("display_name") or query_params["where"]).strip()[:240]
            if not title:
                continue
            desc = _clean_text(str(item.get("description") or title))
            workplace = _detect_workplace(title, desc, loc_name)
            group_hash = hashlib.sha256(f"{' '.join(company.casefold().split())}\0{' '.join(title.casefold().split())}".encode()).hexdigest()

            created_raw = item.get("created")
            source_ts = None
            if isinstance(created_raw, str) and created_raw:
                try:
                    source_ts = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                except ValueError:
                    source_ts = None

            row = db.execute(
                """INSERT INTO jobs (apply_url, company, title, company_title_hash, locations, workplace, description, ats_type)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, 'external')
                   ON CONFLICT (apply_url) DO UPDATE SET last_seen_at = now(),
                       description = CASE WHEN length(excluded.description) > length(jobs.description) THEN excluded.description ELSE jobs.description END,
                       workplace = COALESCE(excluded.workplace, jobs.workplace)
                   RETURNING id""",
                (apply_url, company, title, group_hash, [loc_name], workplace, desc),
            ).fetchone()
            ext_id = str(item.get("id") or group_hash[:24])
            db.execute(
                """INSERT INTO job_observations (source, board, external_id, job_id, listing_url, source_timestamp, source_timestamp_kind)
                   VALUES ('adzuna_in', %s, %s, %s, %s, %s, 'first_published')
                   ON CONFLICT (source, board, external_id) DO UPDATE SET last_seen_at = now(), expired_at = NULL""",
                (query_params["where"].lower(), ext_id, row["id"], apply_url, source_ts),
            )
            inserted += 1

    if inputs is not None and inserted:
        rebuild_unscored(db, owner_id, inputs, limit=500)

    save_secret(
        db,
        owner_id,
        "adzuna_in",
        secret,
        masked_hint=meta.get("masked_hint", "Adzuna IN"),
        metadata={**(meta.get("metadata") or {}), "last_sync_at": datetime.now(timezone.utc).isoformat(), "last_count": inserted},
    )
    return {"synced_count": inserted}


# ---------------------------------------------------------------------------
# SerpApi Google Jobs (Chennai / Bengaluru-Hybrid / LinkedIn+Naukri Aggregate)
# ---------------------------------------------------------------------------

SERPAPI_SEARCH_URL = "https://serpapi.com/search.json"


def _ats_from_url(url: str) -> str:
    low = url.casefold()
    for token, ats in (
        ("greenhouse.io", "greenhouse"),
        ("lever.co", "lever"),
        ("ashbyhq.com", "ashby"),
        ("myworkdayjobs.com", "workday"),
        ("smartrecruiters.com", "smartrecruiters"),
        ("workable.com", "workable"),
        ("pinpointhq.com", "pinpoint"),
        ("rippling.com", "rippling"),
        ("linkedin.com", "linkedin"),
        ("naukri.com", "naukri"),
    ):
        if token in low:
            return ats
    return "external"


def save_serpapi_config(db, owner_id: int, api_key: str, enabled: bool = True) -> dict[str, Any]:
    clean_key = api_key.strip()
    if len(clean_key) < 12:
        raise ValueError("Valid SerpApi API key is required")
    probe = requests.get(
        SERPAPI_SEARCH_URL,
        params={"engine": "google_jobs", "q": "DevOps Engineer Chennai", "api_key": clean_key, "gl": "in", "hl": "en"},
        timeout=12,
    )
    if probe.status_code != 200:
        raise ValueError(f"SerpApi verification failed (HTTP {probe.status_code})")
    payload = {"api_key": clean_key, "enabled": enabled}
    metadata = {
        "enabled": enabled,
        "key_hint": mask_secret(clean_key, 4, 4),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    save_secret(db, owner_id, "serpapi_jobs", payload, masked_hint=f"SerpApi ({mask_secret(clean_key, 4, 4)})", metadata=metadata)
    return metadata


def sync_serpapi_google_jobs(db, owner_id: int) -> dict[str, Any]:
    secret, meta = load_secret(db, owner_id, "serpapi_jobs")
    if not secret or not secret.get("api_key"):
        raise ValueError("Connect a SerpApi key from serpapi.com (250 free searches/mo) in Settings first")

    inputs = current_inputs(db, owner_id)
    searches = [
        {"q": "DevOps OR SRE OR Cloud Engineer Chennai", "location": "Chennai, Tamil Nadu, India"},
        {"q": "DevOps OR SRE Hybrid Bengaluru", "location": "Bengaluru, Karnataka, India"},
    ]
    inserted = 0
    seen_urls: set[str] = set()
    for sp in searches:
        try:
            res = requests.get(
                SERPAPI_SEARCH_URL,
                params={"engine": "google_jobs", "api_key": secret["api_key"], "gl": "in", "hl": "en", **sp},
                timeout=14,
            )
            if res.status_code != 200:
                continue
            rows = res.json().get("jobs_results") or []
        except Exception:
            continue

        for item in rows[:25]:
            title = str(item.get("title") or "").strip()[:500]
            company = str(item.get("company_name") or "Employer").strip()[:200]
            loc_text = str(item.get("location") or sp["location"]).strip()[:240]
            desc = _clean_text(str(item.get("description") or title))
            apply_opts = [opt for opt in (item.get("apply_options") or []) if isinstance(opt, dict) and str(opt.get("link") or "").startswith("https://")]
            apply_url = ""
            for opt in apply_opts:
                link = str(opt["link"]).split("?")[0]
                if "naukri" not in link.casefold() and "linkedin" not in link.casefold():
                    apply_url = link
                    break
            if not apply_url and apply_opts:
                apply_url = str(apply_opts[0]["link"]).split("?")[0]
            if not apply_url or not title or apply_url in seen_urls:
                continue
            seen_urls.add(apply_url)

            ext = item.get("detected_extensions") or {}
            if ext.get("work_from_home") or "remote" in loc_text.casefold():
                workplace = "remote"
            else:
                workplace = _detect_workplace(title, desc, loc_text)
            ats = _ats_from_url(apply_url)
            group_hash = hashlib.sha256(f"{' '.join(company.casefold().split())}\0{' '.join(title.casefold().split())}".encode()).hexdigest()

            row = db.execute(
                """INSERT INTO jobs (apply_url, company, title, company_title_hash, locations, workplace, description, ats_type)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (apply_url) DO UPDATE SET last_seen_at = now(),
                       description = CASE WHEN length(excluded.description) > length(jobs.description) THEN excluded.description ELSE jobs.description END,
                       workplace = COALESCE(excluded.workplace, jobs.workplace)
                   RETURNING id""",
                (apply_url, company, title, group_hash, [loc_text], workplace, desc, ats),
            ).fetchone()
            ext_id = str(item.get("job_id") or group_hash[:24])[:180]
            db.execute(
                """INSERT INTO job_observations (source, board, external_id, job_id, listing_url, source_timestamp, source_timestamp_kind)
                   VALUES ('google_jobs', %s, %s, %s, %s, now(), 'first_published')
                   ON CONFLICT (source, board, external_id) DO UPDATE SET last_seen_at = now(), expired_at = NULL""",
                (sp["location"].split(",")[0].lower(), ext_id, row["id"], apply_url),
            )
            inserted += 1

    if inputs is not None and inserted:
        rebuild_unscored(db, owner_id, inputs, limit=500)

    save_secret(
        db,
        owner_id,
        "serpapi_jobs",
        secret,
        masked_hint=meta.get("masked_hint", "SerpApi"),
        metadata={**(meta.get("metadata") or {}), "last_sync_at": datetime.now(timezone.utc).isoformat(), "last_count": inserted},
    )
    return {"synced_count": inserted}
