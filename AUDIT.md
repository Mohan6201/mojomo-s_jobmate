# MOJOMO'S Jobmate — Phase 1 Audit (`AUDIT.md`)

**Audited:** `http://127.0.0.1:18080` (`mojomo-jobmate`)  
**Repository:** `/mnt/d/Projects/MOJOMO'S Jobmate`  
**Date:** 2026-12-03

---

## 1. Repository & Architecture Map

### Active Dockerized Stack (`compose.yaml`)
| Service | Image / Build | Port / Access | Role |
|---|---|---|---|
| `postgres` | `pgvector/pgvector:0.8.1-pg16` | `5432` (internal) | Primary database (`jobmate`), pgvector extension, `LISTEN/NOTIFY` triggers |
| `redis` | `redis:7.4-alpine` (`ingestion` profile) | `6379` (internal) | Sorted-set schedule (`jobmate:boards:due`) for board ingestion |
| `migrate` | `apps/api/Dockerfile` (`python -m jobmate.cli migrate`) | One-shot | Runs `infra/migrations/001..012_*.sql` before `api` starts |
| `api` | `apps/api/Dockerfile` (Node 22 build + Python 3.12) | `127.0.0.1:18080 -> 8000` | FastAPI backend (`uvicorn jobmate.api:app`), auth UI (`/`), static Next.js export (`/workspace/`) |
| `worker` | `apps/worker/Dockerfile` (`ingestion` profile) | Background loop | Polls Greenhouse, Lever, Ashby feeds from `infra/job-boards.json` |
| `dry-run` | `apps/worker/Dockerfile.dry-run` (`application-preview` profile) | Background loop | LangGraph + BeautifulSoup + Playwright form inspector & offline preview renderer |

Additional compose files (not started by default `compose.yaml`):
- `infra/monitoring/compose.yaml`: `metrics` (`jobmate.metrics:app` on `:9100`), `prometheus`, `grafana` (`127.0.0.1:13000`).
- `infra/ec2/compose.yaml`: Production Caddy TLS reverse proxy overlay (`80`/`443`).

### Frameworks, Database & Integrations
- **Frontend:** Next.js `16.4.6` (`output: 'export'`, `basePath: '/workspace'`), React `19.2.6`, custom CSS (`apps/web/app/workspace.css`). Auth UI (`/`) is vanilla HTML/CSS/JS served from `apps/api/jobmate/auth_ui/`.
- **Backend:** FastAPI `0.115.12`, Uvicorn `0.34.2`, Pydantic `>=2.11,<3`, Psycopg `3.2.9`, `pypdf`, `google-auth`, `cryptography`.
- **Worker / Dry-run:** `langgraph`, `beautifulsoup4`, `playwright` (Chromium), `redis`, `psycopg`.
- **Browser Companion:** Chrome MV3 TypeScript extension (`apps/extension/`, v0.3.0) for Greenhouse, Lever, and Ashby job pages (`#save-posting` handoff + clipboard autofill packet).
- **Database Schema:** 12 SQL migrations (`infra/migrations/001_profile.sql` through `012_workspace_refresh.sql`). Live DB counts at audit time: `1` owner, `3` profile revisions, `1` preferences row, `595` jobs (`589` matchable), `3443` `job_matches`, `3443` `job_routes`, `1` `application_dry_runs`, `1` `tracked_applications`, `0` `job_reviews`.
- **Environment Config (`.env`):** `JOBMATE_DB_PASSWORD` (set), `JOBMATE_API_PORT=18080`, `JOBMATE_GRAFANA_PASSWORD` (set); `JOBMATE_ORIGIN`, `JOBMATE_INGESTION_CONTACT`, `JOBMATE_GOOGLE_CLIENT_ID`, `JOBMATE_GOOGLE_CLIENT_SECRET`, `JOBMATE_GOOGLE_OWNER_EMAIL` are currently blank.
- **External Integrations:**
  - Greenhouse Job Board API (`boards-api.greenhouse.io`) — `gitlab` (242 jobs)
  - Lever Postings API (`api.lever.co`) — `palantir` (304 jobs), `valgenesis` (10 jobs)
  - Ashby Job Board API (`api.ashbyhq.com`) — `linear` (31 jobs)
  - Google OIDC (`accounts.google.com` / `oauth2.googleapis.com`) — disabled while env vars are blank.

