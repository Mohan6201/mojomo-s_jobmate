from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Query
import requests

from .auth import require_owner
from .db import connect

router = APIRouter(prefix="/api", tags=["Discovery & Autocomplete"])
Owner = Annotated[int, Depends(require_owner)]

_GEO_CACHE: dict[str, tuple[float, list[dict[str, str]]]] = {}
_CACHE_TTL = 3600

GLOBAL_HUBS = [
    "Remote",
    "Chennai, India",
    "Bengaluru, India",
    "Hyderabad, India",
    "Pune, India",
    "Mumbai, India",
    "Delhi NCR, India",
    "London, United Kingdom",
    "Dublin, Ireland",
    "Berlin, Germany",
    "Amsterdam, Netherlands",
    "Singapore",
    "Dubai, United Arab Emirates",
    "San Francisco, United States",
    "New York, United States",
    "Seattle, United States",
    "Austin, United States",
    "Toronto, Canada",
    "Sydney, Australia",
]

ROLE_TAXONOMY = [
    "AWS DevOps Engineer",
    "DevOps Engineer",
    "Site Reliability Engineer",
    "Platform Engineer",
    "Cloud Infrastructure Engineer",
    "Kubernetes Engineer",
    "DevSecOps Engineer",
    "Backend Engineer",
    "Full Stack Engineer",
    "Frontend Engineer",
    "Software Engineer",
    "Staff Software Engineer",
    "Data Engineer",
    "Machine Learning Engineer",
    "AI Engineer",
    "Security Engineer",
    "Product Manager",
    "Engineering Manager",
    "QA Automation Engineer",
    "Solutions Architect",
]


def _format_osm_place(item: dict) -> str:
    addr = item.get("address") or {}
    country = (addr.get("country") or "").strip()
    city = (
        addr.get("city")
        or addr.get("town")
        or addr.get("municipality")
        or addr.get("state_district")
        or addr.get("state")
        or ""
    ).strip()
    if city and country and city.casefold() != country.casefold():
        return f"{city}, {country}"
    if city:
        return city
    if country:
        return country
    display = (item.get("display_name") or "").split(",")
    return ", ".join(part.strip() for part in display[:2] if part.strip())[:140]


def _query_nominatim(query: str) -> list[dict[str, str]]:
    key = query.casefold()
    cached = _GEO_CACHE.get(key)
    now = time.monotonic()
    if cached and now - cached[0] < _CACHE_TTL:
        return cached[1]
    results: list[dict[str, str]] = []
    try:
        res = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "jsonv2", "addressdetails": 1, "limit": 8},
            headers={"User-Agent": "MOJOMO-Jobmate/2.0 (self-hosted)"},
            timeout=3.5,
        )
        if res.status_code == 200:
            for item in res.json():
                label = _format_osm_place(item)
                if label:
                    results.append({"label": label, "source": "live_geo"})
    except Exception:
        pass
    _GEO_CACHE[key] = (now, results)
    return results


@router.get("/locations/suggest")
def suggest_locations(owner: Owner, q: str = Query("", max_length=100)):
    del owner
    clean = " ".join(q.split()).strip()
    seen: set[str] = set()
    suggestions: list[dict[str, str]] = []

    def add(label: str, source: str):
        norm = label.strip()
        if not norm or len(norm) > 140:
            return
        key = norm.casefold()
        if key not in seen:
            seen.add(key)
            suggestions.append({"label": norm, "source": source})

    if not clean:
        for hub in GLOBAL_HUBS[:14]:
            add(hub, "hub")
        return {"suggestions": suggestions}

    # 1. Matching live geographies from Nominatim
    for item in _query_nominatim(clean):
        add(item["label"], item["source"])

    # 2. Matching employer locations already in active ingested jobs
    with connect() as db:
        rows = db.execute(
            """SELECT DISTINCT loc
               FROM matchable_jobs, LATERAL unnest(locations) AS loc
               WHERE loc ILIKE %s
               LIMIT 10""",
            (f"%{clean}%",),
        ).fetchall()
    for row in rows:
        add(row["loc"], "jobs")

    # 3. Matching curated global hubs
    for hub in GLOBAL_HUBS:
        if clean.casefold() in hub.casefold():
            add(hub, "hub")

    return {"suggestions": suggestions[:15]}


