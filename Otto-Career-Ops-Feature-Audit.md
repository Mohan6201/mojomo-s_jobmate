# Otto and Career Ops v0.4.0

Signed-in workflow audit · 2 December 2026 · Personal-use comparison

## Scope and outcome

I reviewed the live Otto Dashboard, Add a Job dialog, job status filters and action menu, Settings, Profile, Updates, Results, and Plan. The walkthrough was read-only apart from changing view filters and closing a prompt. I did not send messages, connect accounts, submit jobs, approve requests, alter saved preferences, or purchase a plan. The report includes no account-specific profile values, addresses, employer messages, or job IDs.

I compared the visible behavior with the current Career Ops v0.4.0 source and ran the app with a clean local data directory. The browser check covered manual intake, preparing an application kit, marking it ready, recording a simulated submission, Activity, Updates, and saving and reloading Review mode. All 11 automated tests passed. Gmail, Resend, and Greenhouse operations use provider fixtures in those tests. A live round trip with either product was outside this audit.

**Overall finding:** Career Ops has a working application preparation, review, and tracking workspace, plus narrowly scoped automation. Otto combines the search, contact selection, route decision, handoff, and outcome into a job-level workflow. Career Ops has individual parts of that workflow, but a routing recommendation does not drive the worker.

### Reading the inventory

- **Live** means a control, dialog, result or state was observed in the signed-in app. A visible promise or toggle does not prove the action ran.
- **Documented** means JobMate publicly describes the behavior or architecture. It supplements the live review and does not establish private worker logic.
- **Covered** means Career Ops has a comparable flow. **Partial** means the scope or implementation differs. **Missing** means the counterpart is absent from v0.4.0. **Outside personal scope** means commercial parity would add complexity with little benefit to a one-user installation.

## 1. Profile, intake, and discovery

| Feature | Otto evidence | Career Ops v0.4.0 |
| --- | --- | --- |
| Account and onboarding | **Live.** Signed-in app has Profile & résumé, a guided tour, a setup completion action, and sign-out. | **Partial.** Local browser profile and demonstration jobs. No application account or onboarding checklist. Gmail authorization is a separate connection. |
| Candidate profile | **Live.** Identity, career, proof of work, work history, and education sections. | **Partial.** Name, skills, portfolio, and résumé text. No separate structured work, education, or achievement records. |
| Search preferences | **Live.** Separate location preferences and targeting. Target roles, employment type, target stages, and current and expected pay fields were visible. | **Partial.** Target roles, preferred locations, and one work-mode setting. No compensation, employment-type, or target-stage filters. |
| Résumé upload and version history | **Live.** Résumé replacement and a section for previously saved résumés and cover letters. | **Partial.** Paste résumé text or import TXT/Markdown. Drafts are stored per job and export as text. No original PDF lifecycle or saved document version library. |
| Candidate network | **Live.** Profile has a network section. **Documented.** Existing relevant connections influence route selection. Import behavior and network data sources were not exercised. | **Missing.** A user can enter a contact on a role, but there is no reusable contact list or network graph. |
| Job-link intake | **Live.** Add a Job takes up to five links, promises details review before handoff, and specifies a verified posting date within 30 days. Did not submit links. | **Partial.** Add one role with title, company, URL and optionally pasted requirements. No bulk URL parsing, posting-date verification or batch handoff. |
| Background discovery | **Live.** “Find new jobs now” was plan-gated in the inspected account. **Documented.** Otto looks for matching jobs daily. Exact feeds and ranking logic are private. | **Partial.** Manually import public Greenhouse and Lever boards. Optional six-hour worker scan for saved board tokens and saved preferences. No broad cross-board search or auto-discovery of employer boards. |
| Browse and search | **Live.** All jobs, Needs you, Applied, and Apply yourself tabs, company/role search, and incremental loading. | **Partial.** Discover supports search, work-mode and source filters. Applications and Review queue are separate views. |
| Scoring | **Live.** Per-job ATS percentages. A separate preference-fit score is described in JobMate’s reminder documentation. Exact scoring and thresholds are unknown. | **Partial.** Visible skill matches and gaps with fixed weights of 75% skills, 15% role, 5% location and 5% mode. No separate ATS and preference metrics or validated parity with Otto. |
| Deduplication and exclusions | **Live.** Skip a job, copy its link, and exclude a company through per-job actions. Cross-source deduplication rules were not verified. | **Partial.** Normalized duplicate checks and job history. No Otto-style company blocklist or dedicated Skip workflow. |

## 2. Application and decision workflow

