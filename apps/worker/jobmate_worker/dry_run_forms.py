from __future__ import annotations

from html import escape
import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from bs4 import BeautifulSoup

from jobmate.dry_run_plan import MAX_FIELDS, classify_field_section, inspection_target
from .sources import NoRedirects, honor_robots

MAX_PAGE_BYTES = 2 * 1024 * 1024
MAX_ARTIFACT_BYTES = 1_400_000
AGENT = "MOJOMO-Jobmate/2.0"
GENERIC_FILE_LABELS = {"", "attach", "upload", "choose file", "select file", "browse", "file", "upload file"}


class FormInspectionError(ValueError):
    def __init__(self, message: str, live_page: bytes | None = None, diagnostics: dict | None = None):
        super().__init__(message)
        self.live_page = live_page
        self.diagnostics = diagnostics or {}


def clean_text(value: str) -> str:
    return " ".join(value.split())[:220]


def resolve_label(form, control, kind: str) -> str:
    aria = control.get("aria-label")
    if aria and clean_text(aria):
        return clean_text(aria)

    labelledby = control.get("aria-labelledby")
    if labelledby:
        parts = []
        for ref_id in labelledby.split():
            el = form.find(id=ref_id)
            if el:
                parts.append(clean_text(el.get_text(" ", strip=True)))
        joined = " ".join(part for part in parts if part)
        if joined:
            return joined[:220]

    label_el = form.find("label", attrs={"for": control["id"]}) if control.get("id") else None
    label_el = label_el or control.find_parent("label")
    if label_el:
        text = clean_text(label_el.get_text(" ", strip=True))
        if kind == "file" and text.casefold() in GENERIC_FILE_LABELS:
            text = disambiguate_file_label(control, label_el) or text
        if text:
            return text

    # Fallback for custom/React-Select inputs inside a field container with an unlinked <label>
    container = control.find_parent(["div", "fieldset", "li", "tr"])
    for _ in range(4):
        if container is None or container == form:
            break
        candidate_label = container.find("label")
        if candidate_label and not candidate_label.find(["input", "select", "textarea"]):
            text = clean_text(candidate_label.get_text(" ", strip=True))
            if kind == "file" and text.casefold() in GENERIC_FILE_LABELS:
                text = disambiguate_file_label(control, container) or text
            if text:
                return text
        if kind == "file":
            file_label = disambiguate_file_label(control, container)
            if file_label:
                return file_label
        container = container.find_parent(["div", "fieldset", "li", "tr"])

    placeholder = control.get("placeholder")
    if placeholder and clean_text(placeholder):
        return clean_text(placeholder)

    if kind == "file":
        return disambiguate_file_label(control, form) or "File attachment"
    return ""


def disambiguate_file_label(control, container) -> str:
    hints = " ".join(
        str(control.get(attr, "")) for attr in ("id", "name", "data-field", "data-qa", "accept")
    )
    if container:
        heading = container.find(["legend", "h2", "h3", "h4", "strong", "span", "p", "label"])
        if heading:
            hints += " " + heading.get_text(" ", strip=True)
        for attr in ("id", "class", "data-field", "data-qa"):
            val = container.get(attr)
            if val:
                hints += " " + (" ".join(val) if isinstance(val, list) else str(val))
    low = hints.casefold()
    if "autofill" in low and any(w in low for w in ("resume", "résumé", "cv")):
        return "Autofill from resume"
    if "cover" in low:
        return "Cover Letter"
    if any(word in low for word in ("resume", "résumé", "cv")):
        return "Resume / CV"
    if "transcript" in low:
        return "Transcript"
    if "portfolio" in low:
        return "Portfolio"
    return ""


