from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
from html import unescape
from html.parser import HTMLParser
import http.cookiejar
import json
import re
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request, build_opener
import xml.etree.ElementTree as ET

MAX_RESPONSE = 24 * 1024 * 1024
ROBOTS_CACHE = {}
FEEDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{board}/postings?limit=100",
    "recruitee": "https://{board}.recruitee.com/api/offers/",
    "remotive": "https://remotive.com/api/remote-jobs?category={board}",
    "workday": "https://{host}/wday/cxs/{tenant}/{site}/jobs",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{board}?details=true",
    "pinpoint": "https://{board}.pinpointhq.com/postings.json",
    "rippling": "https://api.rippling.com/platform/api/ats/v1/board/{board}/jobs",
    "himalayas": "https://himalayas.app/jobs/api?limit=50",
    "jobicy": "https://jobicy.com/api/v2/remote-jobs?count=50&tag={board}",
    "weworkremotely": "https://weworkremotely.com/categories/{board}.rss",
}
APPLY_HOSTS = {
    "greenhouse": {"boards.greenhouse.io", "job-boards.greenhouse.io"},
    "lever": {"jobs.lever.co"},
    "ashby": {"jobs.ashbyhq.com"},
    "smartrecruiters": {"jobs.smartrecruiters.com", "careers.smartrecruiters.com"},
    "remotive": {"remotive.com"},
    "workable": {"apply.workable.com"},
    "rippling": {"ats.rippling.com"},
    "jobicy": {"jobicy.com"},
    "weworkremotely": {"weworkremotely.com"},
}


@dataclass(frozen=True)
class Board:
    source: str
    board: str
    company: str
    poll_interval_seconds: int = 900

    def __post_init__(self):
        pattern = r"[a-zA-Z0-9_.:|/-]{1,200}" if self.source == "workday" else r"[a-zA-Z0-9_-]{1,100}"
        if self.source not in FEEDS or not re.fullmatch(pattern, self.board):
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
    company: str | None = None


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
    parser.feed(unescape(value or ""))
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())[:30_000]


def canonical_url(source: str, board: str, value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.netloc != parsed.hostname:
        raise InvalidFeed("Unexpected job URL")
    if source in APPLY_HOSTS:
        if parsed.hostname not in APPLY_HOSTS[source]:
            # Greenhouse embedded company career portals carry ?gh_jid=<id> on their own HTTPS domain;
            # resolve directly to the canonical hosted Greenhouse URL so DIRECT_ATS & form inspection work.
            if source == "greenhouse" and "gh_jid=" in parsed.query:
                gh_params = dict(parse_qsl(parsed.query))
                gh_jid = (gh_params.get("gh_jid") or "").strip()
                if gh_jid.isdigit() and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", board):
                    return f"https://job-boards.greenhouse.io/{board}/jobs/{gh_jid}"
                return urlunsplit(("https", parsed.hostname, parsed.path.rstrip("/"), parsed.query, ""))
            raise InvalidFeed("Unexpected job URL")
        if source in {"greenhouse", "lever", "ashby", "rippling"} and not parsed.path.casefold().startswith(f"/{board.casefold()}/"):
            raise InvalidFeed("Unexpected job URL")
    elif source == "recruitee":
        if parsed.hostname != f"{board}.recruitee.com":
            raise InvalidFeed("Unexpected Recruitee job URL")
    elif source == "pinpoint":
        if parsed.hostname != f"{board.casefold()}.pinpointhq.com":
            raise InvalidFeed("Unexpected Pinpoint job URL")
    elif source == "workday":
        host = board.split("|", 1)[0]
        if parsed.hostname != host or not host.endswith(".myworkdayjobs.com"):
            raise InvalidFeed("Unexpected Workday job URL")
    elif source == "himalayas":
        # Himalayas links either to himalayas.app or directly to the employer's HTTPS apply URL.
        pass

    query = [(key, val) for key, val in parse_qsl(parsed.query)
             if not key.lower().startswith("utm_") and key.lower() not in {"source", "gh_src", "lever-source"}]
    host = "job-boards.greenhouse.io" if source == "greenhouse" else parsed.hostname
    return urlunsplit(("https", host, parsed.path.rstrip("/"), urlencode(sorted(query)), ""))


def timestamp(value, milliseconds: bool = False, seconds: bool = False, rfc2822: bool = False):
    if isinstance(value, bool):
        return None
    try:
        if milliseconds and isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        if seconds and isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=timezone.utc)
        if isinstance(value, str) and not milliseconds:
            if rfc2822:
                result = parsedate_to_datetime(value)
                return result.astimezone(timezone.utc) if result.tzinfo else result.replace(tzinfo=timezone.utc)
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
                return datetime.fromisoformat(value.strip()).replace(tzinfo=timezone.utc)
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