| Feature | Otto evidence | Career Ops v0.4.0 |
| --- | --- | --- |
| Route selection | **Documented.** Direct apply, referral first, or apply then ask, using fit, freshness and contact reachability. Exact routing thresholds are unknown. | **Partial.** Same three suggestions using local fit, posting age and manually provided contact availability. The UI displays a reason. |
| Route execution and fallback | **Documented.** Otto can switch from referral to direct application after the referral goes quiet or a contact directs the candidate to apply. No live automatic fallback was triggered. | **Missing.** Recommended route, Gmail outreach and the Greenhouse worker operate independently. No campaign-to-application transition. |
| Prepare an application kit | **Live.** Settings includes per-job résumé tailoring, résumé replacement, and outreach tone. **Documented.** Otto tailors content based on the candidate’s experience. | **Partial.** Application kits include editable highlights, a cover note and a referral message; optional Ollama suggestions. Greenhouse rules reuse the authorized résumé and optional cover note, without automatic per-role document tailoring. |
| Application facts and consent | **Live.** Profile explicitly surfaces saved facts such as salary, notice period, address, work authorization, and portal consent. Dashboard displayed a saved-answer review prompt. | **Partial.** Consent gates and applicant fields exist for Greenhouse. No reusable application-answer library, source evidence or review of placeholders across jobs. |
| Low-risk application answers | **Live.** In the signed-in Settings review, routine preference questions could be delegated separately. The control excludes visa, eligibility, salary and legal answers. | **Missing.** The Greenhouse adapter hands off when additional required fields or consent are present. |
| Per-job progress | **Live.** Queue items show progress through five steps, current blocker, fit and history. Exact five internal transitions were not visible across a complete run. | **Partial.** Saved, Review, Ready, Applied, Interview, Offer and Closed application states. The worker tracks submission states separately; no unified per-job execution trace. |
| Per-job controls | **Live.** A job action menu exposes history, mark manually applied, retry with Otto, copy link and exclude the employer. No actions with side effects were executed. | **Partial.** History, manual submission recording, and approval/cancellation of pending connector actions. No unified retry or company suppression action. Uncertain outcomes are held for verification. |
| Manual apply and submission evidence | **Live.** Apply yourself filter and employer-site handoff. Plan screen states that only confirmed applications count. | **Covered with a distinction.** Opens the employer posting and records user attestation. Greenhouse records provider acceptance separately when the configured connector confirms it. No independent receipt for manual entries. |
| LinkedIn Easy Apply | **Live.** Dashboard exposes a separate application sign-in task. Intake names Easy Apply. No submission or connection was exercised. | **Missing.** The role can be tracked and opened in LinkedIn. No applicant session or automated submission. |
| Naukri | **Live.** A mobile verification handoff is visible. **Documented.** JobMate lists Naukri submissions. The sign-in, verification, and resume paths were not executed. | **Missing.** Manual handoff only. |
| Greenhouse | **Live.** Intake lists Greenhouse as a form-filling destination. **Documented.** JobMate discloses an application browser provider. | **Partial.** Public discovery and actual submission integration behind one employer-authorized Job Board API key. Fixture-tested. This differs from a candidate-facing browser integration for arbitrary employers. |
| Lever | **Live.** Intake lists Lever form filling. | **Partial.** Public job discovery only; manual submission. |
| Ashby, SmartRecruiters and Teamtailor | **Live.** Named in the intake dialog. This verifies the UI claim for form filling, not that every employer form can be submitted. | **Missing.** A role can be entered manually; no provider adapter. |
| Internshala and Workday | Internshala submissions are **documented**. Workday-branded listings and manual application review were **live**. Workday automation coverage was not established. | **Missing connector.** Manual intake and handoff. |
| Secure portal connections | **Live.** Separate Application browser accounts section and sign-in prompts. **Documented.** Steel can hold opt-in encrypted credentials or a signed-in session for supported portals. | **Missing.** Gmail refresh tokens are encrypted. Portal sessions, passwords, and browser accounts are not managed by the app. |
| Portal account creation | **Live.** Signed-in Settings has separate consent for creating supported employer accounts. No creation exercised. | **Missing.** User completes any required account creation. |
| Verification, sign-in, and unsupported forms | **Live.** Needs you surfaces account or mobile verification and employer-site handoffs. Signed-in Settings describes handling supported codes arriving at the application address. | **Partial.** Review queue records blockers, Greenhouse hands off extra required fields, and Updates can flag known verification email subjects. No automatic code entry, browser resume, or general email challenge handling. |

## 3. Outreach, replies, and Updates