### Legacy / Duplicate Code at Repo Root
- Root `package.json` (`mojomos-jobmate` v0.6.0), `server.mjs`, `account.mjs`, `applications.mjs`, `automation.mjs`, `gmail.mjs`, `inbox.mjs`, `public/*`, `test/*` implement an older standalone Node.js app on port `4173`.
- Root `README.md` documents only that Node.js app (`npm start`, port `4173`), not the Dockerized FastAPI/Next.js stack.
- Root also contains 21 `.bundle` files, 5 `.zip` archives, `Otto-*.md`, and `phase-a/` (duplicating `docs/`).

---

## 2. Docker Compose Status & Logs (`--tail=200`)

| Container | Status | Log Findings |
|---|---|---|
| `mojomo-jobmate-postgres-1` | `Up (healthy)` | Clean recovery after prior host/daemon interruptions (`2026-12-02 18:48`, `2026-12-03 09:06`); accepting connections. |
| `mojomo-jobmate-redis-1` | `Up (healthy)` | Loaded AOF cleanly; ready on `6379`. |
| `mojomo-jobmate-migrate-1` | `Exited (0)` | Completed migrations cleanly (no errors). |
| `mojomo-jobmate-api-1` | `Up (healthy)` | Running on `:8000`; emits Pydantic `UnsupportedFieldAttributeWarning` (`repr=False` inside `Annotated[..., Field(...)]` in `apps/api/jobmate/models.py`). |
| `mojomo-jobmate-worker-1` | `Up` | Emits repeated `ERROR:jobmate.ingestion:Ingestion stopped because storage is unavailable (OperationalError)` on DB restarts/disconnects (exits with code 1 and relies on Docker restart). All 4 boards currently have `failures=0`. |
| `mojomo-jobmate-dry-run-1` | `Up` | Empty logs since last start. |

Existing unit tests run from host:
- `apps/api/tests`: 31/31 unittest cases pass (`0.770s`).
- `apps/worker/tests`: 8/8 unittest cases pass (`0.004s`).

---

## 3. Backend Route ↔ Frontend Caller Matrix

