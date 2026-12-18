from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import email as email_stdlib
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
import hashlib
import imaplib
import re
import smtplib
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from psycopg.types.json import Jsonb
import requests

from ..llm import complete_text, resolve_llm_config
from ..vault import load_secret, mask_secret, save_secret

GMAIL_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_SCOPES = "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send"

TRUSTED_JOB_HOSTS = {
    "www.linkedin.com": "linkedin",
    "linkedin.com": "linkedin",
    "in.linkedin.com": "linkedin",
    "www.naukri.com": "naukri",
    "naukri.com": "naukri",
    "www.hirist.tech": "hirist",
    "www.instahyre.com": "instahyre",
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.eu.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
    "www.smartrecruiters.com": "smartrecruiters",
    "jobs.smartrecruiters.com": "smartrecruiters",
    "remotive.com": "remotive",
}

ALERT_SENDER_RE = re.compile(
    r"(linkedin|naukri|indeed|wellfound|angel\.co|glassdoor|instahyre|hirist|career opportunity|pro nvite)",
    re.IGNORECASE,
)


def _ats_for_url(url: str) -> str | None:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.hostname:
        return None
    host = parsed.hostname.lower()
    if host in TRUSTED_JOB_HOSTS:
        path = parsed.path.lower()
        query_low = parsed.query.lower()
        if "linkedin" in host and "/jobs/view" not in path and "/comm/jobs/view" not in path:
            return None
        if "naukri" in host:
            if any(p in path for p in ("job-listings", "/jobs", "/job-details", "/jd/", "/recruiter", "/mailer")):
                return TRUSTED_JOB_HOSTS[host]
            if ("job-apply-agent" in path or "jobid=" in query_low) and "jobid=" in query_low:
                return TRUSTED_JOB_HOSTS[host]
            return None
        return TRUSTED_JOB_HOSTS[host]
    if host.endswith(".myworkdayjobs.com") and "/job/" in parsed.path.lower():
        return "workday"
    if host.endswith(".recruitee.com") and "/o/" in parsed.path.lower():
        return "recruitee"
    return None


def _unwrap_tracking_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return url
    host = (parsed.hostname or "").lower()
    if host in {"tr.naukri.com", "trk.naukri.com"} or "naukri.com" in host or "linkedin.com" in host:
        for k, v in parse_qsl(parsed.query):
            if k.lower() in {"redirect", "redirecturl", "redirect_url", "url", "target", "dest", "r"} and v.startswith("https://"):
                return v
    return url


def _clean_job_url(url: str) -> str:
    parsed = urlsplit(url)
    path = parsed.path
    if "linkedin.com" in (parsed.hostname or "").lower() and "/comm/jobs/view/" in path:
        path = path.replace("/comm/jobs/view/", "/jobs/view/")
    keep_only_jobid = "naukri.com" in (parsed.hostname or "").lower() and "job-apply-agent" in path.lower()
    query = [
        (k, v)
        for k, v in parse_qsl(parsed.query)
        if (k == "jobId" if keep_only_jobid else (
            not k.lower().startswith("utm_")
            and k.lower() not in {"trk", "refid", "trackingid", "midtoken", "midsig", "otptoken", "src", "cta", "navbarvisibility", "notiftype"}
        ))
    ]
    return urlunsplit(("https", parsed.netloc, path.rstrip("/"), urlencode(query), ""))


_INDIA_ALERT_CITIES = (
    ("chennai", "Chennai, India"),
    ("bengaluru", "Bengaluru, India"),
    ("bangalore", "Bengaluru, India"),
    ("hyderabad", "Hyderabad, India"),
    ("pune", "Pune, India"),
    ("mumbai", "Mumbai, India"),
    ("gurugram", "Gurugram, India"),
    ("gurgaon", "Gurugram, India"),
    ("noida", "Noida, India"),
    ("delhi", "Delhi, India"),
    ("kolkata", "Kolkata, India"),
)