def _normalize_workplace(raw_value) -> str | None:
    if not isinstance(raw_value, str):
        return None
    val = raw_value.casefold().replace("-", "").replace(" ", "")
    if val in {"remote", "hybrid", "onsite"}:
        return val
    return None


def normalize(board: Board, payload) -> list[Posting]:
    if board.source in {"lever", "rippling"}:
        records = payload
    elif board.source == "smartrecruiters":
        records = payload.get("content") if isinstance(payload, dict) else None
    elif board.source == "recruitee":
        records = payload.get("offers") if isinstance(payload, dict) else None
    elif board.source == "pinpoint":
        records = payload.get("data") if isinstance(payload, dict) else None
    elif board.source == "workday":
        records = payload.get("jobPostings") if isinstance(payload, dict) else None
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
            posting_company: str | None = None
            if board.source == "ashby" and row.get("isListed") is not True:
                continue
            if board.source == "greenhouse":
                apply = listing = row["absolute_url"]
                title, raw_desc = row["title"], row.get("content") or ""
                locations = split_locations(row["location"]["name"])
                workplace, date = None, timestamp(row.get("first_published"))
                date_kind = "first_published"
                external_id = row["id"]
            elif board.source == "lever":
                apply, listing = row["applyUrl"], row["hostedUrl"]
                title, raw_desc = row["text"], row.get("descriptionPlain") or row.get("description") or ""
                categories = row.get("categories", {})
                locations = split_locations(categories.get("location"), *categories.get("allLocations", []))
                workplace, date = _normalize_workplace(row.get("workplaceType")), timestamp(row.get("createdAt"), milliseconds=True)
                date_kind = "provider_created"
                external_id = row["id"]
            elif board.source == "ashby":
                apply, listing = row["applyUrl"], row["jobUrl"]
                title, raw_desc = row["title"], row.get("descriptionPlain") or row.get("descriptionHtml") or ""
                locations = split_locations(row.get("location"), *(loc.get("location")
                    for loc in row.get("secondaryLocations", [])))
                workplace, date = _normalize_workplace(row.get("workplaceType")), timestamp(row.get("publishedAt"))
                date_kind = "last_published"
                external_id = row["id"]
            elif board.source == "smartrecruiters":
                ext = str(row["id"])
                detail = row.get("_detail") or {}
                listing = detail.get("postingUrl") or f"https://jobs.smartrecruiters.com/{board.board}/{ext}"
                apply = detail.get("applyUrl") or listing
                title = detail.get("name") or row["name"]
                loc = detail.get("location") or row.get("location") or {}
                city_str = ", ".join(p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p)
                locations = split_locations(loc.get("fullLocation"), city_str)
                workplace = "remote" if loc.get("remote") else ("hybrid" if loc.get("hybrid") else None)
                sections = ((detail.get("jobAd") or row.get("jobAd")) or {}).get("sections") or {}
                raw_desc = "\n".join(
                    str((sections.get(k) or {}).get("text") or "")
                    for k in ("jobDescription", "qualifications", "additionalInformation")
                    if isinstance(sections.get(k), dict) and (sections.get(k) or {}).get("text")
                ) or title
                date = timestamp(detail.get("releasedDate") or row.get("releasedDate"))
                date_kind = "first_published"
                external_id = ext
            elif board.source == "recruitee":
                slug = str(row["slug"])
                listing = row.get("careers_url") or f"https://{board.board}.recruitee.com/o/{slug}"
                apply = row.get("careers_apply_url") or f"https://{board.board}.recruitee.com/o/{slug}/c/new"
                title = row["title"]
                raw_desc = row.get("description") or row.get("requirements") or ""
                locations = split_locations(row.get("location"))
                workplace = "remote" if row.get("remote") else ("hybrid" if row.get("hybrid") else None)
                date = timestamp(row.get("published_at") or row.get("created_at"))
                date_kind = "first_published"
                external_id = row["id"]
            elif board.source == "remotive":
                listing = apply = row["url"]
                comp = str(row.get("company_name") or "").strip()
                title = f"{row['title']} — {comp}".strip(" —")
                posting_company = comp or None
                raw_desc = row.get("description") or ""
                locations = split_locations(row.get("candidate_required_location") or "Remote")
                workplace = "remote"
                date = timestamp(row.get("publication_date"))
                date_kind = "first_published"
                external_id = row["id"]
            elif board.source == "workable":
                code = str(row["shortcode"])
                listing = row.get("url") or f"https://apply.workable.com/j/{code}"
                apply = row.get("application_url") or listing
                title = row["title"]
                loc_parts: list[str] = []
                for loc_obj in row.get("locations") or []:
                    if isinstance(loc_obj, dict) and not loc_obj.get("hidden"):
                        s = ", ".join(p for p in (loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")) if p)
                        if s:
                            loc_parts.append(s)
                primary = ", ".join(p for p in (row.get("city"), row.get("state"), row.get("country")) if p)
                locations = split_locations(primary, *loc_parts)
                workplace = "remote" if row.get("telecommuting") else None
                raw_desc = row.get("description") or title
                date = timestamp(row.get("published_on") or row.get("created_at"))
                date_kind = "first_published"
                external_id = code
            elif board.source == "pinpoint":
                listing = row["url"]
                apply = listing
                title = row["title"]
                loc_obj = row.get("location") or {}
                locations = split_locations(loc_obj.get("name"), loc_obj.get("city"))
                workplace = _normalize_workplace(row.get("workplace_type") or row.get("workplace_type_text") or "")
                raw_desc = "\n".join(
                    str(row.get(k) or "")
                    for k in ("description", "key_responsibilities", "skills_knowledge_expertise")
                    if row.get(k)
                ) or title
                date = timestamp(row.get("published_at"))
                date_kind = "first_published"
                external_id = row["id"]
            elif board.source == "rippling":
                detail = row.get("_detail") or {}
                ext = str(row["uuid"])
                listing = apply = detail.get("url") or row["url"]
                title = detail.get("name") or row["name"]
                posting_company = str(detail.get("companyName") or "").strip() or None
                wl = detail.get("workLocations") or ([row["workLocation"]] if isinstance(row.get("workLocation"), dict) else [])
                locations = split_locations(*(str(item.get("label") or "") for item in wl if isinstance(item, dict)))
                workplace = "remote" if any("remote" in loc.casefold() for loc in locations) else None
                raw_desc = detail.get("description") or title
                date = timestamp(detail.get("createdOn"))
                date_kind = "first_published"
                external_id = ext
            elif board.source == "himalayas":
                listing = row["guid"]
                apply = row.get("applicationLink") or listing
                title = row["title"]
                posting_company = str(row.get("companyName") or "").strip() or None
                locs = row.get("locationRestrictions") or []
                locations = tuple(str(x).strip()[:250] for x in locs if str(x).strip()) or ("Remote - Worldwide",)
                workplace = "remote"
                raw_desc = row.get("description") or row.get("excerpt") or title
                date = timestamp(row.get("pubDate"), seconds=True)
                date_kind = "first_published"
                external_id = row["guid"]
            elif board.source == "jobicy":
                listing = apply = row["url"]
                title = row["jobTitle"]
                posting_company = str(row.get("companyName") or "").strip() or None
                locations = split_locations(row.get("jobGeo") or "Remote")
                workplace = "remote"
                raw_desc = row.get("jobDescription") or row.get("jobExcerpt") or title
                date = timestamp(row.get("pubDate"))
                date_kind = "first_published"
                external_id = row["id"]
            elif board.source == "weworkremotely":
                listing = apply = row["url"]
                raw_title = str(row["title"] or "")
                if ": " in raw_title and not row.get("company"):
                    comp_part, role_part = raw_title.split(": ", 1)
                    posting_company = comp_part.strip()[:200] or None
                    title = role_part.strip()
                else:
                    posting_company = str(row.get("company") or "").strip() or None
                    title = raw_title
                locations = split_locations(row.get("region") or "Remote - Anywhere")
                workplace = "remote"
                raw_desc = row.get("description") or title
                date = timestamp(row.get("pubDate"), rfc2822=True)
                date_kind = "first_published"
                external_id = row["id"]
            else:
                parts = board.board.split("|")
                host, _, site = parts[:3]
                ext_path = row["externalPath"]
                detail = row.get("_detail") or {}
                listing = apply = f"https://{host}/en-US/{site}{ext_path}"
                title = detail.get("title") or row["title"]
                raw_desc = detail.get("jobDescription") or f"{title} at {board.company} ({row.get('locationsText', '')})"
                locations = split_locations(detail.get("location"), row.get("locationsText") or "")
                workplace = _normalize_workplace(detail.get("remoteType") or row.get("remoteType") or "")
                date = timestamp(detail.get("startDate") or row.get("postedOn"))
                date_kind = "first_published"
                external_id = ext_path

            if isinstance(external_id, bool) or not isinstance(external_id, (int, str)):
                raise ValueError("Invalid posting ID")
            external_id = str(external_id).strip()
            if not external_id or len(external_id) > 200 or not title.strip():
                raise ValueError("Invalid posting ID or title")
            posting = Posting(
                external_id,
                title.strip()[:500],
                canonical_url(board.source, board.board, apply),
                canonical_url(board.source, board.board, listing),
                locations,
                workplace,
                plain(raw_desc),
                date,
                date_kind if date else None,
                company=posting_company,
            )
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


def _read_json(opener, request, timeout: int = 20):
    with opener.open(request, timeout=timeout) as response:
        if response.headers.get("Link") and 'rel="next"' in response.headers["Link"]:
            raise InvalidFeed("Pagination is unsupported for this board")
        data = response.read(MAX_RESPONSE + 1)
    if len(data) > MAX_RESPONSE:
        raise InvalidFeed("Board response exceeds size limit")
    try:
        return json.loads(data)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise InvalidFeed("Board response is not JSON") from exc


def fetch(board: Board, contact: str, proxy: str | None = None):
    proxies = {"https": proxy} if proxy else {}
    opener = build_opener(ProxyHandler(proxies), NoRedirects())
    agent = "MOJOMO-Jobmate/2.0"
    if contact:
        agent += f" ({contact})"

    if board.source == "workday":
        parts = board.board.split("|")
        if len(parts) not in {3, 4}:
            raise InvalidFeed("Workday board token must follow 'host|tenant|site' or 'host|tenant|site|search'")
        host, tenant, site = parts[:3]
        search_text = parts[3].replace("+", " ") if len(parts) == 4 else ""
        if not host.endswith(".myworkdayjobs.com"):
            raise InvalidFeed("Workday host must end with .myworkdayjobs.com")
        url = FEEDS["workday"].format(host=host, tenant=quote(tenant, safe=""), site=quote(site, safe=""))
        honor_robots(opener, url, agent)
        wd_opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()), ProxyHandler(proxies), NoRedirects())
        wd_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        try:
            wd_opener.open(
                Request(f"https://{host}/en-US/{quote(site, safe='')}", headers={"User-Agent": wd_agent}),
                timeout=10,
            ).read(2048)
        except Exception:
            pass
        postings: list[dict] = []
        total = 0
        for offset in (0, 20):
            if offset > 0:
                sleep(0.9)
            body = json.dumps({"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": search_text}).encode("utf-8")
            req = Request(
                url,
                data=body,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "User-Agent": wd_agent,
                    "Origin": f"https://{host}",
                    "Referer": f"https://{host}/en-US/{quote(site, safe='')}",
                },
            )
            try:
                page = _read_json(wd_opener, req)
            except HTTPError as err:
                if err.code == 429 and postings:
                    break
                raise
            if not isinstance(page, dict) or not isinstance(page.get("jobPostings"), list):
                raise InvalidFeed("Unexpected feed shape")
            total = int(page.get("total") or 0)
            batch = page.get("jobPostings") or []
            postings.extend(batch)
            if not batch or len(postings) >= min(40, total or len(postings)):
                break
        # Enrich up to 4 relevant Workday postings gently (0.8s spacing) to stay safely under Workday limits.
        enriched_wd = 0
        for item in postings:
            if enriched_wd >= 4:
                break
            ext_path = item.get("externalPath")
            if not isinstance(ext_path, str) or not ext_path.startswith("/"):
                continue
            blob = f"{item.get('title', '')} {item.get('locationsText', '')}".casefold()
            if not any(kw in blob for kw in ("chennai", "india", "bengaluru", "bangalore", "remote", "devops", "sre", "cloud", "linux", "platform", "infrastructure", "software", "engineer")):
                continue
            try:
                sleep(0.8)
                det_url = f"https://{host}/wday/cxs/{quote(tenant, safe='')}/{quote(site, safe='')}{ext_path}"
                det_req = Request(
                    det_url,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": wd_agent,
                        "Origin": f"https://{host}",
                        "Referer": f"https://{host}/en-US/{quote(site, safe='')}",
                    },
                )
                det_json = _read_json(wd_opener, det_req, timeout=10)
                if isinstance(det_json, dict) and isinstance(det_json.get("jobPostingInfo"), dict):
                    item["_detail"] = det_json["jobPostingInfo"]
                    enriched_wd += 1
            except Exception:
                continue
        return normalize(board, {"jobPostings": postings})

    if board.source == "smartrecruiters":
        base_url = FEEDS["smartrecruiters"].format(board=quote(board.board, safe=""))
        honor_robots(opener, base_url, agent)
        all_rows: list[dict] = []
        for offset in (0, 100, 200):
            page_url = base_url if offset == 0 else f"{base_url}&offset={offset}"
            req = Request(page_url, headers={"Accept": "application/json", "User-Agent": agent})
            page = _read_json(opener, req)
            if not isinstance(page, dict) or not isinstance(page.get("content"), list):
                raise InvalidFeed("Unexpected feed shape")
            batch = page.get("content") or []
            all_rows.extend(batch)
            total_found = int(page.get("totalFound") or len(all_rows))
            if not batch or len(all_rows) >= min(300, total_found):
                break
        # Enrich India/Chennai/Hybrid/Remote postings (up to 40) with full JD + hybrid metadata.
        enriched = 0
        for row in all_rows:
            if enriched >= 40:
                break
            loc_str = json.dumps(row.get("location") or {}).casefold()
            if not any(tag in loc_str for tag in ("chennai", "bengaluru", "bangalore", "india", '"in"', '"remote": true')):
                continue
            pid = row.get("id")
            if not pid:
                continue
            try:
                det_url = f"https://api.smartrecruiters.com/v1/companies/{quote(board.board, safe='')}/postings/{quote(str(pid), safe='')}"
                det_req = Request(det_url, headers={"Accept": "application/json", "User-Agent": agent})
                det_json = _read_json(opener, det_req, timeout=10)
                if isinstance(det_json, dict):
                    row["_detail"] = det_json
                    enriched += 1
            except Exception:
                continue
        return normalize(board, {"content": all_rows})

    if board.source == "rippling":
        base_url = FEEDS["rippling"].format(board=quote(board.board, safe=""))
        honor_robots(opener, base_url, agent)
        rows = _read_json(opener, Request(base_url, headers={"Accept": "application/json", "User-Agent": agent}))
        if not isinstance(rows, list):
            raise InvalidFeed("Unexpected feed shape")
        enriched_rp = 0
        for row in rows:
            if enriched_rp >= 12:
                break
            blob = f"{row.get('name', '')} {(row.get('workLocation') or {}).get('label', '')}".casefold()
            if not any(kw in blob for kw in ("chennai", "india", "bengaluru", "bangalore", "remote", "devops", "sre", "cloud", "platform", "infrastructure")):
                continue
            uid = row.get("uuid")
            if not uid:
                continue
            try:
                sleep(0.2)
                det = _read_json(
                    opener,
                    Request(f"{base_url}/{quote(str(uid), safe='')}", headers={"Accept": "application/json", "User-Agent": agent}),
                    timeout=10,
                )
                if isinstance(det, dict):
                    row["_detail"] = det
                    enriched_rp += 1
            except Exception:
                continue
        return normalize(board, rows)

    if board.source == "himalayas":
        base_url = FEEDS["himalayas"]
        honor_robots(opener, base_url, agent)
        collected: list[dict] = []
        cursor = None
        for _ in range(3):
            page_url = base_url if not cursor else f"{base_url}&cursor={quote(str(cursor), safe='')}"
            page = _read_json(opener, Request(page_url, headers={"Accept": "application/json", "User-Agent": agent}))
            if not isinstance(page, dict) or not isinstance(page.get("jobs"), list):
                raise InvalidFeed("Unexpected feed shape")
            collected.extend(page["jobs"])
            cursor = page.get("nextCursor")
            if not cursor or not page["jobs"]:
                break
        if board.board.casefold() != "all":
            needle = board.board.casefold()
            terms = {"devops", "sre", "cloud", "infrastructure", "platform", "kubernetes"} if needle == "devops" else {needle}
            collected = [
                j for j in collected
                if any(t in f"{j.get('title', '')} {' '.join(j.get('categories') or [])}".casefold() for t in terms)
            ]
        return normalize(board, {"jobs": collected})

    if board.source == "jobicy":
        url = (
            "https://jobicy.com/api/v2/remote-jobs?count=50&geo=india"
            if board.board.casefold() == "india"
            else FEEDS["jobicy"].format(board=quote(board.board, safe=""))
        )
        honor_robots(opener, url, agent)
        data = _read_json(opener, Request(url, headers={"Accept": "application/json", "User-Agent": agent}))
        return normalize(board, data)

    if board.source == "weworkremotely":
        url = FEEDS["weworkremotely"].format(board=quote(board.board, safe=""))
        honor_robots(opener, url, agent)
        with opener.open(Request(url, headers={"Accept": "application/rss+xml, application/xml, text/xml", "User-Agent": agent}), timeout=20) as response:
            raw_xml = response.read(MAX_RESPONSE + 1)
        if len(raw_xml) > MAX_RESPONSE:
            raise InvalidFeed("Board response exceeds size limit")
        try:
            root = ET.fromstring(raw_xml.decode("utf-8", errors="replace"))
        except ET.ParseError as exc:
            raise InvalidFeed("Board response is not valid RSS XML") from exc
        items: list[dict] = []
        seen_guids: set[str] = set()
        for elem in root.findall("./channel/item"):
            link_text = (elem.findtext("link") or elem.findtext("guid") or "").strip()
            guid_text = (elem.findtext("guid") or link_text).strip()
            item_id = guid_text or link_text
            if not item_id or item_id in seen_guids:
                continue
            seen_guids.add(item_id)
            items.append(
                {
                    "id": item_id,
                    "url": link_text,
                    "title": (elem.findtext("title") or "").strip(),
                    "region": (elem.findtext("region") or "Remote - Anywhere").strip(),
                    "description": elem.findtext("description") or "",
                    "pubDate": (elem.findtext("pubDate") or "").strip(),
                }
            )
        return normalize(board, {"jobs": items})

    url = FEEDS[board.source].format(board=quote(board.board, safe=""))
    honor_robots(opener, url, agent)
    request = Request(url, headers={"Accept": "application/json", "User-Agent": agent})
    return normalize(board, _read_json(opener, request))