| Method & Path | Backend Module | Frontend Caller | Status / Notes |
|---|---|---|---|
| `GET /healthz` | `api.py` | Docker healthcheck | Healthy (`{"status":"ready"}`) |
| `GET /` | `auth_routes.py` | Browser entry / redirects | Serves `auth_ui/index.html` |
| `GET /auth/login.css`, `/auth/login.js` | `auth_routes.py` | `auth_ui/index.html` | Works (`200`); **`GET /auth/login` returns `404`** |
| `GET /api/auth/status` | `auth_routes.py` | `auth_ui/login.js`, `page.jsx` | Works (`200`) |
| `POST /api/auth/setup` | `auth_routes.py` | `auth_ui/login.js` | Works when un-enrolled |
| `POST /api/auth/google/start` | `auth_routes.py` | `auth_ui/login.js` | Disabled (`503` when Google env blank) |
| `GET /api/auth/google/callback` | `auth_routes.py` | Google OAuth redirect | Disabled when Google env blank |
| `POST /api/session` | `api.py` | `auth_ui/login.js` | Works (`204`) |
| `DELETE /api/session` | `api.py` | `auth_ui/login.js`, `page.jsx` | Works (`204`) |
| `DELETE /api/session/others` | `api.py` | `auth_ui/login.js` | Works (`200`) |
| `GET /workspace/`, `/workspace/_next/*` | `workspace.py` | Browser workspace shell | Works (`200`); redirects unauthenticated to `/` |
| `GET /api/workspace/events` | `workspace_events.py` | `summary.jsx` **only** | SSE (`200`); unused by other 5 views; `CapacityLimiter(4)`; aborts on navigation |
| `GET /api/summary` | `summary_routes.py` | `summary.jsx` | Works (`200`) |
| `POST /api/resumes` | `api.py` | `profile.jsx` | Works; PDF parser splits lines & omits `name`/`experience_years` |
| `GET /api/resumes/{resume_id}` | `api.py` | `profile.jsx` | Works (`200`) |
| `GET /api/profile` | `api.py` | `profile.jsx`, `resume-export.jsx` | Works (`200`) |
| `PUT /api/profile` | `api.py` | `profile.jsx` | Works (`200`) |
| `GET /api/preferences` | `api.py` | `panels.jsx` (`Settings`) | Works (`200`) |
| `PUT /api/preferences` | `api.py` | `panels.jsx` (`Settings`) | Works (`200`) |
| `POST /api/preferences/location-preview` | `api.py` | `location-priorities.jsx` | Works (`200`) |
| `POST /api/matches/rebuild` | `api.py` | `panels.jsx` (`Matches`, `Settings`) | Works (`200`) |
| `POST /api/routes/rebuild` | `api.py` | **NONE** | **Unused route** — no frontend caller |
| `GET /api/matches` | `api.py` | `panels.jsx` (`Matches`) | Works (`200`); only shows scored `job_matches`, misses newly ingested unscored jobs |
| `GET /api/dry-runs/control` | `dry_run_routes.py` | `preview-control.jsx` | Works (`200`) |
| `PUT /api/dry-runs/control` | `dry_run_routes.py` | `preview-control.jsx` | Works (`200`) |
| `POST /api/dry-runs` | `dry_run_routes.py` | `panels.jsx` (`Matches`) | Works (`201`) |
| `GET /api/dry-runs` | `dry_run_routes.py` | `panels.jsx` (`DryRuns`) | Works (`200`); polled every 5s |
| `GET /api/dry-runs/{run_id}` | `dry_run_routes.py` | `panels.jsx` (`DryRuns`) | Works (`200`) |
| `GET /api/dry-runs/{run_id}/artifacts/{kind}` | `dry_run_routes.py` | `panels.jsx` (`DryRuns`) | Works (`200`) |
| `POST /api/dry-runs/{run_id}/fill` | `dry_run_routes.py` | `approved-answers.jsx` | Works (`200`) |
| `POST /api/dry-runs/{run_id}/review` | `dry_run_routes.py` | `panels.jsx` (`DryRuns`) | Works (`200`) |
| `GET /api/applications` | `tracker_routes.py` | `panels.jsx` (`Applications`) | Works (`200`); no polling or SSE |
| `POST /api/applications` | `tracker_routes.py` | `panels.jsx` (`Matches`), `applications.jsx` | Works (`200`) |
| `GET /api/applications/{application_id}` | `tracker_routes.py` | `applications.jsx` | Works (`200`) |
| `PATCH /api/applications/{application_id}/status` | `tracker_routes.py` | `applications.jsx` | Works (`200`) |
| `GET /api/job-reviews/{job_id}` | `review_routes.py` | `job-review.jsx` | Works (`200`); only fetched on manual button click |
| `POST /api/job-reviews/{job_id}` | `review_routes.py` | `job-review.jsx` | Works (`200`); deterministic rules only |
| `GET /metrics` | `metrics.py` | Prometheus (monitoring stack) | **Unmounted** on main `api` service; only in `infra/monitoring/compose.yaml` |

---

## 4. Ranked Findings

### Priority 1 — Broken