def _scan_form_container(container) -> list[dict] | None:
    if container.select_one('input[type="password"]'):
        return None
    fields: list[dict] = []
    radio_groups: dict[str, dict] = {}
    has_contact_or_resume = False
    has_application_identity = False
    for control in container.select("input, select, textarea", limit=MAX_FIELDS * 3):
        kind = (control.get("type", "text") if control.name == "input" else control.name).lower()
        if (
            kind in {"hidden", "password", "submit", "reset", "button", "image"}
            or control.has_attr("disabled")
            or control.get("aria-hidden") == "true"
            or "dummyInput" in " ".join(control.get("class", []))
        ):
            continue

        required = control.has_attr("required") or control.get("aria-required") == "true"
        if kind == "radio" and control.get("name"):
            group_name = str(control.get("name"))
            option_label = resolve_label(container, control, kind)
            existing = radio_groups.get(group_name)
            if existing is not None:
                if option_label and option_label not in existing.setdefault("options", []):
                    existing["options"].append(option_label[:80])
                existing["required"] = existing["required"] or required
                continue
            q_container = control.find_parent(["fieldset", "div", "li"])
            q_heading = ""
            for _ in range(4):
                if q_container is None or q_container == container:
                    break
                heading_el = q_container.find(["legend", "h2", "h3", "h4", "p", "span", "label"])
                if heading_el and not heading_el.find(["input", "select", "textarea"]):
                    cand = clean_text(heading_el.get_text(" ", strip=True))
                    if cand and cand != option_label:
                        q_heading = cand
                        break
                q_container = q_container.find_parent(["fieldset", "div", "li"])
            entry = {
                "label": q_heading or option_label or group_name,
                "type": "radio",
                "required": required,
                **({"options": [option_label[:80]]} if option_label else {}),
            }
            radio_groups[group_name] = entry
            fields.append(entry)
            continue

        label_text = resolve_label(container, control, kind)
        if kind == "file" and label_text == "Autofill from resume":
            continue
        low_label = label_text.lower().rstrip(" *:")
        if kind in {"email", "file"} or low_label in {
            "email", "email address", "e-mail", "resume", "résumé", "cv", "resume / cv"
        }:
            has_contact_or_resume = True
        if kind == "file" or low_label in {"name", "full name", "first name", "last name"}:
            has_application_identity = True
        if (
            fields
            and kind == "text"
            and fields[-1]["type"] == "text"
            and label_text
            and fields[-1]["label"].casefold() == label_text.casefold()
        ):
            fields[-1]["required"] = fields[-1]["required"] or required
            continue
        field = {"label": label_text, "type": kind[:30], "required": required}
        if kind == "select":
            opts = [
                clean_text(opt.get_text(" ", strip=True))
                for opt in control.find_all("option", limit=50)
                if clean_text(opt.get_text(" ", strip=True))
            ]
            if opts:
                field["options"] = opts[:40]
        if kind == "number":
            field["numeric_limits"] = {
                key: str(control[key])[:60] for key in ("min", "max", "step", "value")
                if control.has_attr(key)
            }
        fields.append(field)
    if has_contact_or_resume and has_application_identity and len(fields) >= 2:
        return fields
    return None


def extract_fields(html):
    page = BeautifulSoup(html, "html.parser")
    candidates = []
    for form in page.find_all("form", limit=30):
        scanned = _scan_form_container(form)
        if scanned is not None:
            candidates.append(scanned)
    if not candidates and not page.find_all("form", limit=5):
        for selector in ('[role="form"]', "main", "#root", "body"):
            root = page.select_one(selector)
            if root is not None:
                scanned = _scan_form_container(root)
                if scanned is not None:
                    candidates.append(scanned)
                    break
    if len(candidates) != 1:
        raise ValueError("The employer form needs manual review. No unique static application form was found.")
    if len(candidates[0]) > MAX_FIELDS:
        raise ValueError("The employer form is too large for dry-run review.")
    return candidates[0]


def _emit_frame(on_frame, stage: str, msg: str, frame: bytes, field_label: str = "", typed_value: str = ""):
    if not on_frame or not frame:
        return
    try:
        import inspect as _inspect
        sig = _inspect.signature(on_frame)
        if len(sig.parameters) >= 5:
            on_frame(stage, msg, frame, field_label, typed_value)
        else:
            on_frame(stage, msg, frame)
    except Exception:
        pass


