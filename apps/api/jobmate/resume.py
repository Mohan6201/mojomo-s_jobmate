from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

MAX_UPLOAD = 5 * 1024 * 1024
MAX_TEXT = 80_000
MAX_DOCUMENT_XML = 2 * 1024 * 1024
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

HEADINGS = {
    "skills": "skill", "technical skills": "skill", "core skills": "skill",
    "core technical skills": "skill", "technical competencies": "skill",
    "technical expertise": "skill", "key skills": "skill",
    "tech stack": "skill", "technical stack": "skill",
    "skills & tools": "skill", "skills and tools": "skill",
    "skills & competencies": "skill", "skills and competencies": "skill",
    "core competencies": "skill", "technical proficiencies": "skill",
    "tools & technologies": "skill", "tools and technologies": "skill",
    "technologies": "skill", "cloud & devops skills": "skill",
    "work experience": "experience", "professional experience": "experience",
    "employment": "experience", "employment history": "experience",
    "work history": "experience", "career history": "experience",
    "experience": "experience", "education": "education", "qualifications": "education",
    "academic background": "education",
    "summary": None, "professional summary": None, "certifications": None,
    "projects": None, "interests": None, "achievements": None,
    "key achievements": None, "key strengths": None,
    "personal details": None, "contact": None, "links": None,
}
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
URL = re.compile(
    r"(?:https?://[^\s<>|]+|(?:www\.)?(?:linkedin\.com|github\.com|gitlab\.com|bitbucket\.org)/[^\s<>|]+|[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:vercel\.app|netlify\.app|github\.io|pages\.dev|dev|me)(?:/[^\s<>|]*)?)",
    re.IGNORECASE,
)
PHONE = re.compile(r"(?<![\w./])\+?[0-9][0-9 ()-]{7,20}[0-9](?![\w./])")
YEARS_EXPERIENCE = re.compile(
    r"\b(\d{1,2}(?:\.\d{1,2})?)\+?\s+years?\s+(?:of\s+)?(?:[a-z]+\s+){0,3}experience\b",
    re.IGNORECASE,
)
BULLET_START = re.compile(r"^(?:[•●○■□▪▫‣⁃\-\*]|(?:\d{1,2}[.)]))\s+")
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
DATE_RANGE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(20\d{2}|19\d{2})\s*[-–—to]+\s*(present|current|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(20\d{2}|19\d{2}))\b",
    re.IGNORECASE,
)
NAME_IGNORE = {
    "resume", "résumé", "curriculum vitae", "cv", "profile", "summary",
    "contact", "personal details", "skills", "experience", "education",
}


class ResumeError(ValueError):
    pass


def read_docx(data: bytes) -> str:
    try:
        with ZipFile(BytesIO(data)) as archive:
            entry = archive.getinfo("word/document.xml")
            if entry.file_size > MAX_DOCUMENT_XML:
                raise ResumeError("DOCX document text is too large")
            xml = archive.read(entry)
        if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper() or b"\0" in xml:
            raise ResumeError("Unsupported Word XML")
        doc = ElementTree.fromstring(xml)
    except (KeyError, BadZipFile, ElementTree.ParseError, RuntimeError, NotImplementedError,
            ValueError, OSError) as exc:
        if isinstance(exc, ResumeError):
            raise
        raise ResumeError("Unable to read this DOCX") from exc

    paragraphs = []
    for paragraph in doc.iter(f"{WORD_NS}p"):
        segments = []
        for child in paragraph.iter():
            if child.tag == f"{WORD_NS}t":
                segments.append(child.text or "")
            elif child.tag == f"{WORD_NS}tab":
                segments.append("\t")
            elif child.tag == f"{WORD_NS}br":
                segments.append("\n")
        paragraphs.append("".join(segments))
    return "\n".join(paragraphs)


