# MOJOMO'S Jobmate

MOJOMO'S Jobmate is a self-hosted job-search workspace powered by **FastAPI**, **Next.js (static export)**, **PostgreSQL + pgvector**, **Redis**, and **Playwright**. It ingests public employer job boards (Greenhouse, Lever, Ashby), scores opportunities against your approved résumé profile, recommends application routes, runs read-only form dry runs, manages grounded outreach drafts, and tracks confirmed applications in real time over Server-Sent Events (SSE).

---

## Setup (Docker Compose)

### Prerequisites
- Docker Desktop / Docker Engine with Compose v2

### 1. Configure environment
```bash
cp .env.example .env
```
Edit `.env` and set a strong `JOBMATE_DB_PASSWORD` (required). See [Environment Variables](#environment-variables) for optional settings.

### 2. Build and start all services
```bash
docker compose --profile ingestion --profile application-preview up -d --build --wait
```
- Default profile starts `postgres`, `migrate`, and `api` (`http://127.0.0.1:18080`).
- `--profile ingestion` adds `redis` and `worker` (board polling).
- `--profile application-preview` adds `dry-run` (LangGraph + Playwright form inspection).

### 3. Enroll the owner account (first-time setup)
```bash
docker compose exec api python -m jobmate.cli setup-token you@example.com
```
Open `http://127.0.0.1:18080/`, click **Create owner account**, enter the same email, one-time setup code, and a password (12–256 characters), then open `/workspace/`.

---

## Architecture

```text
Employer ATS APIs (Greenhouse / Lever / Ashby)
        │
        ▼
  [worker] ──► [redis] (schedule)
        │
        ▼ (NOTIFY jobmate_ingest / jobmate_workspace)
  [postgres + pgvector] ◄── [migrate] (infra/migrations/001..013)
        ▲          ▲
        │          └──────── [dry-run] (LangGraph + Playwright)
        ▼
  [api] (FastAPI :8000 -> 127.0.0.1:18080)
   ├── /                   Auth & Account UI (apps/api/jobmate/auth_ui)
   ├── /workspace/         Next.js 16 static export (apps/web)
   ├── /api/*              REST endpoints & SSE (/api/workspace/events)
   └── /docs               Swagger UI (local HTTP only)
```

### Repository Structure
| Path | Purpose |
|---|---|
| `apps/api/jobmate/` | FastAPI app (`api.py`), auth (`auth.py`, `auth_routes.py`, `google_oidc.py`), structured profile/documents/network (`profile_routes.py`, `documents_routes.py`, `network_routes.py`, `resume_routes.py`), scoring (`scoring.py`, `matches.py`, `locations.py`, `roles.py`), routing (`routing.py`, `routes_store.py`, `routing_routes.py`), dry runs (`dry_run_plan.py`, `dry_run_routes.py`), tracker (`tracking.py`, `tracker_routes.py`), boards (`boards_routes.py`), outreach (`outreach_routes.py`), integrations (`integrations_routes.py`), SSE (`workspace_events.py`), and résumé parser (`resume.py`). |
| `apps/web/app/` | Next.js 16 + React 19 UI organized into `styles/` (`tokens.css`, `workspace.css`), `lib/` (`client.js`, `calendar.js`, `posting-handoff.js`, `profile-skills.js`), `components/` (`workspace-ui.jsx`, `workspace-icon.jsx`, `preview-control.jsx`, `quick-settings.jsx`), and `features/` (`summary`, `matches`, `dry-runs`, `applications`, `profile`, `settings`). |
| `apps/worker/jobmate_worker/` | Background ATS board ingestion (`worker.py`, `sources.py`) and LangGraph + Playwright dry-run worker (`dry_run_worker.py`, `dry_run_forms.py`). |
| `apps/extension/` | Chrome MV3 Companion extension (`manifest.json`, `popup.ts`, `fill.ts`, `confirmation.ts`, `posting.ts`) for posting handoffs and reviewed autofill. |
| `infra/migrations/` | Idempotent PostgreSQL migrations (`001` through `014`). |
| `infra/ec2/` & `infra/monitoring/` | Optional Caddy TLS overlay and Prometheus + Grafana (`:13000`) monitoring stack. |

---

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `JOBMATE_DB_PASSWORD` | Yes | — | PostgreSQL password for user `jobmate` |
| `JOBMATE_API_PORT` | No | `18080` | Host loopback port mapped to API `:8000` |
| `JOBMATE_ORIGIN` | No | `http://127.0.0.1:${JOBMATE_API_PORT}` | Public origin for CSRF/origin checks and OAuth redirects |
| `JOBMATE_INGESTION_CONTACT` | No | `""` | Optional public ASCII contact included in worker `User-Agent` |
| `JOBMATE_HTTPS_PROXY` | No | `""` | Optional fixed outbound HTTPS proxy for `worker` |
| `JOBMATE_GOOGLE_CLIENT_ID` | No | `""` | Google OAuth Web Client ID |
| `JOBMATE_GOOGLE_CLIENT_SECRET` | No | `""` | Google OAuth Web Client Secret |
| `JOBMATE_GOOGLE_OWNER_EMAIL` | No | `""` | Authorized Google account email (all 3 Google vars must be set together) |
| `JOBMATE_GRAFANA_PASSWORD` | Monitoring only | — | Grafana admin password (`infra/monitoring/compose.yaml`) |
| `JOBMATE_DOMAIN` | EC2 only | — | Public HTTPS domain (`infra/ec2/compose.yaml`) |

---

## How to Add a Feature

1. **Database migration:** Create the next numbered SQL file in `infra/migrations/` (e.g. `014_feature_name.sql`). Add a `NOTIFY jobmate_workspace` trigger using `notify_workspace_change()` if UI views should refresh live.
2. **Backend models & router:**
   - Add Pydantic request/response models (inheriting from `StrictModel`) in `apps/api/jobmate/models.py` or your router module. Avoid putting `repr=False` inside `Annotated[..., Field(...)]`.
   - Create `apps/api/jobmate/<feature>_routes.py` with `Owner = Annotated[int, Depends(require_owner)]` and `MUTATION = [Depends(require_same_origin)]` on all mutating endpoints.
   - Register the router in `apps/api/jobmate/api.py`.
3. **Frontend feature module:**
   - Add UI under `apps/web/app/features/<feature>/` using shared primitives from `components/workspace-ui.jsx` and semantic CSS tokens from `styles/tokens.css` (do not hardcode hex colors; respect light/dark mode and strict CSP `style-src 'self'`).
   - Load data via `useLiveResource(path, { scopes: ['<table_name>'] })` from `lib/client.js` so SSE updates refresh automatically.
4. **Tests & Verification:**
   - Add unit tests under `apps/api/tests/` or `apps/worker/tests/`.
   - Run unit tests and rebuild with `docker compose --profile ingestion --profile application-preview up -d --build --wait`.
   - Verify health (`GET /healthz`), API responses, and desktop/mobile UI rendering in both light and dark themes.

---

## Running Checks

```bash
# API unit tests
PYTHONPATH=apps/api python3 -B -m unittest discover -s apps/api/tests -v

# Worker unit tests (inside dry-run container with bs4/playwright)
docker compose exec dry-run env PYTHONPATH=/app python -B -m unittest discover -s /app/tests -v

# Health check
curl -fsS http://127.0.0.1:18080/healthz
```

> **Note on legacy files:** Root-level `server.mjs`, `package.json`, `public/`, `*.mjs`, `test/`, `phase-a/`, `.zip`, and `.bundle` artifacts belong to the earlier standalone Node.js v0.6.0 prototype and are documented in `AUDIT.md`.