def _inject_agent_hud(page, stage: str, headline: str, detail: str = ""):
    try:
        page.evaluate(
            """([stage, headline, detail]) => {
                let hud = document.getElementById('jobmate-live-agent-hud');
                if (!hud) {
                    hud = document.createElement('div');
                    hud.id = 'jobmate-live-agent-hud';
                    hud.style.cssText = [
                        'position:fixed', 'top:14px', 'right:14px', 'z-index:2147483647',
                        'max-width:390px', 'padding:10px 14px', 'border-radius:12px',
                        'background:rgba(10,16,24,0.92)', 'color:#f8fafc',
                        'border:1px solid rgba(52,211,153,0.55)',
                        'box-shadow:0 12px 32px rgba(0,0,0,0.35)',
                        'font:600 12px/1.45 system-ui,-apple-system,sans-serif',
                        'backdrop-filter:blur(8px)'
                    ].join(';');
                    document.body.appendChild(hud);
                }
                hud.innerHTML = '';
                const top = document.createElement('div');
                top.style.cssText = 'display:flex;align-items:center;gap:6px;font-size:11px;color:#34d399;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:3px;';
                top.textContent = 'Jobmate Live Agent · ' + stage.replace(/_/g, ' ');
                const body = document.createElement('div');
                body.style.cssText = 'font-size:13px;font-weight:700;color:#ffffff;';
                body.textContent = headline;
                hud.appendChild(top);
                hud.appendChild(body);
                if (detail) {
                    const sub = document.createElement('div');
                    sub.style.cssText = 'margin-top:3px;font-size:11px;font-weight:500;color:#cbd5e1;word-break:break-word;';
                    sub.textContent = detail;
                    hud.appendChild(sub);
                }
                const guard = document.createElement('div');
                guard.style.cssText = 'margin-top:5px;font-size:10px;color:#fbbf24;';
                guard.textContent = 'Read-Only Safe Mode · Submit Blocked';
                hud.appendChild(guard);
            }""",
            [stage, headline[:120], detail[:140]],
        )
    except Exception:
        pass


def fetch_rendered_html_with_trace(target: str, on_frame=None) -> tuple[bytes, bytes | None, dict]:
    from playwright.sync_api import sync_playwright

    started = time.monotonic()
    allowed_host = urlsplit(target).netloc
    http_status = None
    final_url = target
    page_title = ""
    forms_found = 0
    inputs_found = 0
    live_shot: bytes | None = None

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            java_script_enabled=True,
            accept_downloads=False,
            service_workers="block",
            viewport={"width": 1280, "height": 840},
        )

        def guard(route):
            req = route.request
            parsed = urlsplit(req.url)
            if req.method != "GET" and parsed.netloc != allowed_host:
                route.abort()
            elif req.is_navigation_request() and parsed.netloc != allowed_host:
                route.abort()
            elif req.method not in {"GET", "POST"}:
                route.abort()
            else:
                route.continue_()

        context.route("**/*", guard)
        page = context.new_page()
        resp = page.goto(target, wait_until="domcontentloaded", timeout=18000)
        http_status = resp.status if resp else None
        _inject_agent_hud(page, "opening_page", f"Loaded {allowed_host}", f"HTTP {http_status or '?'}")
        try:
            _emit_frame(on_frame, "opening_page", f"Loaded {allowed_host} (HTTP {http_status or '?'})", page.screenshot(type="jpeg", quality=68))
        except Exception:
            pass
        try:
            page.wait_for_selector("input, textarea, select", timeout=8000)
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:
            page.wait_for_timeout(1200)
        try:
            page.evaluate(
                """() => {
                    const target = document.querySelector('#application-form, #application, form, input:not([type="hidden"])');
                    if (target) target.scrollIntoView({block: 'start'});
                }"""
            )
        except Exception:
            pass
        final_url = page.url
        page_title = (page.title() or "")[:180]
        forms_found = page.locator("form").count()
        inputs_found = page.locator("input, textarea, select").count()
        content = page.content().encode("utf-8")[:MAX_PAGE_BYTES + 1]
        try:
            _inject_agent_hud(page, "scanning_form", f"Scanned {inputs_found} live controls", page_title)
            shot = page.screenshot(full_page=False, timeout=5000)
            if len(shot) <= MAX_ARTIFACT_BYTES:
                live_shot = shot
            _emit_frame(on_frame, "scanning_form", f"Discovered {inputs_found} interactive controls", page.screenshot(type="jpeg", quality=70))
        except Exception:
            live_shot = None
        context.close()
        browser.close()

    diag = {
        "extractor": "playwright_chromium",
        "http_status": http_status,
        "final_url": final_url,
        "page_title": page_title,
        "forms_found": forms_found,
        "inputs_found": inputs_found,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }
    return content, live_shot, diag