def _extract_alert_geo(text: str, url: str) -> tuple[list[str], str | None]:
    blob = f"{text} {url}".casefold()
    locs: list[str] = []
    for token, canonical in _INDIA_ALERT_CITIES:
        if re.search(rf"\b{re.escape(token)}\b", blob) and canonical not in locs:
            locs.append(canonical)
    workplace: str | None = None
    if re.search(r"\bremote\b", blob):
        workplace = "remote"
        if not locs:
            locs.append("Remote")
    elif re.search(r"\bhybrid\b", blob):
        workplace = "hybrid"
    elif re.search(r"\bon[- ]?site\b", blob):
        workplace = "onsite"
    return locs, workplace


def _decode_header_text(raw: str | None) -> str:
    if not raw:
        return ""
    try:
        decoded = str(make_header(decode_header(raw)))
    except Exception:
        decoded = str(raw)
    return " ".join(decoded.split())


def _clean_alert_company_title(label: str, subject: str, ats: str, sender: str = "") -> tuple[str, str]:
    default_co = "Naukri Alert" if ats == "naukri" else ("LinkedIn Alert" if ats == "linkedin" else "Job Alert")
    sender_name = re.sub(r"\s*<[^>]+>\s*$", "", sender or "").strip().strip('"')
    if sender_name and "@" not in sender_name and sender_name.lower() not in {"naukri", "linkedin", "indeed"}:
        default_co = sender_name[:120]
    subj_clean = re.sub(
        r"^(?:neo early alert|new job alerts?|jobs? matching|career opportunity\s*\||✉️\s*job\s*\|):?\s*",
        "",
        " ".join((subject or "").split()),
        flags=re.I,
    ).strip()
    if not label or label.lower() in {"apply", "apply now", "view job", "see job", "get app", "respond", "i am interested", "interested", "view & apply"}:
        m = re.match(r"^(.+?)\s+is\s+Hiring\s+for\s+(.+?)\.?$", subj_clean, re.I)
        if m:
            comp = m.group(1).strip()
            raw_title = re.sub(r"^hiring\s*\|\s*", "", m.group(2).strip(), flags=re.I)
            raw_title = raw_title.split("|")[0].strip()
            return (raw_title or subj_clean)[:240], comp[:180]
        # Handle "Senior Data Engineer - Remote in Bengaluru | Pro Nvite" or "Role | Chennai"
        clean_title = subj_clean.split("|")[0].strip()
        clean_title = re.sub(r"\s*-\s*(?:Remote|Hybrid|Onsite|based\s+in|in)\b.*$", "", clean_title, flags=re.I).strip()
        return (clean_title or subj_clean or "Job Alert Role")[:240], default_co

    if " at " in label:
        parts = label.rsplit(" at ", 1)
        if len(parts[1]) <= 80:
            return parts[0].strip()[:240], parts[1].strip()[:180]
    if " - " in label:
        parts = label.split(" - ", 1)
        if 2 <= len(parts[1]) <= 80:
            return parts[0].strip()[:240], parts[1].strip()[:180]
    # Naukri card snippet: "<Title> <Company> <Rating e.g. 3.8> <Cities...>"
    rated = re.match(r"^(.+?)\s+\d\.\d\s+(?:Chennai|Bengaluru|Bangalore|Hyderabad|Pune|Mumbai|Delhi|Gurugram|Noida|Remote|Hybrid).*$", label, re.I)
    if rated:
        return rated.group(1).strip()[:240], default_co
    return label[:240], default_co


def _extract_jobs_from_email(subject: str, sender: str, html_body: str, text_body: str) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    if html_body:
        soup = BeautifulSoup(html_body, "html.parser")
        for anchor in soup.find_all("a", href=True):
            raw_href = (anchor.get("href") or "").strip()
            href = _unwrap_tracking_url(raw_href)
            ats = _ats_for_url(href)
            if not ats:
                continue
            clean = _clean_job_url(href)
            if clean in seen:
                continue
            seen.add(clean)
            raw_label = " ".join(anchor.get_text(" ", strip=True).split())
            title, company = _clean_alert_company_title(raw_label, subject, ats, sender)
            locs, workplace = _extract_alert_geo(f"{raw_label} {subject}", clean)
            candidates.append(
                {
                    "apply_url": clean,
                    "title": title,
                    "company": company,
                    "locations": locs,
                    "workplace": workplace,
                    "ats_type": ats,
                    "description": f"Imported from email alert ({sender}): {subject}\n\n{text_body[:1200]}",
                }
            )
    if not candidates and text_body:
        for match in re.findall(r"https://[^\s<>)\"']+", text_body):
            href = _unwrap_tracking_url(match)
            ats = _ats_for_url(href)
            if not ats:
                continue
            clean = _clean_job_url(href)
            if clean in seen:
                continue
            seen.add(clean)
            title, company = _clean_alert_company_title("", subject, ats, sender)
            locs, workplace = _extract_alert_geo(subject, clean)
            candidates.append(
                {
                    "apply_url": clean,
                    "title": title,
                    "company": company,
                    "locations": locs,
                    "workplace": workplace,
                    "ats_type": ats,
                    "description": text_body[:2000],
                }
            )
    return candidates[:25]


