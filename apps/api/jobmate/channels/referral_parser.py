"""Parse and ingest forwarded Telegram/WhatsApp referral-channel job posts."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import re
from typing import Any

from ..llm import complete_json, resolve_llm_config
from ..matches import current_inputs, rebuild_unscored
from .gmail import _ats_for_url, _clean_job_url

URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.I)
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
TG_HANDLE_RE = re.compile(r"(?:^|\s)(@[a-zA-Z0-9_]{4,32})\b")
LINKEDIN_RE = re.compile(r"https?://(?:www\.)?linkedin\.com/in/[a-zA-Z0-9_-]+/?", re.I)
WA_HEADER_RE = re.compile(r"^(?:\[?\d{1,2}/\d{1,2}/\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[apAP][mM])?\]?\s*-\s*[^:]{1,60}:\s*)")


def _detect_mode(text: str) -> str | None:
    low = text.casefold()
    if "hybrid" in low:
        return "hybrid"
    if "remote" in low or "wfh" in low or "work from home" in low:
        return "remote"
    if "onsite" in low or "on-site" in low or "wfo" in low or "work from office" in low:
        return "onsite"
    return None


def _detect_locations(text: str) -> list[str]:
    low = text.casefold()
    found: list[str] = []
    for city, norm in (
        ("chennai", "Chennai, India"),
        ("bengaluru", "Bengaluru, India"),
        ("bangalore", "Bengaluru, India"),
        ("hyderabad", "Hyderabad, India"),
        ("pune", "Pune, India"),
        ("mumbai", "Mumbai, India"),
        ("remote", "Remote"),
    ):
        if city in low and norm not in found:
            found.append(norm)
    if not found and "india" in low:
        found.append("India")
    return found or ["Chennai, India"]


def _split_chunks(raw_text: str) -> list[str]:
    lines = raw_text.splitlines()
    chunks: list[str] = []
    current: list[str] = []
    has_wa_headers = any(WA_HEADER_RE.match(line.strip()) for line in lines[:25])
    for line in lines:
        stripped = line.strip()
        if has_wa_headers and WA_HEADER_RE.match(stripped):
            if current:
                chunks.append("\n".join(current).strip())
                current = []
            cleaned = WA_HEADER_RE.sub("", stripped).strip()
            if cleaned:
                current.append(cleaned)
            continue
        if stripped in {"---", "===", "***"}:
            if current:
                chunks.append("\n".join(current).strip())
                current = []
            continue
        current.append(line)
    if current:
        chunks.append("\n".join(current).strip())
    if len(chunks) == 1 and "\n\n" in chunks[0]:
        paras = [p.strip() for p in chunks[0].split("\n\n") if len(p.strip()) >= 25]
        if len(paras) > 1:
            return paras[:25]
    return [c for c in chunks if len(c) >= 20][:25]


def _extract_fallback(raw_text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for chunk in _split_chunks(raw_text):
        urls = [_clean_job_url(m.group(0)) for m in URL_RE.finditer(chunk)]
        urls = [u for u in urls if u and not u.startswith("https://chat.whatsapp.com/") and not u.startswith("https://t.me/joinchat")]
        emails = EMAIL_RE.findall(chunk)
        li_match = LINKEDIN_RE.search(chunk)
        tg_match = TG_HANDLE_RE.search(chunk)

        if not urls and not emails and not li_match and not tg_match:
            continue
        if not any(kw in chunk.casefold() for kw in ("hiring", "devops", "sre", "cloud", "engineer", "developer", "refer", "apply", "role", "opening", "position", "aws", "kubernetes")):
            continue

        lines = [ln.strip(" •*-:") for ln in chunk.splitlines() if ln.strip()]
        title = "DevOps / Cloud Engineer"
        company = "Referral Opportunity"
        for ln in lines[:6]:
            m = re.search(r"(?:role|position|title|opening)\s*[:\-]\s*(.+)", ln, re.I)
            if m:
                title = m.group(1).strip()[:140]
            cm = re.search(r"(?:company|org|client|at)\s*[:\-]\s*(.+)", ln, re.I)
            if cm:
                company = cm.group(1).strip()[:100]
            elif " - " in ln and len(ln) < 90 and not ln.lower().startswith("http"):
                parts = [p.strip() for p in ln.split(" - ", 1)]
                if parts[0] and parts[1]:
                    company, title = parts[0][:100], parts[1][:140]

        items.append(
            {
                "company": company,
                "title": title,
                "locations": _detect_locations(chunk),
                "workplace": _detect_mode(chunk),
                "apply_url": urls[0] if urls else "",
                "referrer_email": emails[0] if emails else "",
                "referrer_linkedin": li_match.group(0) if li_match else "",
                "referrer_handle": tg_match.group(1) if tg_match else "",
                "referrer_name": (emails[0].split("@")[0].replace(".", " ").title() if emails else (tg_match.group(1) if tg_match else "Referral Contact")),
                "description": chunk[:4000],
            }
        )
    return items[:15]


def extract_referral_jobs(raw_text: str, llm_cfg: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], str]:
    clean = (raw_text or "").strip()
    if len(clean) < 15:
        return [], "none"
    if llm_cfg:
        prompt = (
            "Extract real job & referral opportunities from these WhatsApp/Telegram channel posts.\n"
            "Ignore casual chat or scam spam without an employer, role, or contact.\n"
            "Return valid JSON ONLY with key `jobs` (array of up to 15 objects):\n"
            "- `company`: employer name\n"
            "- `title`: role title\n"
            "- `locations`: array of locations e.g. [\"Chennai, India\"] or [\"Bengaluru, India\"] or [\"Remote\"]\n"
            "- `workplace`: one of \"hybrid\", \"onsite\", \"remote\", or null\n"
            "- `apply_url`: direct job/form URL if present else \"\"\n"
            "- `referrer_name`: person offering referral if mentioned else \"\"\n"
            "- `referrer_email`: email if present else \"\"\n"
            "- `referrer_linkedin`: linkedin profile URL if present else \"\"\n"
            "- `referrer_handle`: @handle if present else \"\"\n"
            "- `description`: concise skills/experience/CTA summary grounded strictly in the post.\n\n"
            f"RAW MESSAGES:\n{clean[:9000]}"
        )
        try:
            payload, model = complete_json(
                prompt,
                system="Accurate recruiting message parser. Never fabricate links or emails not in the text.",
                config=llm_cfg,
                timeout=16,
            )
            parsed = payload.get("jobs") or []
            if isinstance(parsed, list) and parsed:
                normalized: list[dict[str, Any]] = []
                for item in parsed[:15]:
                    if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                        continue
                    locs = [str(x).strip()[:120] for x in (item.get("locations") or []) if str(x).strip()]
                    mode = str(item.get("workplace") or "").strip().lower()
                    normalized.append(
                        {
                            "company": str(item.get("company") or "Referral Opportunity").strip()[:200],
                            "title": str(item.get("title") or "").strip()[:300],
                            "locations": locs or _detect_locations(clean),
                            "workplace": mode if mode in {"hybrid", "onsite", "remote"} else _detect_mode(clean),
                            "apply_url": _clean_job_url(str(item.get("apply_url") or "")),
                            "referrer_name": str(item.get("referrer_name") or "").strip()[:140],
                            "referrer_email": str(item.get("referrer_email") or "").strip()[:160],
                            "referrer_linkedin": str(item.get("referrer_linkedin") or "").strip()[:240],
                            "referrer_handle": str(item.get("referrer_handle") or "").strip()[:80],
                            "description": str(item.get("description") or clean[:2000]).strip()[:5000],
                        }
                    )
                if normalized:
                    return normalized, model
        except Exception:
            pass
    return _extract_fallback(clean), "deterministic"


def ingest_referral_messages(
    db,
    owner_id: int,
    raw_text: str,
    *,
    source_channel: str = "channel_paste",
) -> dict[str, Any]:
    llm_cfg = resolve_llm_config(db, owner_id)
    extracted, model_used = extract_referral_jobs(raw_text, llm_cfg=llm_cfg)
    if not extracted:
        return {"ingested": 0, "referrers_saved": 0, "drafts_created": 0, "model": model_used, "items": []}

    details = db.execute("SELECT full_name, headline FROM profile_details WHERE owner_id = %s", (owner_id,)).fetchone() or {}
    sender_name = details.get("full_name") or "Candidate"
    inputs = current_inputs(db, owner_id)

    ingested_items: list[dict[str, Any]] = []
    referrers_saved = 0
    drafts_created = 0

    for item in extracted:
        company = item["company"]
        title = item["title"]
        ref_email = item.get("referrer_email") or ""
        ref_li = item.get("referrer_linkedin") or ""
        ref_handle = item.get("referrer_handle") or ""
        ref_name = item.get("referrer_name") or (ref_email.split("@")[0].replace(".", " ").title() if ref_email else (ref_handle or "Channel Referrer"))

        apply_url = item.get("apply_url") or ""
        if not apply_url:
            if ref_email:
                apply_url = f"mailto:{ref_email}"
            elif ref_handle.startswith("@"):
                apply_url = f"https://t.me/{ref_handle.lstrip('@')}"
            elif ref_li:
                apply_url = ref_li
            else:
                continue

        ats = _ats_for_url(apply_url) if apply_url.startswith("https://") else "external"
        group_hash = hashlib.sha256(f"{' '.join(company.casefold().split())}\0{' '.join(title.casefold().split())}".encode()).hexdigest()
        desc = f"[Referral Channel: {source_channel}]\n{item['description']}"

        job_row = db.execute(
            """INSERT INTO jobs (apply_url, company, title, company_title_hash, locations, workplace, description, ats_type)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (apply_url) DO UPDATE SET last_seen_at = now(),
                   workplace = COALESCE(excluded.workplace, jobs.workplace),
                   description = CASE WHEN length(excluded.description) > length(jobs.description) THEN excluded.description ELSE jobs.description END
               RETURNING id, company, title, locations, workplace, apply_url""",
            (apply_url[:1000], company, title, group_hash, item["locations"], item.get("workplace"), desc[:15000], ats),
        ).fetchone()
        ext_id = hashlib.sha256(f"{source_channel}:{apply_url}:{company}:{title}".encode()).hexdigest()[:32]
        db.execute(
            """INSERT INTO job_observations (source, board, external_id, job_id, listing_url, source_timestamp, source_timestamp_kind)
               VALUES (%s, 'referrals', %s, %s, %s, now(), 'first_published')
               ON CONFLICT (source, board, external_id) DO UPDATE SET last_seen_at = now(), expired_at = NULL""",
            (source_channel[:40], ext_id, job_row["id"], apply_url[:1000]),
        )

        # Save referrer contact + route evidence if email or LinkedIn profile was parsed.
        if ref_email or ref_li or ref_handle:
            existing_c = db.execute(
                "SELECT id FROM candidate_contacts WHERE owner_id = %s AND lower(company) = lower(%s) AND lower(full_name) = lower(%s)",
                (owner_id, company, ref_name[:160]),
            ).fetchone()
            if not existing_c:
                db.execute(
                    """INSERT INTO candidate_contacts (owner_id, full_name, company, title, email, linkedin_url, relationship, source, notes)
                       VALUES (%s, %s, %s, 'Channel Referrer', %s, %s, 'referrer', 'manual', %s)""",
                    (owner_id, ref_name[:160] or "Channel Referrer", company[:160], ref_email[:200], ref_li[:300], f"Extracted via {source_channel} ({ref_handle})".strip()),
                )
                referrers_saved += 1
            if ref_email or ref_li:
                ev_channel = "email" if ref_email else "linkedin"
                db.execute(
                    """INSERT INTO job_route_evidence (owner_id, job_id, kind, channel, destination, contact_label, verified_at, revoked_at)
                       VALUES (%s, %s, 'referrer', %s, NULL, %s, now(), NULL)
                       ON CONFLICT (owner_id, job_id, kind, channel)
                       DO UPDATE SET contact_label = excluded.contact_label, revoked_at = NULL, verified_at = now()""",
                    (owner_id, job_row["id"], ev_channel, f"{ref_name[:80]} ({ref_email or ref_handle or source_channel})"[:160]),
                )

        # Auto-draft warm referral outreach message if none exists for this job.
        existing_draft = db.execute(
            "SELECT id FROM outreach_drafts WHERE owner_id = %s AND job_id = %s",
            (owner_id, job_row["id"]),
        ).fetchone()
        if not existing_draft:
            target_ch = "email" if ref_email else ("linkedin" if ref_li else "other")
            body = (
                f"Hi {ref_name.split()[0] if ref_name else 'there'},\n\n"
                f"I saw your {source_channel.replace('_', ' ')} post for the {title} role at {company} ({', '.join(item['locations'])}). "
                f"I bring hands-on AWS, Kubernetes, Terraform, and CI/CD production experience and would love to be referred.\n\n"
                f"Happy to share my tailored résumé right away — thank you!\n\nBest regards,\n{sender_name}"
            )
            db.execute(
                """INSERT INTO outreach_drafts
                       (owner_id, job_id, company, role_title, recipient_name, recipient_channel, tone, subject, body, status)
                   VALUES (%s, %s, %s, %s, %s, %s, 'warm', %s, %s, 'ready')""",
                (
                    owner_id,
                    job_row["id"],
                    company[:220],
                    title[:220],
                    (ref_email or ref_handle or ref_name)[:160],
                    target_ch,
                    f"Referral request: {title[:120]} at {company[:60]}",
                    body[:3900],
                ),
            )
            drafts_created += 1

        ingested_items.append(
            {
                "job_id": job_row["id"],
                "company": job_row["company"],
                "title": job_row["title"],
                "locations": job_row["locations"],
                "workplace": job_row["workplace"],
                "apply_url": job_row["apply_url"],
                "referrer": ref_email or ref_handle or ref_li or ref_name,
            }
        )

    if inputs is not None and ingested_items:
        rebuild_unscored(db, owner_id, inputs, limit=250)

    return {
        "ingested": len(ingested_items),
        "referrers_saved": referrers_saved,
        "drafts_created": drafts_created,
        "model": model_used,
        "items": ingested_items,
    }
