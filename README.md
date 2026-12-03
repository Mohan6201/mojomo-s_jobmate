# MOJOMO'S Jobmate

MOJOMO'S Jobmate is a local job-search workspace with an original interface inspired by Otto’s publicly documented workflow. It is a standalone project and has no dependency on the commercial JobMate service.

## Run locally

Requirements: Node.js 20 or newer. There are no npm dependencies to install.

```powershell
npm start
```

Open [http://127.0.0.1:4173](http://127.0.0.1:4173). On first launch, create the single local workspace account with a password of at least 12 characters. Then use **Settings → Account** to sign out. The server stores a salted password hash in `data/account.json`. Sessions expire after 12 hours or when the server restarts. Existing profile and application data stay in the browser profile you already use. The local sign-in protects the workspace and server routes; it does not encrypt browser storage or provide isolation from other people who can access the same operating-system account. To choose another port, set the `PORT` environment variable before starting.

1. Open **Search profile** and enter your preferred roles, location, work mode and experience. Paste text from a PDF or load a TXT or Markdown résumé.
2. Open **Discover jobs → Search live remote jobs** to search Himalayas by job title and country code. It starts with India (`IN`) and works without an API key. Set `HIMALAYAS_API_KEY` before starting the server if you need a higher request allowance. For hybrid and onsite roles, open **Job sources** and import a Greenhouse, Lever, or Ashby board by entering its board token. To review up to five links at once, open **Add a job → Import job links**. Public board URLs are resolved against their provider. Fill in the details for other sites and save them for manual review.
3. In **Discover jobs**, filter roles and open a listing to see matching skills and gaps. The score weights skill overlap (75%), role (15%), location (5%) and work mode (5%).
4. Save a role to **Applications** and prepare its application kit. Edit or download résumé highlights and the cover note. Add a named contact on the role to prepare a referral.
5. Open **Review queue** for the next step on each saved role. In the role details you can record a blocker such as an employer sign-in or unanswered question.
6. Complete submissions on the employer’s website. Use **Record submission** on a ready role after the employer confirms it. Open **Results** to filter recorded submissions, referrals, and stage changes. Use **Outreach** to edit referral drafts and record messages you sent.

Demonstration jobs are fictional and are hidden by default. Enable them in **Job sources** to try a sample workflow. Live search and board imports require outbound HTTPS from the Node server. If the provider is unreachable, Jobmate reports the error and keeps the jobs you already saved. The workspace saves data in the current browser profile. Clearing site data clears your workspace. Only the provider, board name and optional company name are used to request public listings. Imported job descriptions are treated as text.

## Optional local AI drafts

Start [Ollama](https://ollama.com/) with a local model installed. Use `ollama list` to get its exact model name. If you configured Ollama to use cloud features, disable those features for a local-only workflow. In the terminal launching MOJOMO'S Jobmate:

```powershell
$env:CAREER_OPS_OLLAMA_MODEL = 'your-installed-model:tag'
npm start
```

Select **Suggest with local AI** inside a draft. The app sends the résumé context and role description to Ollama on loopback and shows the response separately for review before you use it. The standard application-kit templates work without Ollama.

## Automation

Open **Autopilot** to choose a mode and resume or pause the worker. Open **Settings** for Gmail and other connection status. **Notify** prepares items. **Review** processes individual approvals. **Autopilot** also runs actions you explicitly enabled for automatic execution. The running Node server checks the queue every 30 seconds. Imported Greenhouse, Lever, and Ashby boards can be scanned every six hours. Save the automation settings again after editing search preferences or adding a board. The browser can close during a run, provided the server stays running.

### Job history and outcomes

Open a saved job to see its timeline, including a browser-recorded submission, provider receipts, outbound messages and linked inbound updates. A manual confirmation remains attributed to you. Employer message subjects can suggest a screening, assessment, interview or offer. Confirm the outcome yourself. If you enter a start and end time, download an ICS file from **Record outcome**. Times are entered in the browser’s local timezone.

The application kit keeps recent saved text revisions and marks a kit as stale when its source résumé or posting changes. Separate keyword coverage and preference scores are heuristic. Reuse known contacts from prior jobs at the same employer. Excluded employers stay out of discovery and automatic applications.

### Connect Gmail

In Google Cloud, enable the Gmail API, configure the consent screen, and create a **Web application** OAuth client. Register this exact redirect URI for the default port:

```text
http://127.0.0.1:4173/api/automation/google/callback
```

Set these in the PowerShell session that starts MOJOMO'S Jobmate. Generate the encryption key once, keep it in a secure place, and reuse it on restart.

```powershell
$env:GOOGLE_OAUTH_CLIENT_ID = '<Google web client ID>'
$env:GOOGLE_OAUTH_CLIENT_SECRET = '<Google web client secret>'
$env:CAREER_OPS_TOKEN_KEY = '<base64-encoded 32-byte key>'
# Generate a key once with:
# node -e "console.log(require('node:crypto').randomBytes(32).toString('base64'))"
npm.cmd start
```

While signed in, open `http://127.0.0.1:4173/#settings` and select **Connect Gmail**. Google handles sign-in and consent. MOJOMO'S Jobmate encrypts the refresh token on disk and refreshes temporary access tokens server-side, or asks you to reconnect if access expires or is revoked. Disconnect revokes the grant and cancels pending Gmail actions.

Gmail send scope lets the worker send the exact outreach you queue for an identified recipient. Without the Resend receiving mailbox, optional Gmail metadata scope allows it to check headers only in threads created by the app. With Autopilot enabled you can preapprove one exact follow-up after 72 hours of silence and one exact acknowledgement after a matching contact replies. MOJOMO'S Jobmate ignores list and machine replies for automatic acknowledgements. It does not read email bodies, attach a résumé to outreach, or generate unsupervised personalized replies. Use Gmail for substantive replies. Google may require OAuth verification for sensitive scopes and a security assessment for server handling of restricted-scope data. For a private test app, add the test Gmail accounts in the consent settings.

### Receive employer and recruiter email

Configure a dedicated receiving domain in Resend. Set its MX records as instructed, or use the Resend-provided receiving subdomain. Use a mailbox reserved for MOJOMO'S Jobmate and set these values before starting the local server:

```powershell
$env:CAREER_OPS_INBOUND_DOMAIN = '<your receiving domain>'
$env:RESEND_INBOUND_KEY = '<your Resend API key with receiving access>'
npm.cmd start
```

Open **Updates**. Create a dedicated address for a saved job, then enter it in the employer application form when you want its messages routed there. New recruiter outreach sent through the app receives a per-conversation Reply-To address automatically. The server polls Resend while the worker is active, or you can select **Check mailbox**. This mode works with Gmail send permission alone.

**People** shows recruiter and employer messages linked to their job. Use the date and search filters to find an item, mark it read, or mark it handled. When the sender matches the outreach contact or is the employer sender, passes DMARC, and has a usable message ID, **Queue for approval** adds your edited reply to the Gmail outbox. Replies always require individual approval in Review or Autopilot. **Automation history** shows the worker's submissions and mail outcomes. Messages are rendered as plain text. Portal verification is handed off to you and attachments stay in the receiving mailbox.

Inbound message text, sender, and routing records are saved locally in the automation data file. The receiver polls the account's message list but fetches bodies only for matching addresses. Use a dedicated receiving account if your Resend account also receives unrelated mail. The application-address feature is currently used with manual employer forms. The authenticated Greenhouse connector uses the email authorized in its application form.

[Resend receiving setup](https://resend.com/docs/dashboard/receiving/introduction)

### Post-application outreach and referral fallback

From an applied job, choose **Post-application outreach** to start a separate campaign with one named recipient. Edit the message before queueing it. Editing an existing pending draft returns it to approval. With inbox monitoring enabled, an optional reminder becomes due after five UTC weekdays if the recipient has not replied. The reminder follows the campaign’s approval mode, and you can disable it in the outbox.

On a **Referral first** recommendation with a named email, **Start suggested referral** prepares an outreach draft. An optional fallback adds a direct-application handoff to the Review queue after five UTC weekdays of silence following a sent referral follow-up. That handoff requires your review.

### Employer-authorized Greenhouse submissions

A participating employer must supply its **Job Board API** token and application key for its board. Public job-listing access is separate. An applicant's Greenhouse, LinkedIn, or Naukri sign-in supplies neither of these credentials.

```powershell
$env:GREENHOUSE_APPLICATION_BOARD = '<participating employer board token>'
$env:GREENHOUSE_APPLICATION_KEY = '<employer-issued Job Board API key>'
# Set CAREER_OPS_TOKEN_KEY (see Gmail setup), then:
npm.cmd start
```

Import the employer board in **Job sources**. For an individual job, prepare its application kit, mark it Ready, and click **Queue submission** from the job details. Review the applicant fields and authorize sending to that employer. You can also enable **Automatic application rules** for that board in Autopilot. The first successful scan establishes the baseline. Later scans automatically queue newly observed roles that fit the saved role, location and work mode and score at least 85%. An original posting date within 30 days is required for automatic scans and batch-intake submissions. If the provider list omits the date, the worker checks the individual posting before queueing an eligible match. It verifies the date again before submitting. The worker checks each employer form for extra required questions or consent before applying, attempts up to five submissions per 24 hours, and logs what the API confirmed. If a send or submission outcome is uncertain, check the destination before making a new attempt.

### Release boundary

This release runs on loopback as a single-user app. Start one server per data directory. The worker persists its settings, encrypted OAuth grant, encrypted pending application details and queue in `data/automation.json` by default. Set `CAREER_OPS_DATA_DIR` to an absolute private directory if needed. The app stores the queued recruiter addresses and email drafts in that state file. Browser-only workspace data remains in your browser. Preserve the encryption key separately from data backups.

LinkedIn and Naukri jobs use manual application handoffs and LinkedIn connection requests and DMs are manual. For email outreach, add the named contact and their email in a role’s details or enter the recipient directly in Automation. Production multi-user accounts, cross-device sync, automatic contact discovery, and Gmail body-based reply generation are outside this release. Unverified work-mode information remains “Unspecified.”

API references: [Google OAuth](https://developers.google.com/identity/protocols/oauth2/web-server) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Greenhouse Job Board](https://docs.greenhouse.io/job-board.html).

## Checks

```powershell
npm test
```

Tests cover matching, deduplication, draft grounding, OAuth state and token handling, approval gates, threaded acknowledgements, and Greenhouse application routing. The integration tests use simulated provider responses and send no live messages or applications.

Public references: [Otto workflow](https://joinjobmate.com/otto-job-application-agent/) · [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html) · [Lever Postings API](https://github.com/lever/postings-api) · [Ollama Chat API](https://docs.ollama.com/api/chat).

Released under the [MIT License](LICENSE).
