from datetime import date, datetime, timezone
import hashlib
import re
from urllib.parse import urlsplit, urlunsplit

TRANSITIONS = {
    "saved": {"queued", "referral_requested", "rejected", "failed"},
    "queued": {"needs_approval", "referral_requested", "rejected", "failed"},
    "needs_approval": {"rejected", "failed"},
    "referral_requested": {"replied", "interview", "rejected", "failed"},
    "applied": {"replied", "interview", "offer", "rejected"},
    "replied": {"interview", "offer", "rejected", "failed"},
    "interview": {"offer", "rejected", "failed"},
    "offer": {"rejected"},
    "rejected": set(),
    "failed": {"queued", "rejected"},
}
CONFIRMATION = re.compile(
    r"\b(?:application\s+(?:has been\s+|was\s+|is\s+)?(?:received|submitted)"
    r"|(?:we (?:have )?)?received your application|thank(?:s| you) for applying)\b", re.I
)


def application_key(company, title):
    values = [" ".join(item.casefold().split()) for item in (company, title)]
    return hashlib.sha256("\0".join(values).encode()).hexdigest()


def public_posting_url(url):
    if any(char.isspace() or ord(char) < 32 for char in url):
        raise ValueError("Use the employer's public HTTPS job URL")
    try:
        parsed = urlsplit(url)
        valid = (
            parsed.scheme == "https" and parsed.hostname is not None
            and parsed.netloc.casefold() == parsed.hostname.casefold()
            and "." in parsed.hostname and not parsed.hostname.endswith((".local", ".localhost"))
            and re.fullmatch(r"[a-z0-9.-]+", parsed.hostname, re.I)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Use the employer's public HTTPS job URL")
    # Preserve job-identifying query params, but never fragments or authentication URLs.
    if re.search(r"(?:^|&)(?:token|auth|code|signature|key|password|receipt|email)=", parsed.query, re.I):
        raise ValueError("Use a public posting URL without access tokens or personal information")
    return urlunsplit((parsed.scheme, parsed.hostname, parsed.path or "/", parsed.query, ""))


def validate_receipt(reference, excerpt, submitted_at=None, submitted_on=None, now=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{2,119}", reference):
        raise ValueError("Enter the confirmation or tracking number shown by the employer")
    if not CONFIRMATION.search(" ".join(excerpt.split())):
        raise ValueError("Quote the employer's acknowledgment of receipt or successful submission")
    clock = now or datetime.now(timezone.utc)
    if (submitted_at is None) == (submitted_on is None):
        raise ValueError("Enter the date shown on the receipt or the exact time with its time zone")
    if submitted_at is not None:
        if submitted_at.tzinfo is None or submitted_at.utcoffset() is None:
            raise ValueError("Include a time zone in the submission date and time")
        if submitted_at > clock:
            raise ValueError("Submission date cannot be in the future")
        return submitted_at.date()
    if not isinstance(submitted_on, date) or submitted_on > clock.date():
        raise ValueError("Submission date cannot be in the future")
    return submitted_on


def validate_transition(state, target):
    if target not in TRANSITIONS[state]:
        raise ValueError("This status change is not allowed")