_TAXONOMY_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Cloud / DevOps / SRE", (
        "devops", "sre", "site reliability", "cloud", "platform engineer", "infrastructure",
        "kubernetes", "terraform", "aws", "azure", "gcp", "release engineer", "production engineer",
        "build engineer", "observability", "linux", "sysadmin", "systems engineer",
    )),
    ("Cybersecurity / AppSec", (
        "security", "appsec", "devsecops", "soc", "iam", "infosec", "zero trust",
        "penetration", "vulnerability", "cyber", "threat",
    )),
    ("Data / AI / ML", (
        "data engineer", "data scientist", "machine learning", "ml", "ai", "llm", "genai",
        "analytics", "mlops", "data analyst", "snowflake", "spark", "airflow", "dbt", "etl",
    )),
    ("Frontend / Design", (
        "frontend", "front-end", "front end", "react", "next.js", "ui engineer", "ux engineer",
        "design engineer", "angular", "vue", "typescript", "web designer", "product designer", "ux designer",
    )),
    ("Backend / Platform", (
        "backend", "back-end", "back end", "full stack", "fullstack", "software engineer",
        "software developer", "sde", "golang", "python engineer", "java developer", "distributed systems",
        "api engineer", "microservices", "database", "dba",
    )),
    ("Product / Leadership", (
        "product manager", "product owner", "program manager", "project manager",
        "engineering manager", "scrum master", "technical writer",
    )),
)


