# MOJOMO's Jobmate and Otto feature parity

**Phase A · 2 December 2026 · Proposed scope and verification gates**

Status describes when to build, rather than claiming the feature is live. **Slice 1** is the first implementation checkpoint. **Later** requires Slice 2 approval or channel authorization. **Planned** identifies a parity target whose release conditions are still unverified. The v0.6.0 prototype is local. The proposed architecture is a standalone production system with its own design.

## Feature inventory

| Requested Otto behavior | Current v0.6.0 behavior | Production implementation and evidence gate | Status |
| --- | --- | --- | --- |
| Resume upload and structured candidate profile | Browser-only résumé text and preferences. | PDF/DOCX parse into versioned facts with evidence. User checks any uncertain data. Approved facts feed search, tailoring and form answers. | Slice 1 |
| Find matching jobs in India | Interactive Himalayas search and employer board import. The prototype tests validate the integration with controlled responses. | Scheduled Greenhouse, Lever and Ashby reads against a verified India and Chennai board catalog. Rank eligible India-remote, Chennai hybrid and onsite according to preferences. Require real persisted observations. | Slice 1 |
| Find matching jobs in the US | Supported board retrieval, with no verified US catalog and eligibility workflow. | Design country and remote eligibility in Slice 1. Broaden US seeds and validate geography and work authorization separately. | Later |
| Decide referral first vs direct application | Displays heuristics and contact-aware suggestions. | Persist deterministic strategy, channel, evidence, freshness, alternatives and cap checks. Contact-based choices require known verified contacts. Enable automated discovery in Slice 2. | Slice 1 for decisions · Later for execution |
| Select LinkedIn as a channel | Link and manual outreach. | Store a user-supplied role link and show a handoff or an off-platform message draft. Actual browser-side portal action needs per-action authorization and permission review. | Slice 1 handoff · Planned authorized automation |
| Select Naukri as a channel | Manual application handoff. | Route a supplied link and record a handoff. Further browser actions require independently verified permission, scoped opt-in and caps. | Slice 1 handoff · Planned authorized automation |
| Select Internshala as a channel | General manual job entry. | Add explicit channel support and policy review. User controls any authorized portal action in their browser. | Later |
| Route via employer ATS | Public feed adapters and one authorized Greenhouse write adapter. | Verified employer URL and ATS type, dedicated per-provider form capabilities, open-on-employer and in-app action where supported. | Slice 1 |
| Find recruiters, hiring managers and employees | User supplies contacts. | Approved public sources or a user-authorized browser flow, with company identity, role, contact freshness, provenance and confidence. Approve suggested emails before use. | Later |
| Draft or send personalized email referrals | Editable templates and configured Gmail queue. | Draft from approved user and job facts. Gmail OAuth send-as-user with recipient review, approval and truthful copy. Stop follow-ups after reply. | Later |
| Draft or send LinkedIn referrals | Manual link-out. | Create a draft outside the portal and let the user send it manually. Automated invites and messages need express permission before enabling. | Later drafts · Planned authorized sends |
| Tailor résumé and generate application material | Editable highlights and cover note, optional local model. | Versioned, fact-linked rewording and ordering. Render a job-specific résumé from approved facts with a visible diff. | Slice 1 |
| Fill and submit an employer ATS form | Greenhouse connector behind an employer key. Other forms hand off. | LangGraph plus scoped Playwright for Greenhouse and Lever, Workday and unfamiliar-form support on validated employer origins. Dry-run both mandatory providers and prove no real submission took place during acceptance. | Slice 1 |
| Adapt to unfamiliar or Workday forms | Manual handoff for unsupported forms. | A constrained model classifies fields against the profile schema. Where available, deterministic fill with preview and a human gate. Unknown hosts and ambiguous forms hand off. Verify each Workday employer origin before enabling. | Slice 1 for mapping and handoff · Planned broader tenant coverage |
| Preview and edit answers before submit | Draft editing and selected Greenhouse authorization. | Immutable approval revision with answer, source fact, job, destination, résumé and field evidence. Editing creates a new revision. Low-confidence, login, CAPTCHA and consent receive a handoff. | Slice 1 |
| Work while the user is offline | Worker runs only with the local Node process. | EC2 containers run scheduled discovery, match and approved employer work while the client is offline. Chrome-session work waits for the user browser. | Slice 1 |
| Send or show a morning summary | Activity and Updates, with no scheduled digest. | Timezone-aware daily summary in the dashboard using persisted events. Email delivery requires approved channel configuration. | Slice 1 dashboard · Later email delivery |
| Live dashboard and approvals | Separate local discovery, review, Results and Settings. | Next.js live feed via SSE, match and reasons, editable approval queue, action evidence and screenshots, application board, provider gates and global kill switch. | Slice 1 |
| One-click save and browser assistance | No browser extension. | MV3 extension pairs with Jobmate. On approved ATS domains, user sees answers before insertion and can save the job. Keep portal session cookies in Chrome. | Slice 1 for allowed employer ATS |
| Detect submitted applications and update tracker | Manual marking plus Greenhouse receipt integration. | Evidence-gated state machine. Verify template-specific confirmation page in the worker or permissioned extension. Reject guesses, duplicate attempts, and imported unverified claims as Applied. | Slice 1 |
| Detect submissions or replies from inbox | Dedicated receiving-mailbox integration in the local app. | User-authorized mailbox ingestion and employer/requisition matching, with confirmation classification, durable event ID and review on ambiguity. | Later |
| Import Google Calendar interviews | Manual outcomes and ICS export. | Read-only Google OAuth. Link events to applications via invite sender, employer, title and explicit user confirmation for ambiguous matches. | Later |
| Import Outlook Calendar interviews | No Outlook connector. | Read-only Microsoft Graph consent and conservative event-to-application linking. | Later |
| Billing hooks | No billing. | Add hooks after Slice 1 approval and later scope confirmation. Provider and cost decisions remain explicit. | Later |

**Evidence boundary.** JobMate publicly describes matching, tailored applications, supported Autopilot submissions and outreach routing. The repository contains historical notes from a signed-in walkthrough. Google and Outlook Calendar imports, exact India and US coverage, and the morning digest are requirements from the Jobmate brief. The public pages reviewed establish supported application and referral workflows. Coverage for those additional features remains unverified. [Otto application agent](https://joinjobmate.com/otto-job-application-agent/) · [Otto referrals](https://joinjobmate.com/job-referrals/) · [Reference product](https://usejobmate.com)

## Approval checkpoint

Approve the Phase A design before application code. The material policy decision is to make the three official employer feeds sufficient for the first production slice and keep JobSpy sources disabled until authorized. The form agent is limited to classifications and approved profile references. Playwright controls real browser actions through the approval gate.

The slice-by-slice sequence, channel risks and nine acceptance gates are in [ARCHITECTURE.md](./ARCHITECTURE.md). The prototype suite passed 16 tests. All nine production acceptance checks remain pending Phase B. No application code or stubs were added. No AWS resources were provisioned and no applications or messages were sent.
