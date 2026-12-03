from html import escape
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from bs4 import BeautifulSoup

from jobmate.dry_run_plan import MAX_FIELDS, inspection_target
from .sources import NoRedirects, honor_robots

MAX_PAGE_BYTES = 2 * 1024 * 1024
AGENT = "MOJOMO-Jobmate/0.1"


def extract_fields(html):
    page = BeautifulSoup(html, "html.parser")
    candidates = []
    for form in page.find_all("form", limit=30):
        if form.select_one('input[type="password"]'):
            continue
        fields = []
        has_contact_or_resume = False
        has_application_identity = False
        for control in form.select("input, select, textarea", limit=MAX_FIELDS + 1):
            kind = (control.get("type", "text") if control.name == "input" else control.name).lower()
            if kind in {"hidden", "password", "submit", "reset", "button", "image"} or control.has_attr("disabled"):
                continue
            label = form.find("label", attrs={"for": control["id"]}) if control.get("id") else None
            label = label or control.find_parent("label")
            aria = control.get("aria-label")
            label_text = aria if aria else label.get_text(" ", strip=True) if label else ""
            label_text = " ".join(label_text.split())[:220]
            if kind in {"email", "file"} or label_text.lower().rstrip(" *:") in {
                "email", "email address", "e-mail", "resume", "résumé", "cv"
            }:
                has_contact_or_resume = True
            if kind == "file" or label_text.lower().rstrip(" *:") in {"name", "full name", "first name", "last name"}:
                has_application_identity = True
            required = control.has_attr("required") or control.get("aria-required") == "true"
            field = {"label": label_text, "type": kind[:30], "required": required}
            if kind == "number":
                field["numeric_limits"] = {
                    key: str(control[key])[:60] for key in ("min", "max", "step", "value")
                    if control.has_attr(key)
                }
            fields.append(field)
        if has_contact_or_resume and has_application_identity and len(fields) >= 2:
            candidates.append(fields)
    if len(candidates) != 1:
        raise ValueError("The employer form needs manual review. No unique static application form was found.")
    if len(candidates[0]) > MAX_FIELDS:
        raise ValueError("The employer form is too large for dry-run review.")
    return candidates[0]


def fetch_fields(ats, destination):
    target = inspection_target(ats, destination)
    opener = build_opener(ProxyHandler({}), NoRedirects())
    honor_robots(opener, target, AGENT)
    try:
        with opener.open(Request(target, headers={"User-Agent": AGENT, "Accept": "text/html"}),
                         timeout=15) as response:
            if response.headers.get_content_type() != "text/html":
                raise ValueError("Employer returned a page this dry run cannot review.")
            html = response.read(MAX_PAGE_BYTES + 1)
    except HTTPError as exc:
        raise ValueError(f"Employer form lookup returned HTTP {exc.code}. Use the employer site.") from None
    if len(html) > MAX_PAGE_BYTES:
        raise ValueError("Employer form HTML exceeds the dry-run limit.")
    return extract_fields(html)


def render_review(fields):
    from playwright.sync_api import sync_playwright

    images = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(offline=True, java_script_enabled=False, accept_downloads=False,
                                      service_workers="block", viewport={"width": 900, "height": 720})
        context.route("**/*", lambda route: route.abort())
        page = context.new_page()
        for stage in ("fields", "preview"):
            rows = []
            for field in fields:
                label = escape(field["label"])
                detail = "Required" if field["required"] else "Optional"
                if stage == "preview":
                    detail = "Approved profile value (redacted)" if field["proposal"] else "Manual review"
                    if field.get("adjustment"):
                        detail = "Adjusted to the form's increment (redacted)"
                rows.append(f"<tr><td>{label}</td><td>{escape(field['type'])}</td><td>{detail}</td></tr>")
            body = "".join(rows)
            title = "Employer form inventory" if stage == "fields" else "Offline draft preview"
            page.set_content(f"""<!doctype html><html><head><meta charset='utf-8'>
                <meta http-equiv='Content-Security-Policy'
                      content="default-src 'none'; style-src 'unsafe-inline'; form-action 'none'">
                <style>body{{font:17px system-ui;margin:36px;color:#16302a}} h1{{font-size:30px}}
                table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:10px;
                border-bottom:1px solid #d9e2dd;overflow-wrap:anywhere}} th{{background:#edf3ef}}</style>
                </head><body><h1>{title}</h1><p>Dry run · Jobmate</p><table>
                <tr><th>Field</th><th>Type</th><th>Review</th></tr>{body}</table></body></html>""",
                wait_until="domcontentloaded", timeout=5000)
            images[stage] = page.screenshot(full_page=True, timeout=6000)
        context.close()
        browser.close()
    if any(len(item) > 1_500_000 for item in images.values()):
        raise ValueError("The generated preview exceeds the artifact size limit.")
    return images