def save_gmail_app_password(db, owner_id: int, email_addr: str, app_password: str, enabled: bool = True) -> dict[str, Any]:
    clean_email = email_addr.strip().lower()
    clean_pw = app_password.replace(" ", "").strip()
    if "@" not in clean_email or len(clean_pw) < 12:
        raise ValueError("Enter a valid Gmail address and 16-character Google App Password")
    # Quick live SMTP login check
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as smtp:
        smtp.login(clean_email, clean_pw)
    payload = {
        "mode": "app_password",
        "email": clean_email,
        "app_password": clean_pw,
        "enabled": enabled,
    }
    meta = {
        "mode": "app_password",
        "email": clean_email,
        "enabled": enabled,
    }
    save_secret(db, owner_id, "gmail", payload, masked_hint=f"{clean_email} (App Password)", metadata=meta)
    return meta


def save_gmail_oauth(
    db,
    owner_id: int,
    *,
    email_addr: str,
    refresh_token: str,
    client_id: str,
    client_secret: str,
    enabled: bool = True,
) -> dict[str, Any]:
    payload = {
        "mode": "oauth",
        "email": email_addr.strip().lower(),
        "refresh_token": refresh_token,
        "client_id": client_id,
        "client_secret": client_secret,
        "enabled": enabled,
    }
    meta = {
        "mode": "oauth",
        "email": payload["email"],
        "enabled": enabled,
    }
    save_secret(db, owner_id, "gmail", payload, masked_hint=f"{payload['email']} (OAuth)", metadata=meta)
    return meta


def _refresh_oauth_token(secret: dict[str, Any]) -> str:
    res = requests.post(
        GMAIL_TOKEN_URL,
        data={
            "client_id": secret["client_id"],
            "client_secret": secret["client_secret"],
            "refresh_token": secret["refresh_token"],
            "grant_type": "refresh_token",
        },
        timeout=10,
    )
    if res.status_code != 200 or not res.json().get("access_token"):
        raise ValueError("Gmail OAuth token refresh failed; reconnect Gmail in Integrations")
    return res.json()["access_token"]


def send_email_message(
    db,
    owner_id: int,
    *,
    to_email: str,
    subject: str,
    body: str,
    job_id: int | None = None,
) -> dict[str, Any]:
    secret, _ = load_secret(db, owner_id, "gmail")
    if not secret or not secret.get("enabled", True):
        raise ValueError("Gmail connector is not configured or is disabled")

    sender = secret["email"]
    msg = EmailMessage()
    msg["To"] = to_email.strip()
    msg["From"] = sender
    msg["Subject"] = subject.strip()[:220]
    msg.set_content(body)

    ext_id = ""
    try:
        if secret.get("mode") == "app_password":
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
                smtp.login(sender, secret["app_password"])
                smtp.send_message(msg)
            ext_id = "smtp:" + hashlib.sha256(f"{to_email}:{subject}:{datetime.now().isoformat()}".encode()).hexdigest()[:16]
        else:
            access_token = _refresh_oauth_token(secret)
            raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
            res = requests.post(
                f"{GMAIL_API_BASE}/messages/send",
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                json={"raw": raw_b64},
                timeout=12,
            )
            if res.status_code not in {200, 201}:
                raise ValueError(f"Gmail send failed ({res.status_code}): {res.text[:200]}")
            ext_id = str(res.json().get("id", ""))

        row = db.execute(
            """INSERT INTO notification_deliveries
                   (owner_id, channel, job_id, subject, payload, status, external_id)
               VALUES (%s, 'email', %s, %s, %s, 'sent', %s)
               RETURNING id, status, external_id, created_at""",
            (owner_id, job_id, subject[:200], Jsonb({"to": to_email}), ext_id),
        ).fetchone()
        return {"status": "sent", **row}
    except Exception as exc:
        db.execute(
            """INSERT INTO notification_deliveries
                   (owner_id, channel, job_id, subject, payload, status, error_message)
               VALUES (%s, 'email', %s, %s, %s, 'failed', %s)""",
            (owner_id, job_id, subject[:200], Jsonb({"to": to_email}), str(exc)[:300]),
        )
        raise ValueError(str(exc)) from exc