- **B1. Dry-run form extraction produces `Unlabeled field`, duplicate `Attach` labels, and unpopulated `First Name` / `Last Name`**
  - *Evidence:* Live DB `application_dry_runs` (`e3c974d7-ffe4-4790-9491-733a3ea7485c`, GitLab Greenhouse) and `Dry runs` detail view show 4 required text inputs labeled `"Unlabeled field"` (fields 5, 8, 14, 16), two identical `"Attach"` file rows (fields 9, 10), and blank `First Name` / `Last Name` (`proposal: null`) despite `Mohana Srinivasan` existing in `profile_revisions`.
  - *Root Cause:* `apps/worker/jobmate_worker/dry_run_forms.py:extract_fields` only checks `aria-label`, `<label for=id>`, and parent `<label>`, missing adjacent/container labels and React-Select/combobox controls as well as file-group headings (`Resume`/`Cover Letter`). `apps/api/jobmate/dry_run_plan.py:PROFILE_LABELS` maps only `"full name"` / `"name"`, not `"first name"` / `"last name"`.

- **B2. Ingestion worker crashes on transient DB errors & new jobs remain unscored until manual rebuild**
  - *Evidence:* `worker-1` logs show `ERROR:jobmate.ingestion:Ingestion stopped because storage is unavailable (OperationalError)` whenever Postgres disconnects/restarts. Additionally, `worker.py` writes to `jobs` / `job_observations` without triggering `job_matches` or `job_routes` updates, so `GET /api/matches` omits newly ingested jobs until the user manually clicks `Rebuild matches`.
  - *Root Cause:* `apps/worker/jobmate_worker/worker.py:run()` holds a single advisory-lock connection and exits on `psycopg.Error` (`SystemExit(1)`), and has no match/route refresh hook after `save_snapshot()`.

- **B3. Search icon overlaps placeholder text and clips placeholder in `Matches` and `Applications`**
  - *Evidence:* Live browser inspection at `1280x800` and `375x812` confirms the magnifying glass SVG overlaps `"S"` in `"Search role, company, or location"` and `"Search applications"`, and `"Search role, company, or location"` clips as `"Search role, company, or locat..."`.
  - *Root Cause:* In `apps/web/app/workspace.css`, `input:not([type=checkbox],[type=hidden])` (line 174, specificity `0,2,1`) sets `padding: .55rem .7rem`, overriding `.search-field input { padding-left: 2.3rem; }` (line 141, specificity `0,1,1`).

- **B4. `GET /auth/login` returns `404` & `Profile` replacement résumé submit gives no validation feedback when empty**
  - *Evidence:* Visiting `http://127.0.0.1:18080/auth/login` returns `404 {"detail":"Not Found"}`. Clicking `Review replacement résumé` on `Profile` with no file selected shows no in-page error or status message (`apps/web/app/profile.jsx:44-54` relies solely on silent HTML5 `required`).

- **B5. Résumé parser fragments PDF lines into 38 experience entries and fails to extract `name` or `experience_years`**
  - *Evidence:* On live `Profile`, `Mohana_Srinivasan-Resume.pdf` produced 38 line-fragment `Experience or achievement` rows, `0` `name` candidates, and `0` `experience_years` candidates (`Add total years of experience` remained empty).
  - *Root Cause:* `apps/api/jobmate/resume.py:extract_candidates` appends every non-empty line under `experience`/`education` individually and has no heuristic/extraction for candidate name or experience years.

- **B6. Real-time SSE (`EventSource`) only wired to `Summary`, capped at 4 connections, and causes `net::ERR_ABORTED` on view switches**
  - *Evidence:* Live network trace showed `DryRuns` firing `GET /api/dry-runs?limit=100` repeatedly (5s interval polling), `Matches` polling every 20s, `Applications`/`Profile`/`Settings` never auto-updating, and `/api/workspace/events` logging `net::ERR_ABORTED` on navigation. `apps/api/jobmate/workspace_events.py` uses `CapacityLimiter(4)`, silently dropping connections 5+ into retry loops.