def classify_posting_taxonomy(title: str, description: str = "") -> dict[str, str]:
    t_low = f" {(title or '').casefold()} "
    d_low = f" {(description or '')[:2000].casefold()} "
    if re.search(r"\b(intern|internship|graduate|trainee|apprentice)\b", t_low):
        seniority = "entry"
    elif re.search(r"\b(vp|vice president|director|head of|engineering manager|em|manager)\b", t_low):
        seniority = "management"
    elif re.search(r"\b(staff|principal|distinguished|architect|fellow|sr\.?\s*staff)\b", t_low):
        seniority = "staff"
    elif re.search(r"\b(sr\.?|senior|lead|iii|sde\s*3|sde-3|l5)\b", t_low):
        seniority = "senior"
    elif re.search(r"\b(jr\.?|junior|associate|entry|sde\s*1|sde-1|i)\b", t_low):
        seniority = "entry"
    else:
        seniority = "mid"

    category = "Engineering / Other"
    best_hits = 0
    for cat_name, keywords in _TAXONOMY_CATEGORIES:
        t_hits = sum(3 for kw in keywords if f" {kw} " in t_low or (len(kw) >= 4 and kw in t_low))
        d_hits = sum(1 for kw in keywords if kw in d_low)
        total_hits = t_hits + min(3, d_hits)
        if total_hits > best_hits:
            best_hits = total_hits
            category = cat_name
    return {"category": category, "seniority": seniority}