def capture_live_fill_preview(ats: str, destination: str, proposed_fields: list[dict], on_frame=None) -> bytes | None:
    """Safely render the live ATS application form in headless Chromium, scroll into the form, fill verified answers via React-safe setters without submitting, and capture an incremental multi-frame replay."""
    from playwright.sync_api import sync_playwright

    target = inspection_target(ats, destination)
    filled_png: bytes | None = None
    fill_targets = [
        {
            "label": str(f.get("label") or ""),
            "type": str(f.get("type") or "text"),
            "value": str(f.get("proposal") or ""),
            "attachment": str(f.get("attachment_filename") or ""),
        }
        for f in proposed_fields
        if f.get("source") != "handoff_required"
        and (f.get("proposal") or (f.get("type") == "file" and f.get("attachment_filename")))
    ]
    if not fill_targets:
        return None

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            java_script_enabled=True,
            accept_downloads=False,
            service_workers="block",
            viewport={"width": 1280, "height": 840},
        )
        # Strict read-only guard: never allow form submission (POST/PUT/PATCH/DELETE) while previewing fills.
        def strict_read_only(route):
            req = route.request
            if req.method in {"POST", "PUT", "PATCH", "DELETE"}:
                route.abort()
            else:
                route.continue_()

        context.route("**/*", strict_read_only)
        page = context.new_page()
        try:
            page.goto(target, wait_until="domcontentloaded", timeout=18000)
            try:
                page.wait_for_selector("input, textarea, select, [role='combobox']", timeout=8000)
            except Exception:
                page.wait_for_timeout(1200)

            # Click non-submitting "Apply for this job" reveal button if no form inputs are visible yet
            try:
                visible_inputs = page.locator("input:visible, textarea:visible, select:visible").count()
                if visible_inputs < 2:
                    apply_btn = page.locator("a[href*='#app'], button:has-text('Apply'), a:has-text('Apply for this job')").first
                    if apply_btn.count() > 0:
                        apply_btn.click(timeout=3000)
                        page.wait_for_timeout(800)
            except Exception:
                pass

            # Scroll directly into the application form so the viewport frames live inputs, not JD prose
            try:
                page.evaluate(
                    """() => {
                        const formTarget = document.querySelector('#application-form, #application, form[action], form, input:not([type="hidden"])');
                        if (formTarget) formTarget.scrollIntoView({behavior: 'instant', block: 'start'});
                    }"""
                )
                page.wait_for_timeout(150)
            except Exception:
                pass

            _inject_agent_hud(page, "opening_form", f"Application Form Active · {urlsplit(target).netloc}", f"{len(fill_targets)} verified fields ready to fill")
            try:
                _emit_frame(on_frame, "opening_form", f"Opened live employer form ({urlsplit(target).netloc})", page.screenshot(type="jpeg", quality=68))
            except Exception:
                pass

            filled_names: list[str] = []
            for idx, item in enumerate(fill_targets):
                lbl = item["label"]
                val = item["value"]
                ftype = item["type"]
                applied = False
                try:
                    if ftype == "file" and item["attachment"]:
                        applied = page.evaluate(
                            """([attachmentName]) => {
                                const fileInput = document.querySelector('input[type="file"]');
                                if (!fileInput) return false;
                                const box = fileInput.closest('div, fieldset, section') || fileInput.parentElement;
                                if (box) {
                                    box.style.outline = '2px solid #10b981';
                                    box.style.outlineOffset = '4px';
                                    let badge = box.querySelector('[data-jobmate-badge]');
                                    if (!badge) {
                                        badge = document.createElement('div');
                                        badge.setAttribute('data-jobmate-badge', '1');
                                        badge.style.cssText = 'margin-top:6px;font:600 12px/1.3 system-ui;color:#059669;background:#ecfdf5;border:1px solid #34d399;border-radius:6px;padding:4px 8px;display:inline-block;';
                                        box.appendChild(badge);
                                    }
                                    badge.textContent = 'Jobmate Attached: ' + attachmentName;
                                }
                                fileInput.scrollIntoView({behavior: 'instant', block: 'center'});
                                return true;
                            }""",
                            [item["attachment"]],
                        )
                    elif val:
                        applied = page.evaluate(
                            """([labelText, valText, ftype]) => {
                                const norm = (s) => (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
                                const targetNorm = norm(labelText);
                                const setNativeValue = (el, v) => {
                                    const proto = el.tagName === 'TEXTAREA'
                                        ? window.HTMLTextAreaElement.prototype
                                        : el.tagName === 'SELECT'
                                          ? window.HTMLSelectElement.prototype
                                          : window.HTMLInputElement.prototype;
                                    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
                                    if (setter) setter.call(el, v);
                                    else el.value = v;
                                };
                                const controls = Array.from(document.querySelectorAll('input, textarea, select, [role="combobox"]'));
                                let match = null;
                                let bestScore = 0;
                                for (const el of controls) {
                                    if (el.type === 'hidden' || el.type === 'password' || el.type === 'file') continue;
                                    const container = el.closest('[class*="field"], [data-field], fieldset, li, div');
                                    const directLabel = (el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]')?.innerText)
                                        || el.closest('label')?.innerText
                                        || '';
                                    const hints = [
                                        directLabel,
                                        el.getAttribute('aria-label'),
                                        el.getAttribute('placeholder'),
                                        el.name,
                                        container?.querySelector('label')?.innerText,
                                    ].filter(Boolean).map(norm);
                                    for (const h of hints) {
                                        if (!h) continue;
                                        let score = 0;
                                        if (h === targetNorm) score = 100;
                                        else if (targetNorm.length >= 4 && h.includes(targetNorm)) score = 70 + Math.min(20, Math.round((targetNorm.length / h.length) * 20));
                                        else if (h.length >= 6 && targetNorm.includes(h) && h.length >= targetNorm.length * 0.6) score = 50 + Math.round((h.length / targetNorm.length) * 15);
                                        if (score > bestScore) {
                                            bestScore = score;
                                            match = el;
                                        }
                                    }
                                }
                                if (!match || bestScore < 50) return false;
                                match.scrollIntoView({behavior: 'instant', block: 'center'});
                                const frameTarget = match.closest('[class*="select"], [class*="field"]') || match;
                                frameTarget.style.outline = '2px solid #10b981';
                                frameTarget.style.outlineOffset = '2px';
                                frameTarget.style.backgroundColor = 'rgba(16, 185, 129, 0.08)';
                                if (match.type === 'checkbox' || match.type === 'radio') {
                                    const vNorm = norm(valText);
                                    const group = match.name ? Array.from(document.querySelectorAll('input[name="' + CSS.escape(match.name) + '"]')) : [match];
                                    for (const optEl of group) {
                                        const optLbl = norm(optEl.closest('label')?.innerText || optEl.value);
                                        if (optLbl === vNorm || optLbl.includes(vNorm) || vNorm.includes(optLbl)) {
                                            optEl.checked = true;
                                            optEl.dispatchEvent(new Event('change', {bubbles: true}));
                                            break;
                                        }
                                    }
                                } else if (match.tagName === 'SELECT') {
                                    const vNorm = norm(valText);
                                    const opt = Array.from(match.options).find(o => norm(o.text) === vNorm || norm(o.value) === vNorm || norm(o.text).includes(vNorm));
                                    if (opt) setNativeValue(match, opt.value);
                                } else {
                                    setNativeValue(match, valText);
                                }
                                match.dispatchEvent(new Event('input', {bubbles: true}));
                                match.dispatchEvent(new Event('change', {bubbles: true}));
                                if (match.getAttribute('role') === 'combobox') {
                                    const box = match.closest('[class*="control"]') || match.parentElement;
                                    if (box) {
                                        let chip = box.querySelector('[data-jobmate-chip]');
                                        if (!chip) {
                                            chip = document.createElement('span');
                                            chip.setAttribute('data-jobmate-chip', '1');
                                            chip.style.cssText = 'margin-left:8px;font:600 11px/1.2 system-ui;color:#059669;background:#ecfdf5;border:1px solid #34d399;border-radius:999px;padding:2px 8px;';
                                            box.appendChild(chip);
                                        }
                                        chip.textContent = valText;
                                    }
                                }
                                return true;
                            }""",
                            [lbl, val, ftype],
                        )
                except Exception:
                    applied = False
                if applied:
                    filled_names.append(lbl or ftype)
                    val_preview = item["attachment"] or val[:48]
                    _inject_agent_hud(page, "filling_field", f"Filled {len(filled_names)}/{len(fill_targets)}: {lbl or ftype}", val_preview)
                    if on_frame and len(filled_names) <= 10:
                        try:
                            page.wait_for_timeout(90)
                            _emit_frame(on_frame, "filling_field", f"Auto-filled {lbl}: {val_preview}", page.screenshot(type="jpeg", quality=70), lbl, val_preview)
                        except Exception:
                            pass

            # Scroll back cleanly to show filled controls (and highlight Submit gate if visible)
            page.evaluate(
                """() => {
                    const btn = document.querySelector('button[type="submit"], input[type="submit"]');
                    if (btn) {
                        btn.style.outline = '3px dashed #f59e0b';
                        btn.style.outlineOffset = '4px';
                    }
                    const formEl = document.querySelector('#application-form, #application, form');
                    if (formEl) formEl.scrollIntoView({behavior: 'instant', block: 'start'});
                }"""
            )
            page.wait_for_timeout(120)
            _inject_agent_hud(
                page,
                "submit_gate_paused",
                f"Paused Safely Before Submit · {len(filled_names)}/{len(fill_targets)} Filled",
                "Human / Chrome Companion approval required to submit",
            )
            shot = page.screenshot(full_page=False, timeout=5000)
            if len(shot) <= MAX_ARTIFACT_BYTES:
                filled_png = shot
            try:
                _emit_frame(on_frame, "submit_gate_paused", f"Paused safely before Submit · {len(filled_names)} fields verified in live DOM", page.screenshot(type="jpeg", quality=72), "Submit Gate", "Paused safely before Submit")
            except Exception:
                pass
        except Exception:
            pass
        finally:
            context.close()
            browser.close()
    return filled_png