- **B7. Uncommitted working-tree edits are out of sync with the built Docker container**
  - *Evidence:* `git status` shows modified `apps/web/app/profile.jsx`, `apps/web/app/workspace.css`, `apps/api/jobmate/auth_ui/login.css`, `Otto-*.md`. `apps/api/Dockerfile` bakes `apps/web/out` into the image, so local edits are not live until rebuilt.

---

### Priority 2 — Fake / Mock / Unwired Data & Features

- **F1. Referral, Recruiter, and Portal routing (`REFERRAL_FIRST`, `EMAIL_RECRUITER`, `PORTAL_APPLY`) have no backend write API or UI**
  - *Evidence:* `apps/api/jobmate/routing.py` and `006_job_routing.sql` (`job_route_evidence`, `job_action_receipts`) implement multi-channel routing, but no API endpoint or frontend screen can add/revoke contacts, portal destinations, or action receipts. All jobs can only resolve to `DIRECT_ATS` or `SKIP`.

- **F2. `Settings` -> `Integrations` card (`apps/web/app/integrations.jsx`) is static placeholder copy**
  - *Evidence:* Displays static `<dl>` descriptions for `Chrome Companion` and `Calendar` with no real status, extension pairing/link, or actionable controls.

- **F3. `Settings` -> `Outreach` (`apps/web/app/outreach.jsx`) is a hardcoded client-side template preview**
  - *Evidence:* Builds a static template string (`Hello, I am writing to express my interest...`) in React state with no per-application outreach tracking, history, or backend integration (only saves `outreach_tone` in preferences).

- **F4. `JobReview` (`apps/api/jobmate/review_agents.py`) is deterministic rule checks (`"mode": "rules"`) and requires manual click to load**
  - *Evidence:* Expanding `Job review and next steps` in `Matches` does not auto-load an existing saved review; the backend `review_agents.py` runs static dictionary checks rather than a real review pipeline.

- **F5. Board catalog (`infra/job-boards.json`) & `ingestion_status` are hardcoded with no API or UI management**
  - *Evidence:* Only 4 boards (`gitlab`, `palantir`, `valgenesis`, `linear`) exist in a baked JSON file. Users cannot view board health, add/remove boards, or trigger an on-demand board refresh from the workspace.

- **F6. Dry-run screenshots (`dry_run_forms.py:render_review`) render a synthetic offline HTML table, not the live ATS form**
  - *Evidence:* `fields` and `preview` PNG artifacts are Playwright screenshots of a generated `<table>` summary, and `fetch_fields` uses plain `urllib` HTML fetch (fails on JS-rendered ATS forms).

---

### Priority 3 — Disorganized Codebase & Unused Code

- **D1. Dual competing apps + archive/bundle clutter at repo root**
  - *Evidence:* Root holds the legacy Node.js v0.6.0 app (`server.mjs`, `package.json`, `public/*`, `account.mjs`, `applications.mjs`, `automation.mjs`, `gmail.mjs`, `inbox.mjs`, `test/*`) alongside the Dockerized `apps/` stack, plus 21 `.bundle` files, 5 `.zip` files, `Otto-*.md`, and `phase-a/` (duplicate of `docs/`).

- **D2. Root `README.md` documents the legacy Node.js app (`:4173`) instead of the Dockerized app (`:18080`)**
  - *Evidence:* `README.md` instructs `npm start` on `127.0.0.1:4173` and documents Gmail/Resend/Ollama workflows absent from `compose.yaml`.

- **D3. Unused backend route `POST /api/routes/rebuild`**
  - *Evidence:* Defined in `apps/api/jobmate/api.py:324` with zero callers in `apps/web/` or `apps/extension/`.

- **D4. Flat ungrouped `apps/web/app/` directory & duplicated CSS tokens across `auth_ui` and `workspace`**
  - *Evidence:* 22 JSX/JS/CSS files sit flat in `apps/web/app/`; `apps/api/jobmate/auth_ui/login.css` duplicates colors/typography/buttons manually instead of sharing tokens with `apps/web/app/workspace.css`.