| Feature | Otto evidence | Career Ops v0.4.0 |
| --- | --- | --- |
| Recruiter and referral contact discovery | **Documented.** Otto finds relevant recruiters, hiring managers and employees. Signed-in Results showed channel activity, but the discovery provider, identity resolution, and selection rules were not verified. | **Missing.** A named contact and address come from the user. |
| LinkedIn invitations, DMs and acceptance | **Live.** LinkedIn outreach is a separate connected channel and Results has a LinkedIn tab. **Documented.** Invitations and later referral messages are supported. No invitation, DM, or acceptance was triggered. | **Missing.** Contact profile URL can be opened manually. |
| Gmail permission and sends | **Live.** Settings shows disconnectable Gmail outreach. **Documented.** Gmail sends with OAuth; the app’s own inbound receiving address captures replies. | **Covered in design and fixtures.** OAuth send, encrypted refresh token, approval queue, and disconnect. A local operator must configure Google credentials. |
| Outreach style | **Live.** Tone choices and sample preview, including example adjustments. | **Partial.** Editable templates and optional model suggestions. No reusable tone preference and preview control. |
| Scheduled follow-up | **Live.** Automation history lists sent follow-ups. **Documented.** Follow-ups stop on reply. Exact Otto cadence or count was not verified. | **Partial.** One preauthorized follow-up after 72 hours. Recognized replies cancel pending follow-ups. No multi-step campaign with routing fallback or configurable cadence. |
| Outreach Reply-To | **Documented.** Dedicated Reply-To and an inbound provider associate replies with campaigns. **Live.** Recruiter replies appear as linked Updates. | **Covered, narrower scope.** Resend per-conversation address; receives and links plaintext to a job. Optional older Gmail header-only monitoring when Resend is not configured. |
| Employer inbox | **Live.** Settings leads to employer replies under Updates. Selected messages include context and actions. | **Partial.** User creates a per-job address and enters it in supported manual forms. That address isn't selected automatically by the Greenhouse worker. No automatic intake of unrelated recruiter email. |
| People and activity separation | **Live.** People and What Otto did tabs; Needs your reply and informational groups; search, date windows, unread actions and detail panel. | **Covered for the basic workflow.** People and Automation history, 7/30/90-day filters, search, read/handled controls and related-job context. |
| Message bodies and handling | **Live.** Detail can show a full employer message and a corresponding action. | **Partial.** Plaintext only for matched Resend routes, with sender and job. Attachments remain at the provider; recognized verification messages use a handoff. |
| Draft and reply | **Live.** Detail displayed a reply action. **Documented.** Gmail reply drafts require approval even when eligible outreach and reminders can use Autopilot. No reply was sent in the audit. | **Partial.** User writes a reply in Updates and queues it for approval. Requires a recognized sender, DMARC pass and usable message ID. No contextual reply drafting from the message body. |
| Employer outcomes | **Live.** Updates displays interview invites and categories for items needing your input. | **Partial.** Messages can be shown and handled. Interview and Offer stages are recorded separately. No automatic interview/assessment classification, scheduling action or transition. |
| Portal email routing | **Live.** Settings explains the separate application address and supported code handling. | **Partial.** Recognized verification mail directs the user to complete the step. No code lifecycle or resume signal. |

## 4. Autopilot, notifications, and operations

| Feature | Otto evidence | Career Ops v0.4.0 |
| --- | --- | --- |
| Modes and pause | **Live.** Autopilot and Review visible; advanced controls and Pause Otto. **Documented.** Notify is also a supported mode. | **Covered for supported actions.** Notify, Review and Autopilot with persisted pause and opt-ins. Breadth depends on the configured connectors. |
| Approval granularity | **Live.** Signed-in settings describe autonomous eligible sends and a separate stop for unverifiable steps. **Documented.** Outreach opt-in and reply approval are independent. | **Partial.** Separate rules for approved and automatic queue entries. Resend replies require approval. A helper outside the inbox can send an exact preapproved Gmail acknowledgement. |
| Results and activity | **Live.** Results has All, Applications, LinkedIn and Email filters, activity, and a Next up area. | **Partial.** Applications and Activity track local stage changes and confirmations. Updates Automation history tracks worker mail and submissions. Browser test confirmed a manual submission appears in Activity while worker history remains empty. No unified channel results dashboard. |
| Daily limits, quotas, and queue refill | **Live.** Free usage exhaustion and plan-specific daily limits, separate outreach quotas, and a queue refill prompt. The inspected Plan showed 7, 10 and 15 for paid tiers; public overview still said up to five. Treat this as differing UI and marketing evidence. | **Partial.** Rolling 24-hour control of up to five Greenhouse attempts and a configurable email budget. No paid entitlements or account quota ledger. |
| Email notifications | **Live.** Email notifications section in Profile. **Documented.** JobMate describes opt-in alerts and reminders. | **Missing.** Local page only; outreach is separate. |
| WhatsApp | **Live.** Connected-channel control and job alerts/reminders UI. **Documented.** Interactive actions can depend on pilot eligibility. No WhatsApp handoff or reply was tested. | **Missing.** No WhatsApp connector or chat approvals. |
| Telegram | **Live.** Reminder settings with connection state and a described digest. **Documented.** Daily summary and conditional verification prompts. | **Missing.** No Telegram digest, chat or consent workflow. |
| Calendar | **Documented.** Optional read-only Google Calendar integration. Availability on the inspected account and scheduling behavior were not verified. | **Missing.** No Calendar integration. |
| Billing and invite rewards | **Live.** Plan options, usage, invite rewards and billing UI. No checkout or invitation was triggered. | **Outside personal scope.** No billing or referral credits. |
| Account preferences and support | **Live.** Account menu, notification settings, help/tour, and Profile account controls. **Documented.** Account/data rights. No destructive actions were tested. | **Partial.** Local settings and README. No support widget, cloud account settings, export/delete workflow or analytics consent UI. |

