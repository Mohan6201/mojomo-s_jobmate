# MOJOMO's Jobmate architecture

**Phase A decision record · 2 December 2026 · Proposed · No deployment or provider mutations performed**

## Starting point

The workspace at `D:\Projects\Career-Ops` contains **MOJOMO's Jobmate v0.6.0**, a single-user Node 20 app with a static browser UI. `server.mjs` binds to loopback. `account.mjs` implements local password authentication. `public/app.mjs` stores profiles and tracked jobs in browser storage. `automation.mjs` runs an in-process timer and stores worker state in a local file. `applications.mjs`, `gmail.mjs` and `inbox.mjs` cover one credentialed Greenhouse submission path, Gmail, and a receiving mailbox. Existing tests exercise those contracts with fixtures. The production services and extension are still planned. The existing Git repository has an unborn `main` branch and no remote. The project directory retains its earlier Career-Ops name. The prototype suite passed with `node --test` (16 passed, 0 failed), using local and fixture-backed contracts.

Keep the v0.6.0 prototype intact. Reuse the behavior of provider normalizers, explicit consent, uncertain-submission handling, and the local audit as reference. Build the production implementation alongside it. Import only user-approved profile and tracker data through validated records. Legacy manual claims without a receipt remain imported history and never become verified Applied events.

## Target layout and deployment boundary

| Path | Responsibility |
| --- | --- |
| `apps/api` | FastAPI sessions, uploads, profiles, job and approval APIs, extension pairing, evidence-gated tracker, delete-my-data and SSE. |
| `apps/web` | Next.js 15, Tailwind and shadcn/ui with Jobmate’s own visual identity. Profile, discovery, match evidence, route, approvals, activity, morning summary and settings. |
| `apps/extension` | TypeScript MV3. User gesture to save a job or review proposed answers. Narrow origin grants and short-lived pairing scoped to the signed-in user. Portal sessions stay in Chrome. |
| `apps/worker` | Redis scheduling and delivery, source adapters, PDF parsing and rendering, LangGraph, Playwright, and notices. Separate queue names and worker concurrency for ingestion, matching and application processing. |
| `packages/shared` | Versioned API schemas, enum definitions and generated TypeScript types. Business rules stay in their owning service. |
| `infra` | Docker Compose, TLS reverse proxy, migrations, healthchecks, Prometheus, Grafana, OpenTelemetry Collector and manual EC2 runbook. |