- **D5. Pydantic v2 `UnsupportedFieldAttributeWarning` in `apps/api/jobmate/models.py`**
  - *Evidence:* `api-1` logs warn on `Field(..., repr=False)` inside `Annotated` (`Credentials`, `OwnerSetup`).

---

### Priority 4 — Visual Polish & Responsiveness / UX

- **V1. No dark/light theme support**: `workspace.css` and `login.css` hardcode `color-scheme: light` with no theme toggle or dark palette tokens.
- **V2. Sidebar email wraps mid-word on desktop (`1280x800`)**: `mohandevopssme@gmail.com` breaks leaving a lone `m` on line 2 (`.account-email` has `overflow-wrap: anywhere` inside `15rem` sidebar).
- **V3. `Matches` toolbar wraps `Rebuild matches` onto a second row at `1280x800`**.
- **V4. `Settings` `Match thresholds` inputs misalign vertically** because `Minimum evidence coverage (%)` wraps to 2 lines under `.form-pair { align-items: start }`, and `<legend>Search preferences</legend>` straddles the top card border.
- **V5. `Workspace tour` renders off-screen below Quick Settings drawer footer** instead of appearing visibly in the viewport.
- **V6. `Summary` `Latest active listings` items are non-interactive** (clicking a listing does not navigate to it in `Matches`).

---

## 5. Phase 4 Closure & Verification Status