def _persist_alert_jobs(db, owner_id: int, jobs_list: list[dict[str, Any]], received_at: datetime | None) -> int:
    inserted = 0
    for item in jobs_list:
        title = item["title"]
        company = item["company"]
        comp_hash = hashlib.sha256(
            "\0".join([" ".join(company.casefold().split()), " ".join(title.casefold().split())]).encode()
        ).hexdigest()
        ext_id = hashlib.sha256(item["apply_url"].encode()).hexdigest()[:32]
        row = db.execute(
            """INSERT INTO jobs (apply_url, company, title, company_title_hash, locations, workplace, description, ats_type)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (apply_url) DO UPDATE
               SET last_seen_at = now(),
                   locations = CASE WHEN cardinality(jobs.locations) = 0 THEN excluded.locations ELSE jobs.locations END,
                   workplace = COALESCE(jobs.workplace, excluded.workplace)
               RETURNING id""",
            (
                item["apply_url"],
                company,
                title,
                comp_hash,
                item.get("locations") or [],
                item.get("workplace"),
                item["description"][:20000],
                item["ats_type"],
            ),
        ).fetchone()
        db.execute(
            """INSERT INTO job_observations
                   (source, board, external_id, job_id, listing_url, source_timestamp, source_timestamp_kind)
               VALUES ('gmail_alert', %s, %s, %s, %s, %s, 'alert_received')
               ON CONFLICT (source, board, external_id) DO UPDATE SET last_seen_at = now(), expired_at = NULL""",
            (item["ats_type"], ext_id, row["id"], item["apply_url"], received_at or datetime.now(timezone.utc)),
        )
        inserted += 1
    return inserted


def _decode_mime_parts(message_obj) -> tuple[str, str]:
    html_parts: list[str] = []
    text_parts: list[str] = []
    if message_obj.is_multipart():
        for part in message_obj.walk():
            ctype = (part.get_content_type() or "").lower()
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if ctype == "text/html":
                html_parts.append(decoded)
            elif ctype == "text/plain":
                text_parts.append(decoded)
    else:
        payload = message_obj.get_payload(decode=True)
        if payload:
            decoded = payload.decode(message_obj.get_content_charset() or "utf-8", errors="replace")
            if (message_obj.get_content_type() or "").lower() == "text/html":
                html_parts.append(decoded)
            else:
                text_parts.append(decoded)
    return "\n".join(html_parts), "\n".join(text_parts)