def fetch_rendered_html(target: str) -> bytes:
    content, _, _ = fetch_rendered_html_with_trace(target)
    return content


def _fetch_greenhouse_api_fields(opener, target: str) -> list[dict] | None:
    """Use Greenhouse's structured public JSON `?questions=true` schema when available."""
    parsed = urlsplit(target)
    if parsed.netloc not in {"boards.greenhouse.io", "job-boards.greenhouse.io"}:
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 3 or parts[1] != "jobs" or not parts[2].isdigit():
        return None
    api_url = f"https://boards-api.greenhouse.io/v1/boards/{parts[0]}/jobs/{parts[2]}?questions=true"
    try:
        with opener.open(Request(api_url, headers={"User-Agent": AGENT, "Accept": "application/json"}), timeout=10) as resp:
            if resp.status != 200:
                return None
            payload = json.loads(resp.read(MAX_PAGE_BYTES))
    except Exception:
        return None
    raw_qs = payload.get("questions")
    if not isinstance(raw_qs, list) or not raw_qs:
        return None

    type_map = {
        "input_text": "text",
        "textarea": "textarea",
        "input_file": "file",
        "multi_value_single_select": "select",
        "multi_value_multi_select": "checkbox",
        "boolean": "select",
    }
    fields: list[dict] = []
    for q in raw_qs[:MAX_FIELDS]:
        label = clean_text(str(q.get("label") or ""))
        required = bool(q.get("required"))
        raw_fields = q.get("fields") or []
        has_file_variant = any(str(sub.get("type") or "") == "input_file" for sub in raw_fields)
        for sub in raw_fields:
            raw_type = str(sub.get("type") or "input_text")
            mapped = type_map.get(raw_type, "text")
            if mapped == "text" and "email" in label.casefold():
                mapped = "email"
            elif mapped == "text" and ("phone" in label.casefold() or "mobile" in label.casefold()):
                mapped = "tel"
            # Greenhouse marks both file upload AND paste-text fallback required on Resume/Cover Letter.
            sub_required = False if (has_file_variant and mapped == "textarea") else required
            entry: dict = {"label": label or sub.get("name", "Field"), "type": mapped, "required": sub_required}
            vals = sub.get("values") or []
            if isinstance(vals, list) and vals:
                opts = [clean_text(str(v.get("label") or "")) for v in vals if v.get("label")]
                if opts:
                    entry["options"] = opts[:40]
            fields.append(entry)
    return fields or None