| ID | Status | Resolution & Verification Evidence |
|---|---|---|
| **B1** | **CLOSED** | `dry_run_forms.py` resolves container/ARIA labels, disambiguates `Resume / CV` vs `Cover Letter`, and deduplicates paired React-Select combobox inputs; `dry_run_plan.py` splits `First Name` / `Last Name` and maps LinkedIn/GitHub links. Verified via `test_dry_run_forms.py`, `test_dry_run_plan.py`, and live `Re-inspect form` on GitLab dry run (`18` unique fields, `0` `Unlabeled field`, `First Name: Mohana`, `Last Name: Srinivasan`). |
| **B2** | **CLOSED** | `worker.py` reconnects with bounded backoff on `psycopg.Error` / `RedisError` and reads `job_boards` + `NOTIFY jobmate_boards_sync`; `api.py` listens on `jobmate_ingest` (`013_workspace_integrations.sql`) to auto-score/route newly ingested jobs. |
| **B3** | **CLOSED** | `.search-field > input.search-input` padding specificity (`2.4rem`) and wider `.search-field` fixed icon overlap and placeholder clipping on `Matches` and `Applications` at `1280x800` and `375x812`. |
| **B4** | **CLOSED** | `GET /auth/login` redirects (`303`) to `/` (`200`); `ProfilePanel.jsx` validates empty résumé submits with an in-page `[role=alert]`. |
| **B5** | **CLOSED** | `resume.py` extracts `name` and `experience_years` candidates and merges wrapped PDF continuation lines while keeping separate bullets/sections distinct (`test_extracts_name_years_and_merges_wrapped_lines` passing). |
| **B6** | **CLOSED** | Single shell-level `EventSource` (`WorkspaceEventsContext` in `lib/client.js`), `CapacityLimiter(32)`, scoped `NOTIFY` payloads (`workspace_events.py`), and stabilized `useLiveResource` deps eliminated `Dry runs` polling bursts and navigation `net::ERR_ABORTED` errors. |
| **B7** | **CLOSED** | Rebuilt `api`, `worker`, and `dry-run` Docker images cleanly; `migrate` applied `013_workspace_integrations.sql`; all 6 services up/healthy. |
| **F1** | **CLOSED** | Added `routing_routes.py` (`/api/route-evidence`, `/api/routes/budgets`) and `RouteEvidence.jsx` in `Matches` to manage verified referrers, recruiters, and portals with live route refresh. |
| **F2** | **CLOSED** | Added `GET /api/integrations` (`integrations_routes.py`) and `IntegrationsPanel.jsx` showing real ingestion, dry-run queue, Google OAuth, and extension status. |
| **F3** | **CLOSED** | Added `outreach_drafts` table, `outreach_routes.py` (`/api/outreach`), `OutreachPanel.jsx`, and `Prepare outreach draft` on `ApplicationDetail.jsx` (`POST 201` + `DELETE 204` verified in browser). |
| **F4** | **CLOSED** | `JobReview.jsx` auto-loads saved reviews on expand and clearly labels rules + evidence check (`POST /api/job-reviews/{id} -> 200` verified in browser). |
| **F5** | **CLOSED** | Added `job_boards` table, `boards_routes.py` (`/api/boards`, `/api/boards/{id}/sync`, `/api/boards/sync`), and `JobBoardsPanel.jsx` (`GET /api/boards -> 200`, `POST /api/boards/4/sync -> 200` verified in browser). |
| **F6** | **CLOSED** | `dry_run_forms.py` falls back to guarded read-only Playwright inspection for JS-rendered ATS pages and renders clearer field-status preview artifacts (`v=3` artifacts verified `200`). |
| **D1** | **LISTED** | Legacy root Node.js v0.6.0 prototype and archives kept untouched per Phase 2 instructions and listed in Section 6 below. |
| **D2** | **CLOSED** | Root `README.md` rewritten for the Docker Compose stack (setup, architecture, env vars, how to add a feature, checks). |
| **D3** | **CLOSED** | `POST /api/routes/rebuild` wired to `Refresh routes` in `MatchesPanel.jsx` (`POST 200` verified in browser). |
| **D4** | **CLOSED** | Reorganized `apps/web/app/` into `styles/`, `lib/`, `components/`, `features/`; removed 21 orphaned flat files; unified tokens between `apps/web` and `auth_ui`. |
| **D5** | **CLOSED** | Moved `repr=False` out of `Annotated` in `apps/api/jobmate/models.py`; `api-1` logs show zero `UnsupportedFieldAttributeWarning`. |
| **V1** | **CLOSED** | Added Auto/Light/Dark theme tokens (`tokens.css`) and persistent toggle on `/` and `/workspace/`, verified in browser. |
| **V2** | **CLOSED** | Sidebar email `mohandevopssme@gmail.com` fits on a single line at `1280x800`. |
| **V3** | **CLOSED** | `Matches` header actions (`Rebuild matches`, `Refresh routes`) and filter bar (`Target role`, `Search`) sit cleanly on single rows at `1280x800`. |
| **V4** | **CLOSED** | `Settings` `Match thresholds` inputs align horizontally (`yDiff = 0`) and `<legend>` badges sit cleanly on borders. |
| **V5** | **CLOSED** | `Quick settings` `Workspace tour` renders immediately at the top of the drawer in viewport without scrolling. |
| **V6** | **CLOSED** | Clicking a `Summary` `Latest active listings` row navigates to `Matches` pre-filtered to that listing. |

---

## 6. Untouched Legacy / Dead Code Inventory (Not Orphaned by These Changes)

Per Phase 2 guidelines, the following pre-existing root-level files belong to the earlier standalone Node.js v0.6.0 prototype or historical archives and were left untouched for your review:
- Legacy Node.js app: `package.json`, `server.mjs`, `account.mjs`, `applications.mjs`, `automation.mjs`, `gmail.mjs`, `inbox.mjs`, `public/*`, `test/*`
- Historical bundles/archives/docs: `Career-Ops*.zip`, `MOJOMO*.zip`, `Jobmate-*.bundle` (21 files), `Otto-Career-Ops-Feature-Audit.md`, `Otto-Client-Code-Evidence.md`, `phase-a/*`

