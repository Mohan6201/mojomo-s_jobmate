# Jobmate Slice 1 profile API

This milestone implements owner enrollment, résumé upload, fact review, versioned profiles and preferences. It runs beside the v0.6.0 prototype. The local API is bound to Windows loopback and exposes interactive API controls at http://127.0.0.1:18080/docs. Set `JOBMATE_API_PORT` in `.env` to override the host port. Leave `JOBMATE_ORIGIN` blank for a loopback origin derived from that port. The production dashboard is a later Slice 1 milestone.

## Start from Windows Command Prompt

Run these from the Jobmate repository. Create `.env` from the example once. Set `JOBMATE_DB_PASSWORD` to a unique random value in the editor before saving.

```cmd
copy .env.example .env
notepad .env
docker compose up -d --build --wait
docker compose exec api python -m jobmate.cli setup-token owner@example.com
curl.exe -fsS http://127.0.0.1:18080/healthz
start http://127.0.0.1:18080/
```

Substitute your email. The setup command prints a one-time code valid for 15 minutes. Keep it private. Open Jobmate, choose **Create owner account**, and enter the same email, code and a password of 12 to 256 characters. Jobmate signs you in on successful creation. The CLI `enroll` alternative reads the password without echo and reports password length and confirmation errors separately. For automation, send the configured `Origin` on mutations and keep your session cookie private.

### Enable Google sign-in

Create a Google Auth Platform **Web application** OAuth client. Add `http://127.0.0.1:18080/api/auth/google/callback` under **Authorized redirect URIs**. In testing mode, add your owner Google account to the test users. Configure these values in the local `.env` and rebuild the API. Keep the client secret out of chat and source control.

```dotenv
JOBMATE_GOOGLE_CLIENT_ID=
JOBMATE_GOOGLE_CLIENT_SECRET=
JOBMATE_GOOGLE_OWNER_EMAIL=owner@gmail.com
```

```cmd
docker --context desktop-linux compose --profile ingestion up -d --build --wait api
start http://127.0.0.1:18080/
```

With an empty owner table, the configured, verified Google account can create the owner. With a password owner, use the same email in Google configuration, sign in with the password, then choose **Connect Google** within five minutes. Afterwards either verified sign-in method works. Jobmate uses Google’s stable account subject for repeat sign-in. Public self-registration is closed.

The OAuth flow uses expiring state, PKCE, a browser-bound cookie and signature, issuer, audience, nonce and verified-email checks. Sessions are revocable and store only token digests. Passwords use salted scrypt. Older hashes upgrade on successful password sign-in. The owner creation code is stored as a digest and can only be consumed once for its assigned email.

For an HTTPS deployment, set `JOBMATE_ORIGIN` to the exact HTTPS site origin, configure the corresponding HTTPS redirect URI and terminate TLS at the reverse proxy. The API uses Secure cookies, HSTS and disables Swagger on HTTPS. Keep the API’s direct container port private and configure the reverse proxy to omit query strings from access logs on the OAuth callback. The built-in API access log is disabled.

1. Call `POST /api/resumes` with a PDF, DOCX or UTF-8 TXT file up to 5 MiB. The response contains the upload ID and candidate facts with line numbers and excerpts. Source files are discarded after extraction. Candidate facts and excerpts persist in PostgreSQL.
2. Review every candidate. Call `PUT /api/profile` with the upload ID and the IDs of only the facts you approve. You can supply confirmed manual facts too. Manually confirm contact details or a name the parser omitted.
3. Read the current snapshot using `GET /api/profile`. When replacing it, pass its current `revision` as `expected_revision`, then provide the complete intended fact set. A stale editor receives HTTP 409.
4. Read defaults via `GET /api/preferences`. Submit preferences with `PUT /api/preferences`. The settings include target roles, locations, remote/hybrid/onsite, annual salary with currency, notice days, country-specific work authorization, allowed channels, daily caps, approval mode and minimum match score. Approval defaults to on and channels default to disabled.

An initial approval payload for the first profile revision can look like this. Use the actual upload and candidate IDs returned by the API.

```json
{
  "expected_revision": null,
  "resume_id": "00000000-0000-0000-0000-000000000000",
  "approved_candidate_ids": [1, 3],
  "manual_facts": [{"kind": "name", "value": "A. Candidate"}]
}
```

The parser uses explicit section headings and retains experience and education as evidence-backed statements for review. It handles text-based PDFs and the Word document body. Scanned PDFs require OCR elsewhere. Complex layouts, unsupported section headings and hyperlinks without visible URLs may need manual entry. The parser does not infer skills from project or experience text. Preference flags are stored here for later use by the routing and approval services.

