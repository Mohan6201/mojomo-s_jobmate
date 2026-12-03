from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from html import unescape
from html.parser import HTMLParser
import json
import re
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_RESPONSE = 24 * 1024 * 1024
ROBOTS_CACHE = {}
FEEDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}",
}
APPLY_HOSTS = {
    "greenhouse": {"boards.greenhouse.io", "job-boards.greenhouse.io"},
    "lever": {"jobs.lever.co"},
    "ashby": {"jobs.ashbyhq.com"},
}


@dataclass(frozen=True)
class Board:
    source: str
    board: str
    company: str

    def __post_init__(self):
        if self.source not in FEEDS or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", self.board):
            raise ValueError("Unsupported source or board ID")
        if not self.company.strip() or len(self.company) > 200:
            raise ValueError("Invalid employer name")

    @property
    def key(self):
        return f"{self.source}:{self.board}"


@dataclass(frozen=True)
class Posting:
    external_id: str
    title: str
    apply_url: str
    listing_url: str
    locations: tuple[str, ...]
    workplace: str | None
    description: str
    timestamp: datetime | None
    timestamp_kind: str | None


class InvalidFeed(ValueError):
    pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def plain(value: str) -> str:
    parser = TextExtractor()
    parser.feed(unescape(value))
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())[:30_000]


def canonical_url(source: str, board: str, value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.hostname not in APPLY_HOSTS[source]
            or parsed.netloc != parsed.hostname or not parsed.path.startswith(f"/{board}/")):
        raise InvalidFeed("Unexpected job URL")
    query = [(key, value) for key, value in parse_qsl(parsed.query)
             if not key.lower().startswith("utm_") and key.lower() not in {"source", "gh_src", "lever-source"}]
    host = "job-boards.greenhouse.io" if source == "greenhouse" else parsed.hostname
    return urlunsplit(("https", host, parsed.path.rstrip("/"), urlencode(sorted(query)), ""))


def timestamp(value, milliseconds: bool = False):
    if isinstance(value, bool):
        return None
    try:
        if milliseconds and isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        if isinstance(value, str) and not milliseconds:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return result.astimezone(timezone.utc) if result.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None
    return None


def split_locations(*locations):
    result = []
    for value in locations:
        if not isinstance(value, str):
            continue
        for item in value.split(";"):
            item = item.strip()
            if item and item not in result:
                result.append(item[:250])
    return tuple(result)


def grouping_key(company: str, title: str) -> str:
    normalized = [" ".join(value.casefold().split()) for value in (company, title)]
    return hashlib.sha256("\0".join(normalized).encode()).hexdigest()


def normalize(board: Board, payload) -> list[Posting]:
    if board.source == "lever":
        records = payload
    elif isinstance(payload, dict):
        records = payload.get("jobs")
    else:
        records = None
    if not isinstance(records, list) or len(records) > 20_000:
        raise InvalidFeed("Unexpected feed shape")
    if board.source == "greenhouse" and payload.get("meta", {}).get("total") != len(records):
        raise InvalidFeed("Incomplete Greenhouse snapshot")

    postings = {}
    for row in records:
        try:
            if board.source == "ashby" and row.get("isListed") is not True:
                continue
            if board.source == "greenhouse":
                apply = listing = row["absolute_url"]
                title, raw_desc = row["title"], row.get("content") or ""
                locations = split_locations(row["location"]["name"])
                workplace, date = None, timestamp(row.get("first_published"))
                date_kind = "first_published"
            elif board.source == "lever":
                apply, listing = row["applyUrl"], row["hostedUrl"]
                title, raw_desc = row["text"], row.get("descriptionPlain") or row.get("description") or ""
                categories = row.get("categories", {})
                locations = split_locations(categories.get("location"), *categories.get("allLocations", []))
                workplace, date = row.get("workplaceType"), timestamp(row.get("createdAt"), milliseconds=True)
                date_kind = "provider_created"
            else:
                apply, listing = row["applyUrl"], row["jobUrl"]
                title, raw_desc = row["title"], row.get("descriptionPlain") or row.get("descriptionHtml") or ""
                locations = split_locations(row.get("location"), *(loc.get("location")
                    for loc in row.get("secondaryLocations", [])))
                workplace, date = row.get("workplaceType"), timestamp(row.get("publishedAt"))
                date_kind = "last_published"
            external_id = row["id"]
            if isinstance(external_id, bool) or not isinstance(external_id, (int, str)):
                raise ValueError("Invalid posting ID")
            external_id = str(external_id).strip()
            if not external_id or len(external_id) > 200 or not title.strip():
                raise ValueError("Invalid posting ID or title")
            if workplace not in {"remote", "hybrid", "on-site", "onsite", "Remote", "Hybrid", "OnSite"}:
                workplace = None
            else:
                workplace = workplace.casefold().replace("-", "")
            posting = Posting(external_id, title.strip()[:500],
                              canonical_url(board.source, board.board, apply),
                              canonical_url(board.source, board.board, listing),
                              locations, workplace, plain(raw_desc), date, date_kind if date else None)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise InvalidFeed("Malformed job in feed") from exc
        if external_id in postings and postings[external_id] != posting:
            raise InvalidFeed("Conflicting posting ID in feed")
        postings[external_id] = posting
    return list(postings.values())


def honor_robots(opener, url: str, agent: str):
    parsed = urlsplit(url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    cached_at, rules = ROBOTS_CACHE.get(root, (0, None))
    if rules is None or monotonic() - cached_at > 3600:
        request = Request(f"{root}/robots.txt", headers={"User-Agent": agent})
        rules = RobotFileParser()
        try:
            with opener.open(request, timeout=10) as response:
                content = response.read(512 * 1024 + 1)
                if len(content) > 512 * 1024:
                    raise InvalidFeed("Robots file exceeds size limit")
        except HTTPError as error:
            if (error.code == 401 and root == "https://api.ashbyhq.com"
                    and re.fullmatch(r"/posting-api/job-board/[a-zA-Z0-9_-]{1,100}", parsed.path)):
                # The robots file is unavailable. Ashby documents this GET as a public feed.
                return
            if error.code not in {404, 410}:
                raise
        else:
            rules.parse(content.decode("utf-8", errors="replace").splitlines())
        if not rules.mtime():
            rules.parse([])
        ROBOTS_CACHE[root] = (monotonic(), rules)
    if not rules.can_fetch("MOJOMO-Jobmate", url):
        raise InvalidFeed("Source robots rules disallow this endpoint")


def fetch(board: Board, contact: str, proxy: str | None = None):
    proxies = {"https": proxy} if proxy else {}
    opener = build_opener(ProxyHandler(proxies), NoRedirects())
    url = FEEDS[board.source].format(board=quote(board.board, safe=""))
    agent = "MOJOMO-Jobmate/0.1"
    if contact:
        agent += f" ({contact})"
    honor_robots(opener, url, agent)
    request = Request(url, headers={"Accept": "application/json", "User-Agent": agent})
    with opener.open(request, timeout=20) as response:
        if response.headers.get("Link") and 'rel="next"' in response.headers["Link"]:
            raise InvalidFeed("Pagination is unsupported for this board")
        data = response.read(MAX_RESPONSE + 1)
    if len(data) > MAX_RESPONSE:
        raise InvalidFeed("Board response exceeds size limit")
    try:
        return normalize(board, json.loads(data))
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise InvalidFeed("Board response is not JSON") from exc