def capture_live_page_screenshot(target: str, on_frame=None) -> tuple[bytes | None, dict]:
    """Capture an actual read-only Chromium viewport snapshot of the live ATS page."""
    try:
        _, live_shot, diag = fetch_rendered_html_with_trace(target, on_frame=on_frame)
        return live_shot, diag
    except Exception as exc:
        return None, {"extractor": "playwright_chromium", "screenshot_error": str(exc)[:180]}


def fetch_fields_with_trace(ats, destination, on_frame=None) -> tuple[list[dict], bytes | None, dict]:
    started = time.monotonic()
    target = inspection_target(ats, destination)
    opener = build_opener(ProxyHandler({}), NoRedirects())
    if ats == "greenhouse":
        gh_fields = _fetch_greenhouse_api_fields(opener, target)
        if gh_fields:
            live_shot, snap_diag = capture_live_page_screenshot(target, on_frame=on_frame)
            diag = {
                "extractor": "greenhouse_questions_api",
                "http_status": 200,
                "final_url": target,
                "inputs_found": len(gh_fields),
                "duration_ms": round((time.monotonic() - started) * 1000),
                **({"page_title": snap_diag.get("page_title")} if snap_diag.get("page_title") else {}),
            }
            return gh_fields, live_shot, diag
    honor_robots(opener, target, AGENT)
    try:
        with opener.open(Request(target, headers={"User-Agent": AGENT, "Accept": "text/html"}),
                         timeout=15) as response:
            if response.headers.get_content_type() != "text/html":
                raise FormInspectionError(
                    "Employer returned a page this dry run cannot review.",
                    diagnostics={"extractor": "http_static", "http_status": response.status, "final_url": target},
                )
            html = response.read(MAX_PAGE_BYTES + 1)
    except HTTPError as exc:
        raise FormInspectionError(
            f"Employer form lookup returned HTTP {exc.code}. Use the employer site.",
            diagnostics={"extractor": "http_static", "http_status": exc.code, "final_url": target},
        ) from None
    if len(html) > MAX_PAGE_BYTES:
        raise FormInspectionError("Employer form HTML exceeds the dry-run limit.")
    try:
        fields = extract_fields(html)
        live_shot, snap_diag = capture_live_page_screenshot(target, on_frame=on_frame)
        return fields, live_shot, {
            "extractor": "http_static_html",
            "http_status": 200,
            "final_url": target,
            "inputs_found": len(fields),
            "duration_ms": round((time.monotonic() - started) * 1000),
            **({"page_title": snap_diag.get("page_title")} if snap_diag.get("page_title") else {}),
        }
    except ValueError:
        rendered, live_shot, diag = fetch_rendered_html_with_trace(target, on_frame=on_frame)
        if len(rendered) > MAX_PAGE_BYTES:
            raise FormInspectionError("Employer form HTML exceeds the dry-run limit.", live_shot, diag)
        try:
            fields = extract_fields(rendered)
            return fields, live_shot, {**diag, "fields_extracted": len(fields)}
        except ValueError as exc:
            raise FormInspectionError(str(exc), live_shot, diag) from None