def extract_pdf_uri_links(data: bytes) -> list[str]:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError:
        return []

    uris: list[str] = []
    seen: set[str] = set()
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            return []
        for page in reader.pages[:20]:
            for annot in (page.get("/Annots") or []):
                try:
                    obj = annot.get_object()
                    action = obj.get("/A") or {}
                    uri = str(action.get("/URI") or "").strip()
                    if uri.lower().startswith(("http://", "https://")) and uri.casefold() not in seen:
                        seen.add(uri.casefold())
                        uris.append(uri)
                except Exception:
                    continue
    except (PyPdfError, ValueError, OSError, TypeError, RecursionError):
        return []
    return uris


def read_pdf(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ResumeError("Encrypted PDFs are unsupported")
        if len(reader.pages) > 20:
            raise ResumeError("Résumé PDFs must have at most 20 pages")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        low = text.casefold()
        extra_uris = [u for u in extract_pdf_uri_links(data) if u.casefold().rstrip("/") not in low]
        if extra_uris:
            text = f"Links: {' | '.join(extra_uris)}\n{text}"
        return text
    except (PyPdfError, ValueError, OSError, TypeError, RecursionError) as exc:
        if isinstance(exc, ResumeError):
            raise
        raise ResumeError("Unable to read this PDF") from exc


def extract_text(filename: str, data: bytes) -> str:
    if not 0 < len(data) <= MAX_UPLOAD:
        raise ResumeError("Choose a résumé file up to 5 MiB")
    suffix = Path(filename).suffix.casefold()
    try:
        if suffix == ".pdf" and data.startswith(b"%PDF-"):
            text = read_pdf(data)
        elif suffix == ".docx" and data.startswith(b"PK\x03\x04"):
            text = read_docx(data)
        elif suffix == ".txt":
            text = data.decode("utf-8-sig")
        else:
            raise ResumeError("Choose a valid PDF, DOCX, or UTF-8 TXT résumé")
    except UnicodeDecodeError as exc:
        raise ResumeError("Text files must use UTF-8") from exc
    if len(text) > MAX_TEXT or "\0" in text:
        raise ResumeError("Extracted résumé text is too large or malformed")
    if not text.strip():
        raise ResumeError("No selectable résumé text found. Use DOCX or a text-based PDF")
    return text


def is_likely_name(line: str) -> bool:
    cleaned = line.strip()
    if not cleaned or len(cleaned) > 60 or cleaned.casefold() in NAME_IGNORE:
        return False
    if "@" in cleaned or URL.search(cleaned) or any(char.isdigit() for char in cleaned):
        return False
    words = cleaned.split()
    if not 2 <= len(words) <= 4:
        return False
    return all(re.fullmatch(r"[A-Za-z][A-Za-z'.-]{0,24}", word) for word in words)


def _split_skill_line(line: str) -> list[str]:
    """Parse one line inside a Skills section, handling 'Category (Tag): a, b (c, d)' cleanly."""
    items: list[str] = []
    header, colon, remainder = line.partition(":")
    if colon and remainder.strip() and len(header.strip()) <= 45 and "http" not in header.casefold():
        for tag in re.findall(r"\(([^()]{2,24})\)", header):
            for part in re.split(r"[,;/]+", tag):
                clean_tag = part.strip(" -–*\t")
                if clean_tag:
                    items.append(clean_tag)
        line = remainder.strip()

    # Split on delimiters outside parentheses so 'CloudWatch (metrics, logs, alarms)' stays intact.
    chunks: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in line:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        if depth == 0 and ch in ",;|•●":
            chunks.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        chunks.append("".join(buf))

    for raw_item in chunks:
        clean = raw_item.strip(" -–*\t")
        if not clean:
            continue
        # Strip multi-word explanatory parenthetical notes like '(metrics, logs, alarms)' while keeping short acronyms like '(SSRS)'.
        clean = re.sub(r"\s*\([^()]*,[^()]*\)\s*$", "", clean).strip()
        if clean:
            items.append(clean)
    return items


def should_merge_continuation(previous: dict | None, kind: str, line: str) -> bool:
    if not previous or previous["kind"] != kind:
        return False
    if BULLET_START.match(line) or re.search(r"\b(?:19|20)\d{2}\b", line):
        return False
    prev_text = previous["value"].rstrip()
    if not prev_text or prev_text[-1] in ".!?":
        return False
    return line[0].islower() or prev_text[-1] in ",;:-" or len(prev_text) < 85


def extract_candidates(text: str) -> list[dict]:
    result = []
    seen = set()
    section = None
    last_block = None

    def add(kind: str, value: str, line: int, evidence: str):
        value = value.strip()
        key = (kind, value.casefold())
        if len(result) < 300 and 0 < len(value) <= 1200 and key not in seen:
            seen.add(key)
            item = {"id": len(result) + 1, "kind": kind, "value": value,
                    "line": line, "evidence": evidence[:1600]}
            result.append(item)
            return item
        return None

    for line_number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            last_block = None
            continue
        header, colon, remainder = line.partition(":")
        normalized = header.casefold().strip()
        if normalized in HEADINGS:
            section = HEADINGS[normalized]
            last_block = None
            if not colon or not remainder.strip():
                continue
            line = remainder.strip()
        elif line.isupper() and len(line) <= 50 and len(line.split()) > 1:
            # Unknown headings must not extend an earlier skills block.
            section = None
            last_block = None

        if line_number <= 3 and section is None and not any(c["kind"] == "name" for c in result):
            if is_likely_name(line):
                add("name", line, line_number, raw.strip())
        if line_number <= 10 or section is None:
            for match in EMAIL.finditer(line):
                add("email", match[0], line_number, raw.strip())
            for match in URL.finditer(line):
                start = match.start()
                if start > 0 and line[start - 1] == "@":
                    continue
                link_val = match[0].rstrip(".,);]")
                if not link_val.lower().startswith(("http://", "https://")):
                    link_val = "https://" + link_val
                add("link", link_val, line_number, raw.strip())
            if not any(c["kind"] == "experience_years" for c in result):
                if exp_match := YEARS_EXPERIENCE.search(line):
                    years = exp_match[1]
                    if 0 <= float(years) <= 75:
                        add("experience_years", years, line_number, raw.strip())
        if line_number <= 6 and section is None and not URL.search(line):
            for match in PHONE.finditer(line):
                digits = sum(char.isdigit() for char in match[0])
                if 10 <= digits <= 15:
                    add("phone", match[0], line_number, raw.strip())
        if section == "skill":
            last_block = None
            for skill in _split_skill_line(line):
                add("skill", skill, line_number, raw.strip())
        elif section in {"education", "experience"}:
            cleaned = BULLET_START.sub("", line).strip("•● \t")
            if cleaned and should_merge_continuation(last_block, section, line):
                merged = (last_block["value"] + " " + cleaned).strip()
                if len(merged) <= 1200:
                    seen.discard((section, last_block["value"].casefold()))
                    last_block["value"] = merged
                    last_block["evidence"] = (last_block["evidence"] + " " + raw.strip())[:1600]
                    seen.add((section, merged.casefold()))
                    continue
            last_block = add(section, cleaned, line_number, raw.strip())
    if not any(c["kind"] == "experience_years" for c in result):
        months = estimate_experience_months(result)
        if months > 0:
            years_str = f"{round(months / 12, 1):g}"
            add("experience_years", years_str, 1, "Calculated from résumé experience date ranges")
    return result


def estimate_experience_months(candidates: list[dict]) -> int:
    from datetime import date

    today = date.today()
    intervals = []
    for item in candidates:
        if item["kind"] != "experience":
            continue
        for m in DATE_RANGE.finditer(item["value"]):
            start_m = MONTHS[m[1].lower()]
            start_y = int(m[2])
            start_idx = start_y * 12 + (start_m - 1)
            end_raw = m[3].strip().lower()
            if end_raw in {"present", "current"}:
                end_idx = today.year * 12 + (today.month - 1)
            else:
                parts = end_raw.split()
                end_m = MONTHS[parts[0]]
                end_y = int(parts[1])
                end_idx = end_y * 12 + (end_m - 1)
            if end_idx >= start_idx:
                intervals.append((start_idx, end_idx + 1))
    if not intervals:
        return 0
    intervals.sort()
    merged = [intervals[0]]
    for start_idx, end_idx in intervals[1:]:
        if start_idx <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end_idx))
        else:
            merged.append((start_idx, end_idx))
    return sum(end - start for start, end in merged)