## 5. Backend and verification boundaries

| Layer | Otto evidence | Career Ops v0.4.0 |
| --- | --- | --- |
| Worker and storage | **Documented.** JobMate discloses Supabase, Steel, Linkup, Gmail, Resend and notification providers. Its database layout, task leasing, scheduling, idempotency, retry policies and private endpoints were not inspected. | Node server queues work and runs every 30 seconds while running. Browser workspace and the server’s local automation file are separate. No always-on hosted service or cross-device account. |
| Client state and durable actions | **Live.** Separate job actions and activity history are visible. Backend persistence semantics are unknown. | Serial worker within one process, local durable writes, persisted settings and dev/test isolation. A Gmail/Greenhouse result interrupted at the side-effect boundary is surfaced for verification. Do not use multiple instances against one state directory. |
| Consent and credentials | **Documented.** Gmail OAuth, separate LinkedIn outreach and application browser connections, and references to controlled portal credentials. | Gmail OAuth and encryption for the refresh token and pending applicant payloads. Provider keys are operator configured; email bodies and addresses are stored in local automation data. |
| Notification architecture | **Documented.** Inbound email and notifications are distinct. | The loopback server calls Gmail for outbound email and polls Resend for incoming email. Optional Gmail thread metadata has a seven-day per-thread horizon. Polling configured receiving addresses does not require a public webhook endpoint. |
| Human review | **Live.** Items needing input and an employer-site manual handoff. No live resume of a private browser worker observed. | Existing review queue, application and Gmail approval, verification fallback and an Updates inbox. This audit did not verify a full live journey from job discovery to confirmed provider delivery. |

## End-to-end parity summary

| User journey | Comparable in Career Ops | Critical gap |
| --- | --- | --- |
| Add jobs from other sites and rank them for me | Manual intake, board import, scoring and preferences | Batch discovery, freshness verification, source coverage and stronger preference modelling |
| Decide how to get in, then run that route | Direct/referral recommendation and independent action queues | Decision-to-execution link, contact discovery, campaign follow-up decisions and fallback |
| Automatically apply and recover from a blockage | One authorized Greenhouse board, approval, manual handoff | Candidate-facing portal adapters, resumption after a blocker, reusable confirmed answers and per-role document workflow |
| Send recruiter outreach and handle the reply | OAuth send, dedicated Reply-To, follow-up, received message and approved reply flow | Contact discovery, LinkedIn channel, contextual drafts, structured conversion to application/interview |
| Understand what happened while I was away | Updates, queue state, activity and local data | Unified per-job timeline, outcome categories and proactive notification channels |

## Evidence index

| Reference | Evidence |
| --- | --- |
| Signed-in Dashboard | Add a job, status filters, ATS scores, five-step indicators, per-job more menu, fit queue, application/verification handoffs |
| Signed-in Settings and Profile | Automation choices, preferences, saved facts and documents, channel separation, portal controls |
| Signed-in Updates and Results | People, action-needed grouping, date filters, message detail, separate automation history, outcome and channel filters |
| Signed-in Plan | Account quota and paid tier controls, conditional daily capacities, confirmed-only count claim |
| Career Ops repository | README, public/app.mjs, public/model.mjs, public/automation-ui.mjs, public/updates.mjs, automation.mjs, applications.mjs, gmail.mjs and inbox.mjs |
| Career Ops verification | Browser walk-through of a synthetic manual job and local settings; npm test passed all 11 cases with offline provider fixtures |

Public references used to corroborate backend and integration claims after observing the UI: [Otto application agent](https://joinjobmate.com/otto-job-application-agent/) · [Routing and product description](https://joinjobmate.com/about/) · [Referral workflows](https://joinjobmate.com/job-referrals/) · [Privacy and provider disclosures](https://joinjobmate.com/privacy/) · [LinkedIn developer permissions](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access).