One AWS EC2 host runs the API, web, workers, PostgreSQL with pgvector, Redis and monitoring with persistent volumes. Only HTTPS is public, with HTTP restricted to certificate issuance and redirects as needed. Use server-managed owner sessions with Secure, HttpOnly cookies, CSRF protection and explicit first-owner enrollment. Do not expose the prototype. Prefer Systems Manager for operator access. Redis, Postgres, worker control and telemetry endpoints stay private. Pin images and dependencies, use a one-shot migration service before API readiness, and run containers with minimum privileges. Store database and Redis volumes on encrypted EBS, take encrypted off-instance backups and rehearse restore. Store private artifacts in encrypted storage with account-scoped, expiring access. This is always-on while EC2 is healthy, with a single-host failure domain and a documented recovery procedure. AWS infrastructure, backups, storage and Claude usage need cost approval before provisioning. [AWS EBS snapshots](https://docs.aws.amazon.com/ebs/latest/userguide/ebs-snapshots.html)

The LLM interface exposes structured extraction, tailoring, and field classification. Claude is the primary provider, with Ollama as an explicitly enabled local fallback. All model names come from environment configuration. Embeddings use a separately configured embedding model via Ollama or a local encoder. Persist model/version and reindex before mixing embedding generations. API and worker startup fail clearly when mandatory configuration is missing. The model can propose text or classifications, never authorize an action or invent a profile fact. External page text is untrusted data.

```mermaid
flowchart LR
    S["Employer feeds and job sites"] --> W["Redis workers and LangGraph"]
    W --> D["PostgreSQL, pgvector and evidence"]
    D --> A["FastAPI and SSE"]
    A --> U["Dashboard and browser extension"]
    U --> A
    A --> W
    W --> S
```

The reverse edge from workers to employer sites includes permitted employer form visits. The extension alone may interact with a user-session channel where permission exists. The web app and extension read and write through FastAPI and receive job, approval and tracker events.

## Ingestion and source evidence

A scheduled Redis job leases one source and board at a time. Start with a versioned seed catalog containing publisher, board identifier, allowed hosts, regions, and policy review. The verification boards below are starting points for schema validation. India targeting starts with an approved Chennai/India catalog, including validating [ValGenesis's Chennai Lever board](https://jobs.lever.co/valgenesis?location=Chennai). Deeper US coverage is Slice 2. Every adapter emits a shared shape with source ID, employer/requisition identifiers, original and apply URLs, description, locations and remote eligibility, source timestamp and its meaning, first/last seen and status. Store each observation separately from the canonical job. Persist the source timestamp with an explicit kind such as first published, last published, or provider created. Carry the kind through sorting, freshness rules, and evidence reports.

| Source | Verdict and integration | Read-only probe or limitation |
| --- | --- | --- |
| Greenhouse | **Adopt.** Public Job Board GET. Use `first_published` for posted time, `updated_at` separately. Retain absolute employer link and board IDs. Writes need separately authorized means. | GitLab board returned **242** rows. First row included `first_published=2026-10-23T18:47:07-04:00`. [Docs](https://docs.greenhouse.io/job-board.html) · [Probe](https://boards-api.greenhouse.io/v1/boards/gitlab/jobs) |
| Lever | **Adopt.** Official public Postings API. Use observed `createdAt` as provider-created time if present, never as a confirmed publication event. Keep EU and US hosts distinct. | Palantir returned **2** rows in the limited probe. First row included `createdAt=1786469891368`. Field exists in this response and is absent from the README's field list. [Docs](https://github.com/lever/postings-api) · [Probe](https://api.lever.co/v0/postings/palantir?mode=json&limit=2) |
| Ashby | **Adopt.** Official public posting feed. Store `publishedAt` as last published and preserve `isListed`, workplace type and original apply link. | Linear returned **30** rows. A row carried `publishedAt=2021-04-27T20:13:45.158+00:00`, evidence that public visibility and recency are different. [Docs](https://developers.ashbyhq.com/docs/public-job-posting-api) · [Probe](https://api.ashbyhq.com/posting-api/job-board/linear) |
| SmartRecruiters | **Adopt later.** Public Posting API, with `releasedDate` and employer posting link. Validate a nonempty tenant and timestamp contract before enabling. | Sample tenants yielded zero rows in the queried responses. Docs establish the field, but this source is excluded from the three-source probe count. [Docs](https://developers.smartrecruiters.com/docs/endpoints) |
| Workable | **Wrap later.** Use an employer-authorized REST integration or an explicitly permitted employer-hosted feed. Workable's documented widget is a display mechanism. | A candidate public widget endpoint and slug did not return verified rows. Do not rely on that endpoint or claim broad public feed access. [REST access](https://help.workable.com/hc/en-us/articles/115012771647-Using-the-Workable-API-to-create-a-careers-page) · [Widget](https://help.workable.com/hc/en-us/articles/115012801727-How-to-embed-jobs-on-your-website-job-widget) |
| Workday, unfamiliar employer sites | **Wrap case by case.** Discover through a documented employer feed, allowed job structured data, or a supplied posting. Form dry runs require an approved origin and POST protections. | No universal provider feed, upload or application contract is assumed. |
| JobSpy public discovery | **Conditional wrap.** Implement a separate adapter boundary with a default-deny source registry. Only run an individual source where the access method and reuse are authorized. | LinkedIn, Naukri, Indeed and Google scraping are excluded from the Slice 1 production baseline unless the exact path is cleared. Reassess authorized APIs or data feeds independently. |
| Portal links | **User-supplied handoff.** Store user-entered URLs and open at the provider. Extension assists only on separately approved domains and actions. | A logged-in session, low cap or an opt-in does not establish platform permission. |

The probe table records prior external observations. This review reproduced the GitLab Greenhouse total and sample timestamps, confirmed Linear Ashby postings carry `publishedAt`, and opened the public Palantir Lever listing. The exact Ashby total and the Lever JSON timestamp are prior observations. Jobmate database verification is pending. Prefer the employer’s canonical posting for availability and the application URL. Compare first-seen times for the same requisition across sources before making a relative freshness claim. Microsoft documents LinkedIn API, XML and Job Wrapping as options without publishing a distribution in these sources. Naukri's recruiter guide describes direct posting and XML testing, and Info Edge describes its marketplace and recruiter tools. Neither source establishes a current volume split between direct posts and integrations. [LinkedIn posting overview](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/job-posting-overview?view=li-lts-2026-04) · [LinkedIn XML FAQ](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/xml-feeds-faq?view=li-lts-2026-04) · [Naukri recruiter guide](https://static.naukimg.com/rstatic/docs/QuickStartGuideforRecruiters.pdf) · [Info Edge presentation](https://www.infoedge.in/pdfs/corporatePresentations_pdfs/info-edge-aug21.pdf#page=25)

Normalize tracking parameters without dropping meaningful query parameters. Resolve destinations through a bounded HTTPS redirect chain and recheck the host and its resolved addresses on each hop. Treat employer + requisition or source + source ID as strong identity. Use company + normalized title hash as a candidate grouping key, then separate different location, level or requisition. Use stronger canonical identity for deduplication and enforce a separate per-user company-and-role guard across channels. Hold distinct requisitions with the same normalized title for review when the guard cannot establish that they represent different roles. Leave unknown posted dates null and hold such jobs from recency-dependent automation. Expire on explicit closure or disappearance from repeated successful complete snapshots. A timeout, 429 or incomplete snapshot cannot expire jobs. Track success, failure, lag, new/deduped counts and missing timestamps by source. Honor Retry-After, apply bounded backoff with ordinary retry jitter, and stop on persistent access denial. An env-configured proxy is only for approved fixed egress, never rotation or bypass. Follow robots directives and confirm permission separately. [RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html)

## Candidate repository verdicts

The table retains the prior discovery snapshot. Default-branch committer timestamps are UTC dates. This review rechecked available repository pages and sampled issue and commit pages. Full metadata could not be refreshed through the GitHub API. Browser-use displayed 181 issues on the commit view compared with the prior issue count below. This review could not reopen Job-pilot or job-apply-skill, which remain excluded. Refresh the README, license, HEAD and open issues before pinning RenderCV or JobSpy. [browser-use commit history](https://github.com/browser-use/browser-use/commits) · [JobSpy Google Jobs issue](https://github.com/speedyapply/JobSpy/issues/284) Open counts are GitHub issue search results excluding pull requests where available. Repository links lead to the README and license navigation. License files were checked via the GitHub license endpoint and the upstream license text for mixed or unclassified results. Take a new snapshot and pin a reviewed commit before introducing a dependency.

| Repository | License, last commit, open issue evidence | Verdict and placement |
| --- | --- | --- |
| [speedyapply/JobSpy](https://github.com/speedyapply/JobSpy) | MIT · 2026-11-20 `c1be997b6` · 21 open, [Google default-selection documentation #474](https://github.com/speedyapply/JobSpy/issues/474). | **Conditional wrap.** Many discovery backends including the requested sites. Pin behind `apps/worker/ingestion/jobspy` with an explicit authorized source allowlist and no credentials or proxies for bypass. |
| [vineetvedant/job-apply-skill-](https://github.com/vineetvedant/job-apply-skill-) | MIT · 2026-10-29 `9cab756da` · 0 open. README describes LinkedIn Easy Apply, referrals and outreach, and a separate Naukri agent. | **Reject.** Its anti-ban design conflicts with product constraints. The requested inbox-mode behavior was not verified by running the project. No code or browser session handling imported. |
| [feder-cr/Jobs_Applier_AI_Agent](https://github.com/feder-cr/Jobs_Applier_AI_Agent) (AIHawk alias redirects here) | MIT · 2026-11-24 `3cccf37c1` · 1 open, [Windows browser launch #1573](https://github.com/feder-cr/Jobs_Applier_AI_Agent/issues/1573). | **Study-only.** Compare résumé-to-search onboarding and local UX. No dependency on the upstream application bot. |
| [Skyvern-AI/skyvern](https://github.com/Skyvern-AI/skyvern) | AGPL-3.0 · 2026-12-02 `d93e83823` · 57 open, [parser edge case #9608](https://github.com/Skyvern-AI/skyvern/issues/9608). | **Study-only.** Review form workflow and replay UX. Another browser stack and copyleft obligations need separate review. |
| [browser-use/browser-use](https://github.com/browser-use/browser-use) | MIT · 2026-11-30 `211fd14d6` · 176 open, [headless configuration #6562](https://github.com/browser-use/browser-use/issues/6562). | **Study-only.** Current README describes arbitrary Python and raw CDP access. Do not grant those privileges in the application worker. Reconsider only a bounded, isolated interface. |
| [Rohit-Singh-1991/Job-pilot](https://github.com/Rohit-Singh-1991/Job-pilot) | Public GitHub origin/API returned Not Found. README, license, commit and issues unverified. | **Reject pending verification.** Implement guided, evidence-based statuses independently. |
| [kalil0321/ats-scrapers (Jobhive/Stapply)](https://github.com/kalil0321/ats-scrapers) | MIT code · 2026-12-01 `9672b1ca5` · 13 open, [dataset reuse and freshness #455](https://github.com/kalil0321/ats-scrapers/issues/455). | **Study-only.** Current multi-ATS schema and board catalog reference. Verify any suggested board at the publisher. No hosted-data dependency or assumption its data shares the code license. |
| [adgramigna/job-board-scraper (Levergreen)](https://github.com/adgramigna/job-board-scraper) | MIT · 2025-11-27 `c40daade3` · 0 open. README describes daily Scrapy jobs for Lever and Greenhouse. | **Study-only.** Useful normalization reference, with a year-old commit snapshot and an older HTML pipeline. |
| [ctriolab/ats-jobs](https://github.com/ctriolab/ats-jobs) | MIT · 2026-10-04 `0bdb952e2` · 0 open. README exposes a normalized JSON/CSV shape. | **Study-only.** A schema and contract-test reference. Native Python adapters avoid maintaining a Node subprocess. |
| [rendercv/rendercv](https://github.com/rendercv/rendercv) | MIT · 2026-03-25 `1d4b87bc4` · 56 open, [phone parsing #816](https://github.com/rendercv/rendercv/issues/816). | **Wrap.** Use a pinned renderer in `apps/worker/resume/render` after a provenance check. The approved structured profile remains canonical and mandatory. |
| [srbhr/Resume-Matcher](https://github.com/srbhr/Resume-Matcher) | Apache-2.0 · 2026-11-16 `959e4587d` · 23 open, [empty model response #1097](https://github.com/srbhr/Resume-Matcher/issues/1097). | **Study-only.** Compare grounded edits and preview patterns. Keep our profile provenance, scoring and model contracts. |
| [Wikidata-Toolkit/Wikidata-Toolkit](https://github.com/Wikidata-Toolkit/Wikidata-Toolkit) | Apache-2.0 · 2026-10-24 `20fbf9998` · 48 open, [HTTP 429 handling #1004](https://github.com/Wikidata-Toolkit/Wikidata-Toolkit/issues/1004). | **Study-only.** Public company entity and alias lookup for contact discovery. Java runtime and incomplete recruiter coverage make it unsuitable as a contact finder. |
| [peopledatalabs/peopledatalabs-python](https://github.com/peopledatalabs/peopledatalabs-python) | MIT SDK · 2026-04-21 `ce524243e` · 2 open, [typing support #256](https://github.com/peopledatalabs/peopledatalabs-python/issues/256). | **Study-only.** Official person and company search client. An open-source SDK does not grant data rights. No data access without separate checks for permitted use, provenance, privacy and cost. |
| [mautic/mautic](https://github.com/mautic/mautic) | GPL v3 or later per [license](https://github.com/mautic/mautic/blob/7.x/LICENSE.txt) · 2026-12-01 `b9361e058` · 142 open, [retry queue fan-out #18458](https://github.com/mautic/mautic/issues/18458). | **Study-only.** Template, reply and suppression concepts for one-to-one outreach; the bulk marketing runtime is a poor fit. |
| [bitwarden/clients](https://github.com/bitwarden/clients) | GPL-3.0 by default and Bitwarden License 1.0 for designated code per [license](https://github.com/bitwarden/clients/blob/main/LICENSE.txt) · 2026-12-02 `c707822c4` · 843 open, [extension storage churn #25175](https://github.com/bitwarden/clients/issues/25175). | **Study-only.** Reference for field collection and extension isolation. Use our own TypeScript field mapper and narrow permissions. |

API adapters are first-party Jobmate code at `apps/worker/ingestion/sources/{greenhouse,lever,ashby}`. The two planned dependency boundaries are RenderCV and the conditional JobSpy wrapper above. No external browser-agent repo is required. Use an internal LangGraph field-mapping node, backed by the shared LLM provider, as the constrained fallback for unfamiliar forms. It reads a sanitized field schema and can propose only field classifications and approved profile references. This component cannot call the browser directly. Playwright owns browser actions under an explicit action policy. This preserves the requested LLM fallback without importing a browser agent that can execute arbitrary actions outside the approval gate.

## Match, route, and approval

**Profile.** Upload PDF/DOCX into short-lived private storage and parse into candidate facts with source spans, known values and a review state. Version approved facts, résumé, skills, history, education, links and location/work authorization. Record role, location country and work mode, salary floor and currency, notice period, channels, daily caps and approval mode. Sensitive legal, work authorization and salary-history answers always require explicit confirmed facts and per-form review where appropriate. No profile fact is inferred as true. Pending import and rendered résumé drafts cannot change approved facts.

**Match.** Start with six components weighted 25% embedding similarity, 25% verified skill overlap, 15% title and seniority, 15% experience, 15% location/remote eligibility, and 5% salary. Store each component's raw value, weight, evidence, confidence and version. Unknown components are marked unknown. For ranking, compute a comparable score over observed weight only and display coverage alongside it. Auto eligibility requires a high enough score, configured minimum evidence coverage, and verified required constraints. Hard exclusions include explicit work-authorization conflicts, disallowed locations, and known minimum-salary conflicts. Similarity is never evidence of an unlisted skill. Do not credit, tailor or fill skills absent from the verified profile.

**Decision.** For each eligible job, persist a deterministic decision and reason by strategy version and profile revision.

| Strategy | Selection logic |
| --- | --- |
| `SKIP` | Closed, conflicting eligibility, below threshold, blocked employer, or already applied to the same canonical role. Record the reason. |
| `REFERRAL_FIRST` | Role has enough remaining time and a credible, reachable referral contact; user has enabled an approved outreach channel and has budget. |
| `EMAIL_RECRUITER` | No credible referrer, but a verified relevant recruiter and an eligible, enabled email route exist. |
| `DIRECT_ATS` | Verified employer apply URL and supported form. Use direct route for time-sensitive roles or when referral evidence is weak. Unknown fields require approval. |
| `PORTAL_APPLY` | Only a portal route is available. Default to a user handoff in Slice 1. Extension capabilities remain locked unless the site and exact action are authorized. |

Persist input flags, effective caps, posting age and timestamp semantics, selected channel and fallback, strategy revision and a short explanation. Explain score and route separately. Insufficient evidence or exhausted budgets produce review, deferred or manual states. A verified direct link may serve as fallback after a recorded referral wait, with duplicate prevention. Do not pretend a future contact connector exists in Slice 1.

**Apply.** LangGraph checkpoints run ID, step, profile revision and a stable attempt key in Postgres. Sequence: queue → truthful tailor → load employer → classify and preview → fill authorized fields → immutable approval snapshot → revalidate page/answers/eligibility → submit when permitted → confirm → record. Each transition stores timestamp and sanitized DOM and screenshot references, with entered values and sensitive regions redacted where possible. Raw sensitive artifacts require explicit need, encryption and short retention. DOM text is never instruction input to browser tools. Block unknown login, CAPTCHA, unexpected navigation, consent or ambiguous fields and surface them in the review queue. The extension shows answers before insertion and has no automatic submit option. Employer form submission runs only when enabled per authorized channel and score threshold, with approval on by default. An approval is invalidated if form, approved answers, destination, résumé, or source facts change.

**Evidence and delivery.** Use Postgres as durable truth for profile revisions, normalized jobs and source observations, matches, decisions, apply runs, approval revisions, evidence, daily ledgers and an event outbox. Redis can redeliver. Unique keys and transactions prevent replay becoming a second application, and an interrupted submit moves to verification instead of automatic retry. Tracker supports Saved, Queued, Needs approval, Applied, Referral requested, Replied, Interview, Offer, Rejected and Failed. Enter Applied only through a database transaction linking a recognized confirmation page or verified employer email to this user, attempt and job. Manual claims without evidence enter verification. Show the posting link and evidence timestamp. Extension can record candidate confirmation evidence on permitted origins. Inbox parsing is later.

**Scheduler and stop.** Workers lease runs, heartbeat, and use timeouts. Use a Postgres outbox with Redis pub/sub as SSE wakeup. Resume in the dashboard by event ID and reconcile from Postgres after reconnect. Owner timezone determines daily budget and morning digest, defaulting to Asia/Kolkata for this deployment. Generate the morning summary in Slice 1 from actual events. External email delivery waits for channel setup. Set kill state durably, broadcast it, poll at most every 15 seconds, recheck immediately before outbound effects, and cancel disposable contexts. A submission already accepted by a remote provider cannot be recalled. Extension must obtain a fresh authorization with a short expiry before app-controlled actions and fail closed when offline. Daily ledgers enforce per-channel maximums atomically, with proposed portal ceilings 10 applications and 5 messages per local day only where permitted. No autonomous submissions on portal channels.

## Channel risk and operational rules

These are engineering release gates, not legal determinations. Check terms against the exact domain, jurisdiction and intended actions before enabling each channel.

| Channel | Risk | Release rule |
| --- | --- | --- |
| Employer ATS public feeds | Lower for published reads within permitted use. Higher for form writes, data reuse and employer-specific conditions. | Official GETs, honest identity and limits. Submit via a documented or expressly authorized path only. No raw candidate artifacts in infrastructure logs. |
| Workday, Workable and custom employer forms | Variable employer terms, login, consent and accidental submission. | Permit only registered origin and action pairs. Default to preview/manual. Browser handoff for challenges, no evasion or account creation. |
| LinkedIn | High account restriction and terms risk. LinkedIn explicitly prohibits many automated actions and extensions. | Manual open/link-out and off-platform drafts. No scraping, automated account actions or extension insertion on LinkedIn without express authorization. [LinkedIn User Agreement](https://www.linkedin.com/legal/user-agreement) · [Prohibited software](https://www.linkedin.com/help/linkedin/answer/a1341387) |
| Naukri | High account and permission risk. Recruiter docs cover posting, and current job-seeker automation terms were not retrievable in this review. | Manual application path until exact permission is confirmed. Never send portal session material to the server. [Recruiter guide](https://static.naukimg.com/rstatic/docs/QuickStartGuideforRecruiters.pdf) |
| Internshala | Same verification gate, with channel support deferred. Official public guidance describes employer review and listing. | Manual handoff until a permitted path is documented. [Internshala publisher guidance](https://internshala.com/blog/8-things-to-take-care-of-while-applying-to-internships-and-jobs-on-internshala/) |
| Indeed and Google | Indeed restricts unauthorized automation. Google restricts automated access against machine-readable instructions. | Use approved feed/API or omit. JobSpy is no substitute for permission. [Indeed terms](https://www.indeed.com/legal?hl=en_US) · [Google terms](https://policies.google.com/terms?hl=en-IN) |
| Gmail and recruiter email | Scope consent, delivery, private recipient data and possible anti-spam obligations. | Personal one-to-one notices with truthful identity, review of each new recipient and any suggested address, suppression on objection, replies stop follow-ups. Assess applicable law by message purpose and jurisdiction; US CAN-SPAM guidance applies to commercial messages. [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [FTC guide](https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business) |
| Contact lookup, Google/Outlook Calendar | Profile or meeting details may be sensitive and use may be subject to privacy law. | Public or user-authorized sources, record provenance, clear consent and conservative linking, read-only minimal calendar scope when approved. [India DPDP framework](https://www.meity.gov.in/data-protection-framework) · [Google Calendar authorization](https://developers.google.com/workspace/calendar/api/auth) · [Microsoft Graph permissions](https://learn.microsoft.com/en-us/graph/permissions-reference) |

Cookies and passwords for LinkedIn/Naukri/Internshala never reach the server. Portal automation, if authorized in the future, remains opt-in per channel with visible account-risk notice and per-channel caps. Use bounded operational pacing without disguising automation. Secrets are environment or secret-manager supplied. OAuth refresh tokens are encrypted and least-privilege. Redact emails, profile fields and tokens from logs and traces. Deletion disables jobs, revokes grants where supported, deletes active DB and artifact records, and tracks deletion through backup expiration. Define artifact retention and deletion evidence before enabling real account connections.

## Build and verification sequence

After checkpoint approval, review the untracked files against the ignore rules and establish the prototype baseline in the existing local repository. Commit each numbered implementation step locally. To reproduce the prototype baseline in Windows Command Prompt, run:

```cmd
cd /d D:\Projects\Career-Ops
node --test
```

| Step | Slice | Exit evidence |
| --- | --- | --- |
| 1 | Profile, structured résumé parsing, schema, provenance and preferences | Migration, API validation and verified fact review. Include local sign-in and explicit owner enrollment. |
| 2 | Scheduled ATS ingestion, seed registry, normalization and dedupe | PostgreSQL counts from three providers, non-null date evidence per source, repeat-ingest dedupe and partial-failure checks. |
| 3 | Match | Scores, coverage and evidence for every stored job in the verified ingestion batch. |
| 4 | Decision | Persisted route and explanation for each job, including unknowns, caps and manual-only conditions. |
| 5 | Apply worker | Approved Greenhouse and Lever form dry runs using disposable data and an outbound submit block. Per-step screenshots with no real application sent. |
| 6 | Tracker | Evidence-gated transitions, uncertain-provider recovery and no duplicate submissions. |
| 7 | Dashboard and operations | Live SSE without reload, approval edits, mode settings, daily summary, kill switch and queue state. |
| 8 | Extension | User-triggered fill on permitted ATS, test confirmation on a controlled endpoint, no server-stored session cookies. |
| 9 | Production packaging and operator runbook | All Compose healthchecks, traces and Grafana panels, EC2 deployment capability, backup/restore exercise and nine-item acceptance report. AWS provisioning only after explicit cost approval. |
| 10 | Slice 2 after separate approval | Contacts and personalized outreach, reply detection, calendar import, Internshala policy review, broader US coverage and billing hooks. |

### Planned verification commands

These are **Windows Command Prompt** examples for the future implementation. Compose files, routes and module names in the examples are proposed and were not executed in Phase A.

```cmd
docker compose up -d --build --wait
docker compose ps
docker compose exec api python -m pytest
docker compose exec postgres psql -U jobmate -d jobmate -c "SELECT source, source_timestamp_kind, COUNT(*) FROM job_observations WHERE source_timestamp IS NOT NULL GROUP BY source, source_timestamp_kind;"
curl.exe -fsS http://localhost:8080/healthz
```

For eventual EC2 deployment from Windows, use AWS CLI and SSH or Systems Manager commands callable from `cmd.exe`. Host-side provisioning belongs in a tracked, reviewed runbook or script. Separate local Compose commands from any Linux host commands communicated over that connection.

| Acceptance criterion | Phase A evidence and Phase B gate |
| --- | --- |
| 1. Compose services healthy | **Not run.** No services built. Capture `docker compose ps` and the migration and readiness output. |
| 2. Real deduped jobs with dates from three sources | **Not run in Jobmate.** Require DB counts and repeat-run evidence. Report first-published, last-published and provider-created separately. Lever `createdAt` is a freshness hint. Keep missing publication times unknown. If Lever exposes only creation time on the selected boards, validate a nonempty SmartRecruiters feed with releasedDate and bring that adapter into Slice 1 for the publication-time gate. Record Lever coverage separately. |
| 3. Match and decision for every stored job | **Not run.** Query completeness and inspect per-component scores and deterministic reasons on the same real dataset. |
| 4. Real Greenhouse and Lever dry runs | **Not run.** Require two permitted forms, step screenshots, bounded test fields and no submit/PII transmission. |
| 5. Unknown fields, stop and caps | **Not run.** Show approval item and measured halt within 60 seconds, plus concurrent cap tests and fail-closed extension behavior. |
| 6. Live feed | **Not run.** Browser recording with SSE events and reconnect cursor, no manual refresh. |
| 7. Extension | **Not run.** Real permitted ATS fill without submission and controlled confirmation-page detection. |
| 8. Grafana | **Not run.** Screenshots and queried ingestion, matching and apply counters/latency, without PII labels. |
| 9. Applied requires evidence | **Not run.** Assert rejection of unverified and replayed confirmations, and inspect non-null linked evidence on all Applied rows. |

**STUB inventory:** none introduced in Phase A. The paths, diagrams and proposed commands are design artifacts.