def sync_gmail_job_alerts(db, owner_id: int) -> dict[str, Any]:
    secret, _ = load_secret(db, owner_id, "gmail")
    if not secret:
        raise ValueError("Gmail is not connected yet")

    messages_processed = 0
    jobs_ingested = 0

    if secret.get("mode") == "app_password":
        with imaplib.IMAP4_SSL("imap.gmail.com", 993) as imap:
            imap.login(secret["email"], secret["app_password"])
            imap.select("INBOX", readonly=True)
            since_date = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%d-%b-%Y")
            _, data = imap.search(None, f'(SINCE "{since_date}" (OR FROM "linkedin.com" (OR FROM "naukri.com" (OR FROM "indeed.com" FROM "wellfound.com"))))')
            ids = (data[0] or b"").split()[-25:]
            for msg_num in reversed(ids):
                msg_key = msg_num.decode()
                _, fetched = imap.fetch(msg_num, "(RFC822)")
                raw_bytes = fetched[0][1] if fetched and isinstance(fetched[0], tuple) else b""
                if not raw_bytes:
                    continue
                parsed = email_stdlib.message_from_bytes(raw_bytes)
                ext_msg_id = (parsed.get("Message-ID") or f"imap:{msg_key}").strip()[:200]
                if db.execute(
                    "SELECT 1 FROM job_alerts_inbox WHERE owner_id = %s AND provider = 'gmail' AND external_message_id = %s",
                    (owner_id, ext_msg_id),
                ).fetchone():
                    continue
                sender = _decode_header_text(parsed.get("From"))
                subject = _decode_header_text(parsed.get("Subject"))
                if not ALERT_SENDER_RE.search(sender + " " + subject):
                    continue
                try:
                    received_at = parsedate_to_datetime(str(parsed.get("Date") or ""))
                except Exception:
                    received_at = datetime.now(timezone.utc)
                html_body, text_body = _decode_mime_parts(parsed)
                extracted = _extract_jobs_from_email(subject, sender, html_body, text_body)
                added = _persist_alert_jobs(db, owner_id, extracted, received_at)
                db.execute(
                    """INSERT INTO job_alerts_inbox (owner_id, provider, external_message_id, sender, subject, parsed_count, received_at)
                       VALUES (%s, 'gmail', %s, %s, %s, %s, %s)
                       ON CONFLICT DO NOTHING""",
                    (owner_id, ext_msg_id, sender[:200], subject[:240], added, received_at),
                )
                messages_processed += 1
                jobs_ingested += added
    else:
        token = _refresh_oauth_token(secret)
        headers = {"Authorization": f"Bearer {token}"}
        res = requests.get(
            f"{GMAIL_API_BASE}/messages",
            headers=headers,
            params={
                "q": "(from:linkedin.com OR from:naukri.com OR from:indeed.com OR from:wellfound.com) newer_than:3d",
                "maxResults": 20,
            },
            timeout=12,
        )
        if res.status_code != 200:
            raise ValueError(f"Gmail list error ({res.status_code})")
        msg_ids = [str(m.get("id") or "") for m in (res.json().get("messages") or []) if m.get("id")]
        existing = set()
        if msg_ids:
            existing = {
                r["external_message_id"]
                for r in db.execute(
                    "SELECT external_message_id FROM job_alerts_inbox WHERE owner_id = %s AND provider = 'gmail' AND external_message_id = ANY(%s)",
                    (owner_id, msg_ids),
                ).fetchall()
            }
        pending_ids = [mid for mid in msg_ids if mid not in existing]
        fetched_raws = []
        if pending_ids:
            with requests.Session() as sess:
                def _fetch_raw(mid: str):
                    return mid, sess.get(f"{GMAIL_API_BASE}/messages/{mid}", headers=headers, params={"format": "raw"}, timeout=8)
                with ThreadPoolExecutor(max_workers=5) as pool:
                    fetched_raws = list(pool.map(_fetch_raw, pending_ids))
        for msg_id, detail in fetched_raws:
            if detail.status_code != 200:
                continue
            raw_b64 = detail.json().get("raw", "")
            raw_bytes = base64.urlsafe_b64decode(raw_b64 + "=" * (-len(raw_b64) % 4))
            parsed = email_stdlib.message_from_bytes(raw_bytes)
            sender = _decode_header_text(parsed.get("From"))
            subject = _decode_header_text(parsed.get("Subject"))
            if not ALERT_SENDER_RE.search(sender + " " + subject):
                continue
            try:
                received_at = parsedate_to_datetime(str(parsed.get("Date") or ""))
            except Exception:
                received_at = datetime.now(timezone.utc)
            html_body, text_body = _decode_mime_parts(parsed)
            extracted = _extract_jobs_from_email(subject, sender, html_body, text_body)
            added = _persist_alert_jobs(db, owner_id, extracted, received_at)
            db.execute(
                """INSERT INTO job_alerts_inbox (owner_id, provider, external_message_id, sender, subject, parsed_count, received_at)
                   VALUES (%s, 'gmail', %s, %s, %s, %s, %s)
                   ON CONFLICT DO NOTHING""",
                (owner_id, msg_id, sender[:200], subject[:240], added, received_at),
            )
            messages_processed += 1
            jobs_ingested += added

    return {"messages_processed": messages_processed, "jobs_ingested": jobs_ingested}


