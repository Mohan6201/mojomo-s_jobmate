# Otto client-code evidence addendum

This addendum extends the signed-in feature audit for Career Ops v0.4.0. It records what Otto’s delivered browser scripts establish about the client workflow. The client bundles and their proprietary source are not included.

## Method and coverage

1. Inventoried scripts from the signed-in Otto tab. Selected eight same-origin assets and retrieved them as ordinary public HTTP resources, without cookies or account data.
2. Preserved six selected assets in a temporary evidence directory. Node parsed all six as JavaScript without evaluating them. The remaining two assets were inspected as source text. Traced the relevant client functions and checked their rendered controls against the earlier signed-in observations.
3. Attempted REA live capture with Chrome. The browser launch timed out. Attempted REA directory analysis. It inventoried six files and read 234,097 bytes, then the native Windows self-test received access denied before any file was parsed. The source findings below are from direct static inspection, not successful REA analysis.

REA partial parent evidence ID: `ev_e738fcf5b87fcef66647dc61a73bb1e4b188e886d2e4400b4abaabc34a567c92`. Artifact digest: `cf8d36d47b65741b694d22cf686ebbc4aa4e29544726d2348ca8dcd9a7fe3aa3`. The parent records an inventory and provider failure only. No private API calls, replays, submissions, or account changes were made for this addendum.

## Client behavior and parity

| Workflow | What the shipped client implements or calls | Career Ops v0.4.0 |
| --- | --- | --- |
| Batch link intake | Normalizes and deduplicates links, caps the batch at five, resolves listing details first, and supports manual completion if parsing fails. It saves or scores a match before separately requesting that the job enter Otto’s queue. When scoring or freshness verification fails, the saved match can remain without an application starting. It requires a queue ID and state before displaying successful handoff. | Manual single-job intake and separate board discovery. No comparable bulk intake, two-step save and queue flow, or verified freshness gate. |
| Job detail and fit | Reads separate match and ATS fields. Uses résumé and job fingerprints while determining which analysis and tailored artifacts are available. The browser does not expose the scoring algorithm for those fields. | One weighted score and editable kit. No separate ATS score or fingerprint-based document lifecycle. |
| Unified job history | Joins match status events, application receipts, linked referral conversations and messages, and post-application events. Labels manually confirmed applications separately from employer receipts. | Application and mail records exist but are displayed in separate views. No equivalent single timeline tied to the match across all three workflows. |
| Post-application campaign | Separate preference and campaign data, scheduled actions, approval, editing, a reminder toggle, and cancellation. For this post-application panel, the client describes at most one reminder after five weekdays and stops reminders after responses. The client surfaces an uncertain delivery as requiring a manual check. This is scope-specific and does not establish referral follow-up timing elsewhere. | One optional Gmail follow-up after 72 hours on an outreach thread. No post-application campaign that starts from recorded submission, weekday-based scheduler, or campaign controls. |
| Interview and screening signals | Loads an interview state and handoff, supports user reporting and check-ins for outcomes including screenings, assessments, interviews and offers. Includes interview preparation, calendar action and an ICS file generator. | Manual interview and offer stages and inbound Updates. No dedicated interview signal workflow, outcome check-in, or calendar-file generation. |
| Draft editing | Tracks unsaved edits across tabs in the draft workspace and warns before navigation that can discard edits. Post-application drafts have explicit approval controls. | Editable text and an approval queue for Gmail replies. No comparable revision-aware post-application draft workspace. |

## Asset references

- Batch intake and queue UI: `Otto-Cyn4KmUY.js`
- Match, ATS and artifact availability: `jobDetailData-BhGq2Ovy.js`
- Job history and receipt assembly: `jobHistoryData-f5UsRjJY.js`
- Campaign preferences and controls: `postApplicationData-BoUj1jTH.js`, `PostApplicationPanel-DnH7juMs.js`
- Draft editing: `DraftWorkspace-Ba02-PNb.js`
- Interview check-ins and handoff: `InterviewSignals-Bv4KwvjZ.js`
- URL helper: `JobLink-B8F8pOme.js`

Chrome DevTools Elements shows the rendered document. Sources can show the delivered JavaScript. Network can show request and response metadata and content the browser actually receives. Those surfaces can corroborate what the front end requests and displays. The worker implementation, server-side scoring, portal adapters, credential handling, and exact retry and scheduling guarantees remain outside the observed files. No Career Ops application code changed in this pass.

