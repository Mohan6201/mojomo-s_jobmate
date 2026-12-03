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
    "work experience": "experience", "professional experience": "experience",
    "employment": "experience", "employment history": "experience",
    "experience": "experience", "education": "education", "qualifications": "education",
    "summary": None, "professional summary": None, "certifications": None,
    "projects": None, "interests": None, "achievements": None,
    "personal details": None, "contact": None, "links": None,
}
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
URL = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)
PHONE = re.compile(r"(?<![\w./])\+?[0-9][0-9 ()-]{7,20}[0-9](?![\w./])")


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


def read_pdf(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ResumeError("Encrypted PDFs are unsupported")
        if len(reader.pages) > 20:
            raise ResumeError("Résumé PDFs must have at most 20 pages")
        return "\n".join(page.extract_text() or "" for page in reader.pages)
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


def extract_candidates(text: str) -> list[dict]:
    result = []
    seen = set()
    section = None

    def add(kind: str, value: str, line: int, evidence: str):
        value = value.strip()
        key = (kind, value.casefold())
        if len(result) < 300 and 0 < len(value) <= 1200 and key not in seen:
            seen.add(key)
            result.append({"id": len(result) + 1, "kind": kind, "value": value,
                           "line": line, "evidence": evidence[:1600]})

    for line_number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        header, colon, remainder = line.partition(":")
        normalized = header.casefold().strip()
        if normalized in HEADINGS:
            section = HEADINGS[normalized]
            if not colon or not remainder.strip():
                continue
            line = remainder.strip()
        elif line.isupper() and len(line) <= 50 and len(line.split()) > 1:
            # Unknown headings must not extend an earlier skills block.
            section = None

        if line_number <= 10 or section is None:
            for match in EMAIL.finditer(line):
                add("email", match[0], line_number, raw.strip())
            for match in URL.finditer(line):
                add("link", match[0].rstrip(".,);]"), line_number, raw.strip())
        if line_number <= 6 and section is None and not URL.search(line):
            for match in PHONE.finditer(line):
                digits = sum(char.isdigit() for char in match[0])
                if 10 <= digits <= 15:
                    add("phone", match[0], line_number, raw.strip())
        if section == "skill":
            for skill in re.split(r"[,;|•]+", line):
                add("skill", skill.strip(" -–*\t"), line_number, raw.strip())
        elif section in {"education", "experience"}:
            add(section, line.strip("• \t"), line_number, raw.strip())
    return result