@router.get("/roles/suggest")
def suggest_roles(owner: Owner, q: str = Query("", max_length=100)):
    del owner
    clean = " ".join(q.split()).strip()
    seen: set[str] = set()
    suggestions: list[dict[str, str]] = []

    def add(title: str, source: str):
        norm = title.strip()[:120]
        if not norm:
            return
        key = norm.casefold()
        if key not in seen:
            seen.add(key)
            suggestions.append({"label": norm, "source": source})

    for role in ROLE_TAXONOMY:
        if not clean or clean.casefold() in role.casefold():
            add(role, "taxonomy")

    if clean:
        with connect() as db:
            rows = db.execute(
                """SELECT title, count(*) AS c
                   FROM matchable_jobs
                   WHERE title ILIKE %s
                   GROUP BY title
                   ORDER BY c DESC, title ASC
                   LIMIT 10""",
                (f"%{clean}%",),
            ).fetchall()
        for row in rows:
            add(row["title"], "jobs")

    return {"suggestions": suggestions[:15]}


def _probe_one(source: str, slug: str) -> dict | None:
    try:
        if source == "greenhouse":
            res = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=4)
            if res.status_code == 200:
                count = len(res.json().get("jobs") or [])
                return {"source": "greenhouse", "board": slug, "active_jobs": count}
        elif source == "lever":
            res = requests.get(f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=4)
            if res.status_code == 200 and isinstance(res.json(), list):
                return {"source": "lever", "board": slug, "active_jobs": len(res.json())}
        elif source == "ashby":
            res = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=4)
            if res.status_code == 200:
                count = len(res.json().get("jobs") or [])
                return {"source": "ashby", "board": slug, "active_jobs": count}
        elif source == "smartrecruiters":
            res = requests.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=5", timeout=4)
            if res.status_code == 200:
                total = int(res.json().get("totalFound") or len(res.json().get("content") or []))
                if total > 0:
                    return {"source": "smartrecruiters", "board": slug, "active_jobs": total}
        elif source == "recruitee":
            res = requests.get(f"https://{slug}.recruitee.com/api/offers/", timeout=4)
            if res.status_code == 200:
                count = len(res.json().get("offers") or [])
                return {"source": "recruitee", "board": slug, "active_jobs": count}
        elif source == "workable":
            res = requests.get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}", timeout=4)
            if res.status_code == 200:
                count = len(res.json().get("jobs") or [])
                if count > 0:
                    return {"source": "workable", "board": slug, "active_jobs": count}
        elif source == "pinpoint":
            res = requests.get(f"https://{slug}.pinpointhq.com/postings.json", timeout=4)
            if res.status_code == 200:
                count = len(res.json().get("data") or [])
                if count > 0:
                    return {"source": "pinpoint", "board": slug, "active_jobs": count}
        elif source == "rippling":
            res = requests.get(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs", timeout=4)
            if res.status_code == 200 and isinstance(res.json(), list):
                count = len(res.json())
                if count > 0:
                    return {"source": "rippling", "board": slug, "active_jobs": count}
    except Exception:
        return None
    return None


@router.get("/boards/probe")
def probe_company_boards(owner: Owner, company: str = Query(..., min_length=2, max_length=100)):
    del owner
    base = re.sub(r"[^a-z0-9]+", "", company.casefold())
    hyphen = re.sub(r"[^a-z0-9]+", "-", company.casefold()).strip("-")
    slugs = list(dict.fromkeys(s for s in (base, hyphen) if s))
    if not slugs:
        return {"matches": []}
    slug = slugs[0]
    providers = ("greenhouse", "lever", "ashby", "workable", "pinpoint", "rippling", "recruitee")
    matches: list[dict] = []
    with ThreadPoolExecutor(max_workers=7) as pool:
        for res in pool.map(lambda p: _probe_one(p, slug), providers):
            if res is not None:
                matches.append({**res, "company": company.strip()})
    return {"matches": matches}