OTP_CODE_RE = re.compile(r"\b(\d{6})\b")


def _classify_inbox_email(subject: str, sender: str, text_body: str) -> tuple[str, str]:
    blob = f"{subject}\n{text_body[:1500]}".lower()
    otp = ""
    if any(k in blob for k in ("verification code", "security code", "one-time", "otp", "confirm your email", "enter code")):
        match = OTP_CODE_RE.search(f"{subject} {text_body[:800]}")
        if match:
            otp = match.group(1)
            return "verification_otp", otp
    if any(k in blob for k in ("interview", "schedule a call", "calendly", "availability", "hiring manager")):
        return "interview_invite", ""
    if any(k in blob for k in ("unfortunately", "not move forward", "other candidates")):
        return "rejection", ""
    return "recruiter_reply", ""


def sync_recruiter_inbox(db, owner_id: int) -> dict[str, Any]:
    """Scan recent recruiter replies, interview invites, and ATS 6-digit verification OTP codes."""
    secret, _ = load_secret(db, owner_id, "gmail")
    if not secret:
        raise ValueError("Gmail is not connected yet")

    apps = db.execute(
        "SELECT id, company, title, state FROM tracked_applications WHERE owner_id = %s",
        (owner_id,),
    ).fetchall()
    llm_cfg = resolve_llm_config(db, owner_id)
    rev = db.execute(
        "SELECT facts FROM profile_revisions WHERE owner_id = %s ORDER BY id DESC LIMIT 1",
        (owner_id,),
    ).fetchone()
    facts = (rev or {}).get("facts") or []
    sender_name = next((f["value"] for f in facts if f.get("kind") == "name"), "Candidate")

    raw_messages: list[tuple[str, str, str, datetime, str, str]] = []
    if secret.get("mode") == "app_password":
        with imaplib.IMAP4_SSL("imap.gmail.com", 993) as imap:
            imap.login(secret["email"], secret["app_password"])
            imap.select("INBOX", readonly=True)
            since_date = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%d-%b-%Y")
            _, data = imap.search(None, f'(SINCE "{since_date}" (OR SUBJECT "interview" (OR SUBJECT "verification" (OR SUBJECT "code" SUBJECT "application"))))')
            ids = (data[0] or b"").split()[-15:]
            for msg_num in reversed(ids):
                _, fetched = imap.fetch(msg_num, "(RFC822)")
                raw_bytes = fetched[0][1] if fetched and isinstance(fetched[0], tuple) else b""
                if not raw_bytes:
                    continue
                parsed = email_stdlib.message_from_bytes(raw_bytes)
                ext_id = (parsed.get("Message-ID") or f"imap-inbox:{msg_num.decode()}").strip()[:200]
                sender = _decode_header_text(parsed.get("From"))
                subject = _decode_header_text(parsed.get("Subject"))
                try:
                    received_at = parsedate_to_datetime(str(parsed.get("Date") or ""))
                except Exception:
                    received_at = datetime.now(timezone.utc)
                _, text_body = _decode_mime_parts(parsed)
                raw_messages.append((ext_id, sender, subject, received_at, text_body, ""))
    else:
        token = _refresh_oauth_token(secret)
        headers = {"Authorization": f"Bearer {token}"}
        res = requests.get(
            f"{GMAIL_API_BASE}/messages",
            headers=headers,
            params={
                "q": "(interview OR \"verification code\" OR \"security code\" OR otp OR recruiter OR \"career opportunity\" OR \"pro nvite\" OR from:messages.naukri.com) newer_than:5d -from:jobalerts-noreply@linkedin.com -from:alert@naukri.com -from:donotreply@naukri.com",
                "maxResults": 15,
            },
            timeout=12,
        )
        if res.status_code != 200:
            raise ValueError(f"Gmail inbox query failed ({res.status_code})")
        msg_ids = [str(m.get("id") or "") for m in (res.json().get("messages") or []) if m.get("id")]
        fetched_inbox = []
        if msg_ids:
            with requests.Session() as sess:
                def _fetch_inbox(mid: str):
                    return mid, sess.get(f"{GMAIL_API_BASE}/messages/{mid}", headers=headers, params={"format": "raw"}, timeout=8)
                with ThreadPoolExecutor(max_workers=5) as pool:
                    fetched_inbox = list(pool.map(_fetch_inbox, msg_ids))
        for mid, detail in fetched_inbox:
            if detail.status_code != 200:
                continue
            raw_b64 = detail.json().get("raw", "")
            raw_bytes = base64.urlsafe_b64decode(raw_b64 + "=" * (-len(raw_b64) % 4))
            parsed = email_stdlib.message_from_bytes(raw_bytes)
            sender = _decode_header_text(parsed.get("From"))
            subject = _decode_header_text(parsed.get("Subject"))
            try:
                received_at = parsedate_to_datetime(str(parsed.get("Date") or ""))
            except Exception:
                received_at = datetime.now(timezone.utc)
            _, text_body = _decode_mime_parts(parsed)
            raw_messages.append((mid, sender, subject, received_at, text_body, ""))

    items = []
    llm_budget = 2
    for ext_id, sender, subject, received_at, text_body, _ in raw_messages:
        category, otp = _classify_inbox_email(subject, sender, text_body)
        matched_app = next(
            (a for a in apps if a["company"].lower() in (sender + " " + subject + " " + text_body[:400]).lower()),
            None,
        )
        is_automated = any(k in sender.lower() for k in ("noreply", "no-reply", "donotreply", "newsletter", "jobalert"))
        suggested_reply = ""
        if category in {"interview_invite", "recruiter_reply"} and not is_automated:
            if llm_cfg and llm_budget > 0:
                llm_budget -= 1
                try:
                    suggested_reply, _ = complete_text(
                        f"Recruiter email subject: {subject}\nExcerpt:\n{text_body[:1000]}\n"
                        f"Draft a concise polite reply from {sender_name}.",
                        system="Draft brief truthful recruiter email replies with zero fabricated facts.",
                        config=llm_cfg,
                        timeout=6,
                    )
                except Exception:
                    suggested_reply = ""
            if not suggested_reply:
                from ..user_intent import render_outreach_draft_content, build_career_brain
                brain = build_career_brain(db, owner_id)
                ident = brain["identity"]
                locs = ", ".join((brain["prefs"].get("locations") or [])[:3])
                links = [u for u in (ident.get("portfolio_url"), ident.get("github_url"), ident.get("linkedin_url")) if u]
                suggested_reply = render_outreach_draft_content(
                    "recruiter_reply_shortlist",
                    sender=ident.get("name") or sender_name,
                    headline=ident.get("headline") or "",
                    years=ident.get("experience_years"),
                    skills=ident.get("skills") or [],
                    notice_days=ident.get("notice_days"),
                    location_str=locs,
                    domain_label=ident.get("domain_label") or "Engineering",
                    achievement=(ident.get("top_achievements") or [""])[0],
                    links_line=" · ".join(links[:2]),
                    company=(matched_app["company"] if matched_app else re.sub(r"\s*<[^>]+>\s*$", "", sender).strip().strip('"')) or "your team",
                    role_title=(matched_app["title"] if matched_app else subject[:120]),
                )["body"]
        db.execute(
            """INSERT INTO job_alerts_inbox (owner_id, provider, external_message_id, sender, subject, parsed_count, received_at)
               VALUES (%s, 'gmail_inbox', %s, %s, %s, %s, %s)
               ON CONFLICT (owner_id, provider, external_message_id) DO NOTHING""",
            (owner_id, ext_id, sender[:200], f"[{category}{': ' + otp if otp else ''}] {subject}"[:240], 1 if otp else 0, received_at),
        )
        items.append({
            "message_id": ext_id,
            "sender": sender[:160],
            "subject": subject[:200],
            "category": category,
            "otp_code": otp,
            "matched_application": matched_app,
            "suggested_reply": suggested_reply,
            "received_at": received_at,
        })
    return {"count": len(items), "items": items}