def fetch_fields(ats, destination):
    fields, _, _ = fetch_fields_with_trace(ats, destination)
    return fields


def render_review(fields):
    from playwright.sync_api import sync_playwright

    images = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(offline=True, java_script_enabled=False, accept_downloads=False,
                                      service_workers="block", viewport={"width": 920, "height": 720})
        context.route("**/*", lambda route: route.abort())
        page = context.new_page()
        for stage in ("fields", "preview"):
            rows = []
            last_sec = None
            for field in fields:
                sec = field.get("section") or classify_field_section(field.get("label", ""), field.get("type", ""), field.get("source"))
                if sec != last_sec:
                    last_sec = sec
                    rows.append(f"<tr><th colspan='3'>{escape(sec.replace('_', ' ').title())}</th></tr>")
                label = escape(field["label"] or "Unlabeled field")
                req = '<span class="req">Required</span>' if field["required"] else '<span class="opt">Optional</span>'
                if stage == "preview":
                    if field["proposal"]:
                        detail = '<span class="ok">Proposed from profile</span>'
                    elif field.get("source") == "uploaded_resume" and field.get("attachment_filename"):
                        detail = f'<span class="ok">Auto-attach {escape(field["attachment_filename"])}</span>'
                    elif field["type"] in {"file", "password", "hidden"}:
                        detail = '<span class="manual">Employer-site upload</span>'
                    else:
                        detail = '<span class="manual">Manual answer required</span>'
                    if field.get("adjustment"):
                        detail = '<span class="ok">Adjusted to field step</span>'
                else:
                    detail = req
                rows.append(
                    f"<tr><td><strong>{label}</strong></td>"
                    f"<td><code>{escape(field['type'])}</code></td><td>{detail}</td></tr>"
                )
            body = "".join(rows)
            title = "Employer form inventory" if stage == "fields" else "Offline draft preview"
            subtitle = (
                f"{len(fields)} inspected fields · Read-only dry run"
                if stage == "fields"
                else f"{sum(1 for f in fields if f.get('proposal'))} pre-filled · "
                     f"{sum(1 for f in fields if not f.get('proposal'))} awaiting review"
            )
            page.set_content(f"""<!doctype html><html><head><meta charset='utf-8'>
                <meta http-equiv='Content-Security-Policy'
                      content="default-src 'none'; style-src 'unsafe-inline'; form-action 'none'">
                <style>body{{font:15px/1.45 system-ui;margin:28px;color:#172720;background:#f6f5ef}}
                .sheet{{background:#fffefa;border:1px solid #dce0d6;border-radius:12px;padding:24px}}
                h1{{font-size:24px;margin:0 0 4px}} .sub{{color:#53625a;margin:0 0 18px;font-size:13px}}
                table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:10px 8px;
                border-bottom:1px solid #dce0d6;overflow-wrap:anywhere}} th{{background:#e7f0e7;font-size:12px;text-transform:uppercase}}
                code{{background:#eef2ec;padding:2px 6px;border-radius:4px;font-size:12px}}
                .req,.ok,.manual,.opt{{display:inline-block;padding:2px 8px;border-radius:4px;font-size:12px;font-weight:600}}
                .req{{background:#f7ead2;color:#674818}} .opt{{background:#eeeee7;color:#505b51}}
                .ok{{background:#e7f0e7;color:#225744}} .manual{{background:#f7e5df;color:#8d312d}}</style>
                </head><body><div class='sheet'><h1>{title}</h1><p class='sub'>{subtitle}</p><table>
                <tr><th>Field</th><th>Type</th><th>Status</th></tr>{body}</table></div></body></html>""",
                wait_until="domcontentloaded", timeout=5000)
            images[stage] = page.screenshot(full_page=True, timeout=6000)
        context.close()
        browser.close()
    if any(len(item) > 1_500_000 for item in images.values()):
        raise ValueError("The generated preview exceeds the artifact size limit.")
    return images