## Checks

```cmd
set JOBMATE_DB_PASSWORD=compose-config-only
docker compose config --quiet
set JOBMATE_DB_PASSWORD=
docker compose ps
curl.exe -fsS http://127.0.0.1:18080/healthz
```

On a freshly enrolled disposable instance, set `JOBMATE_TEST_EMAIL` and `JOBMATE_TEST_PASSWORD` in your test shell and run `node apps\api\tests\profile-smoke.mjs`. This writes a synthetic résumé and preferences to the test database and checks the sign-in, origin protection, review, stale-write and read-back paths.

For the parser suite, point a local Python interpreter at the package and run the tests from the repository root.

```cmd
set PYTHONPATH=apps\api
python -B -m unittest discover -s apps\api\tests -v
set PYTHONPATH=
```

## Score the imported jobs

After approving your résumé facts, save target roles, locations and work modes. To include experience, add a manual fact with kind `experience_years` and your confirmed numeric value. Then use the signed-in Swagger UI at http://127.0.0.1:18080/docs.

1. Run `POST /api/matches/rebuild`. Use the returned `next_after_id` as `after_id` to continue when the response has another batch.
2. Run `GET /api/matches` to read scores, coverage, evidence and blockers. The response lists currently open jobs scored with your current profile revision and preferences. Run the rebuild after inputs change.

The six weights are local embedding 25, verified skills 25, title and seniority 15, experience 15, location and work mode 15, and salary 5. The hash-based local encoder measures lexical similarity. It keeps profile data inside Jobmate. Salary uses explicit annual amounts in matching currencies. Coverage reports how much of the score was supported by available data. A high score does not trigger an application.

### Application route recommendations

The scoring rebuild also persists route recommendations, returned in the `route` field of `GET /api/matches`. For existing scores, run `POST /api/routes/rebuild` to refresh decisions without rescoring. Continue with `next_after_id` for additional pages. An approved profile is required for either command.

Enable `channels.employer_ats` in preferences to receive direct recommendations. The response includes the chosen strategy, reason, match and coverage thresholds, age and timestamp semantics, channel caps, approval preference and fallback where applicable. Caps are shown as a snapshot for the Asia/Kolkata calendar day. When a count changes, use the route rebuild for current recommendations. Referral, recruiter and portal routes require separately verified evidence. Contact discovery and outbound actions are separate milestones.

### Read-only application dry runs

```cmd
docker --context desktop-linux compose --profile ingestion --profile application-preview up -d --build --wait api dry-run
```

Use `POST /api/matches/rebuild` with your signed-in, approved profile. Choose a job with a current `DIRECT_ATS` route and call `POST /api/dry-runs?job_id=<job_id>`. Read `GET /api/dry-runs/{run_id}` until it needs approval or reports a review limitation. It provides a tailored draft assembled from the approved facts, a field inventory, and offline screenshot links. For a clearly labeled total-experience numeric field, Jobmate can round an approved figure down to a compatible increment and records the exact value in the proposal metadata. Unclear questions and incompatible ranges need manual answers. The review endpoint accepts the current version and any explicit corrections. Approval records a draft review.

The worker uses LangGraph for draft, inspection and preview. It reads an allowlisted public employer page and extracts a unique static application form. Playwright renders a locally constructed preview with networking and JavaScript disabled. No profile data is passed to the employer. Forms that need scripts, authentication or manual upload use an employer-site handoff. The two screenshots show the field inventory and offline preview. They do not depict a filled live ATS page. Real submission and confirmation are separate milestones.

### Track confirmed submissions

`POST /api/applications` records a saved role or an application with an employer receipt. Use `job_id` for an imported listing. For a posting outside Jobmate, send `company`, `title`, and `posting_url`. To mark it applied, include `receipt` with `reference`, `source` (`confirmation_page` or `confirmation_email`), `excerpt` containing the employer's acknowledgment, and either `submitted_on` or a timezone-aware `submitted_at`. The receipt is manually supplied and can be recorded once per employer and title. A recorded submission blocks duplicate routing and dry-run queueing for the same normalized employer and title.

`GET /api/applications` lists applications and `GET /api/applications/{application_id}` includes their history. Use `PATCH /api/applications/{application_id}/status` with the current `revision` for later updates such as interview, offer, or rejection. The API requires an employer receipt to mark an application applied. It does not send a submission or read the applicant's email.
