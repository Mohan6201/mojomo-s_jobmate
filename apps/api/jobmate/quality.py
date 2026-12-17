"""Legitimacy, freshness, and Chennai/Hybrid callback-readiness scoring helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

AGENCY_PATTERNS = re.compile(
    r"\b(?:teksystems|randstad|adecco|quess|teamlease|manpower|kelly services|robert half|"
    r"apex systems|insight global|collabera|hcl\s+tech\s+vendor|staffing\s+(?:partner|agency)|"
    r"recruitment\s+(?:firm|agency|consultancy)|confidential\s+client|direct\s+client|"
    r"hiring\s+for\s+(?:one\s+of\s+)?(?:our|a)\s+(?:reputed\s+)?client|c2h|corp[\s-]to[\s-]corp)\b",
    re.I,
)


def evaluate_job_quality(
    *,
    company: str,
    title: str,
    description: str = "",
    ats_type: str = "",
    locations: list[str] | tuple[str, ...] = (),
    workplace: str | None = None,
    first_seen_at: datetime | None = None,
    source_timestamp: datetime | None = None,
    components: dict[str, Any] | None = None,
    referrer_count: int = 0,
    now: datetime | None = None,
) -> dict[str, Any]:
    clock = now or datetime.now(timezone.utc)
    published = source_timestamp or first_seen_at
    age_days: int | None = None
    freshness = "unknown"
    freshness_label = "Date unverified"
    if published is not None:
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        delta = max(0.0, (clock - published).total_seconds() / 86_400.0)
        age_days = int(round(delta))
        if delta <= 2.0:
            freshness = "fresh_48h"
            freshness_label = "Fresh <48h"
        elif delta <= 14.0:
            freshness = "active"
            freshness_label = f"Active ({age_days}d)"
        elif delta <= 21.0:
            freshness = "aging"
            freshness_label = f"Aging ({age_days}d)"
        else:
            freshness = "stale"
            freshness_label = f"Stale ({age_days}d evergreen)"

    corpus = f"{company} {title} {description[:2500]}"
    is_agency = bool(AGENCY_PATTERNS.search(corpus))
    if "[Referral Channel" in description or referrer_count > 0:
        source_tier = "referral_channel"
        source_label = "Referral Channel Post"
    elif is_agency:
        source_tier = "agency"
        source_label = "Staffing / Agency"
    else:
        source_tier = "direct_employer"
        source_label = "Direct Employer"

    loc_ev = ((components or {}).get("location") or {}).get("evidence") or {}
    effective_mode = workplace or loc_ev.get("workplace") or ""
    loc_text = " ".join(str(x) for x in (locations or ())).casefold()
    in_chennai = "chennai" in loc_text
    in_bengaluru = "bengaluru" in loc_text or "bangalore" in loc_text

    if in_chennai and effective_mode == "hybrid":
        tier_label = "1st Pref · Chennai Hybrid"
    elif in_chennai and effective_mode == "onsite":
        tier_label = "2nd Pref · Chennai Onsite"
    elif in_chennai:
        tier_label = "Chennai Direct"
    elif in_bengaluru and effective_mode == "hybrid":
        tier_label = "3rd Pref · Bengaluru Hybrid"
    elif effective_mode == "remote":
        tier_label = "Eligible · Remote"
    else:
        tier_label = ""

    callback_score = 50
    if source_tier == "referral_channel" or referrer_count > 0:
        callback_score += 25
    elif source_tier == "direct_employer":
        callback_score += 12
    else:
        callback_score -= 22

    if freshness == "fresh_48h":
        callback_score += 18
    elif freshness == "active":
        callback_score += 10
    elif freshness == "stale":
        callback_score -= 20

    if tier_label.startswith("1st Pref"):
        callback_score += 10
    elif tier_label.startswith("2nd Pref") or tier_label.startswith("3rd Pref"):
        callback_score += 6
    callback_score = max(5, min(99, callback_score))

    if referrer_count > 0 or source_tier == "referral_channel":
        hint = "Verified referrer/channel signal — prioritize warm referral message alongside ATS submission."
    elif is_agency:
        hint = "Third-party staffing/agency indicators found — verify end-client before sharing documents."
    elif freshness == "stale":
        hint = "Older posting (>21 days) — verify headcount is still open via a Chennai recruiter DM before investing time."
    else:
        hint = "Fresh direct-employer role — strong candidate for first-wave apply + LinkedIn hiring manager note."

    return {
        "source_tier": source_tier,
        "source_label": source_label,
        "is_agency": is_agency,
        "freshness": freshness,
        "freshness_label": freshness_label,
        "age_days": age_days,
        "location_tier": tier_label,
        "referrer_count": referrer_count,
        "callback_readiness": callback_score,
        "hint": hint,
    }
