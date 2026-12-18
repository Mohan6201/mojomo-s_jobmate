import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Eye,
  ShieldCheck,
  Sparkles,
  Terminal,
  Zap,
} from 'lucide-react';
import PreviewControl from '../../components/preview-control';
import { ActionButton, GlassCard, Pill } from '../../components/ui';
import { ExternalLink, label, request, useAction, useLiveResource, useWorkspaceLive } from '../../lib/client';
import Icon from '../../components/workspace-icon';
import { Badge, CompanyMark, EmptyState, Feedback, PanelBar } from '../../components/workspace-ui';
import ApprovedAnswers from './ApprovedAnswers';

const timeOnly = new Intl.DateTimeFormat('en-IN', {
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
  timeZone: 'Asia/Kolkata',
});

function formatStepTime(value) {
  if (!value) return '';
  try {
    return timeOnly.format(new Date(value)) + ' IST';
  } catch {
    return String(value);
  }
}

const MODES = [
  ['notify', 'Notify only', 'Score & alert without queuing'],
  ['review', 'Guided review', 'Inspect & pause for your approval'],
  ['autopilot', 'Autopilot', 'Auto-queue & approve verified low-risk forms'],
];

const SECTION_META = [
  ['contact', '1. Contact & Location'],
  ['resume', '2. Résumé & Attachments'],
  ['links', '3. LinkedIn, GitHub & Links'],
  ['experience', '4. Experience & Role Title'],
  ['logistics', '5. Work Auth, Notice & Logistics'],
  ['screening', '6. Screening Questions'],
  ['eeo', '7. Sensitive / EEO Handoff'],
];

function inferSection(field) {
  if (field.section) return field.section;
  const low = (field.label || '').toLowerCase();
  if (field.source === 'handoff_required') return 'eeo';
  if (field.type === 'file' || low.includes('resume') || low.includes('cv') || low.includes('cover letter')) return 'resume';
  if (low.includes('linkedin') || low.includes('github') || low.includes('website') || low.includes('url')) return 'links';
  if (low.includes('name') || low.includes('email') || low.includes('phone') || low.includes('city') || low.includes('country') || low.includes('location')) return 'contact';
  if (low.includes('experience') || low.includes('headline') || low.includes('title')) return 'experience';
  if (low.includes('sponsor') || low.includes('authoriz') || low.includes('notice') || low.includes('salary') || low.includes('relocat')) return 'logistics';
  return 'screening';
}

export default function DryRunsPanel({ initialDryRunFilter, clearDryRunFilter, openPanel, openWatch }) {
  const list = useLiveResource('/api/dry-runs?limit=100', {
    key: 'runs',
    scopes: ['application_dry_runs', 'jobs', 'tracked_applications', 'worker_telemetry'],
    fallbackInterval: 4000,
  });
  const prefsRes = useLiveResource('/api/preferences', {
    scopes: ['preferences'],
    fallbackInterval: 30000,
  });
  const savedAnswersRes = useLiveResource('/api/dry-runs/saved-answers', {
    scopes: ['application_dry_runs'],
    fallbackInterval: 30000,
  });
  const { busy, error, act } = useAction();
  const { subscribe } = useWorkspaceLive();
  const [selected, select] = useState(null);
  const [reviewOnly, setReviewOnly] = useState(false);
  const [run, setRun] = useState(null);
  const [artifactTab, setArtifactTab] = useState('');
  const [frameTick, setFrameTick] = useState(0);
  const [newAnsLabel, setNewAnsLabel] = useState('');
  const [newAnsValue, setNewAnsValue] = useState('');
  const [status, setStatus] = useState('');
  const [receiptOpen, setReceiptOpen] = useState(false);

  const base = selected ? '/api/dry-runs/' + selected.id : null;
  const activeState = list.items?.find((item) => item.id === selected?.id)?.state;
  const currentMode = prefsRes.data?.automation_mode || 'review';

  useEffect(() => {
    if (!initialDryRunFilter?.runId) return;
    const found = list.items?.find((item) => item.id === initialDryRunFilter.runId);
    select(found || { id: initialDryRunFilter.runId, title: 'Loading application…', company: '' });
    clearDryRunFilter?.();
  }, [initialDryRunFilter, list.items, clearDryRunFilter]);

  useEffect(() => {
    if (!base) return;
    let active = true;
    const loadDetail = () =>
      request(base)
        .then((data) => {
          if (active) {
            setRun(data);
            setFrameTick((t) => t + 1);
          }
        })
        .catch((failure) => {
          if (active) setRun({ error: failure.message });
        });
    loadDetail();
    const unsubscribe = subscribe(['application_dry_runs', 'worker_telemetry', 'tracked_applications'], loadDetail);
    const intervalMs = activeState === 'queued' || activeState === 'inspecting' ? 900 : 3500;
    const poll = setInterval(() => {
      if (!document.hidden) loadDetail();
    }, intervalMs);
    return () => {
      active = false;
      unsubscribe();
      clearInterval(poll);
    };
  }, [base, activeState, subscribe]);

  async function review(event) {
    event.preventDefault();
    const approved = event.nativeEvent.submitter?.value === 'approve';
    const answers = approved ? Object.fromEntries(new FormData(event.currentTarget)) : {};
    await act(async () => {
      setStatus('');
      await request(base + '/review', 'POST', { version: run.review_version, approved, answers });
      setRun(await request(base));
      await list.refresh();
      setStatus(approved ? 'Preview approved.' : 'Preview rejected.');
    });
  }

  async function reinspect() {
    await act(async () => {
      setStatus('');
      await request(base + '/retry', 'POST');
      setRun(await request(base));
      await list.refresh();
      setStatus('Re-inspection queued. Live updates will refresh when ready.');
    });
  }

  async function setAutomationMode(mode) {
    if (!prefsRes.data) return;
    await act(async () => {
      setStatus('');
      await request('/api/preferences', 'PUT', {
        ...prefsRes.data,
        automation_mode: mode,
        approval_required: mode !== 'autopilot',
      });
      await prefsRes.refresh();
      setStatus(`Automation mode set to ${label(mode)}.`);
    });
  }

  async function runAutopilotSweep() {
    await act(async () => {
      setStatus('');
      const res = await request('/api/dry-runs/autopilot-sweep?limit=3', 'POST');
      await list.refresh();
      setStatus(
        res.queued > 0
          ? `Autopilot queued ${res.queued} eligible DIRECT_ATS application(s).`
          : res.reason || 'No new eligible DIRECT_ATS matches right now.'
      );
    });
  }

  async function suggestAnswersWithAi() {
    await act(async () => {
      setStatus('');
      const res = await request(`${base}/ai-suggest`, 'POST');
      setRun(await request(base));
      setStatus(`AI Copilot drafted ${res.updated} screening answer(s) using ${res.model}.`);
    });
  }

  async function updateResumeChoice(resumeMode, docId = null) {
    await act(async () => {
      setStatus('');
      await request(`${base}/resume-choice`, 'PUT', {
        resume_mode: resumeMode,
        resume_document_id: docId || null,
      });
      setRun(await request(base));
      setStatus(
        resumeMode === 'uploaded'
          ? 'Application set to attach your uploaded original résumé PDF.'
          : resumeMode === 'studio_pdf'
            ? 'Application set to attach selected Résumé Studio RenderCV PDF.'
            : 'Application set to attach dynamically tailored RenderCV PDF.'
      );
    });
  }

  async function recordSubmittedReceipt(event) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    await act(async () => {
      setStatus('');
      await request('/api/applications', 'POST', {
        job_id: run.job_id,
        receipt: {
          reference: (fields.reference || '').trim(),
          source: fields.source || 'confirmation_page',
          excerpt: (fields.excerpt || '').trim(),
        },
      });
      setReceiptOpen(false);
      setRun(await request(base));
      await list.refresh();
      setStatus('Application marked 100% Applied with confirmation receipt.');
    });
  }

  if (selected) {
    const fieldsList = Array.isArray(run?.fields) ? run.fields : [];
    const grouped = SECTION_META.map(([key, title]) => ({
      key,
      title,
      items: fieldsList.filter((f) => inferSection(f) === key),
    })).filter((g) => g.items.length > 0);
    const prog = run?.progress || {};
    const progressPct = prog.progress_pct ?? 15;
    const formPct = prog.form_pct ?? 0;
    const reqFields = fieldsList.filter((f) => f.required && f.source !== 'handoff_required');
    const reqReady = prog.required_ready ?? reqFields.filter(
      (f) => Boolean((run?.answers || {})[f.id]) || (f.type === 'file' && f.source === 'uploaded_resume' && f.attachment_ready)
    ).length;
    const reqTotal = prog.required_total ?? reqFields.length;
    const auditSteps = Array.isArray(run?.audit) ? [...run.audit].reverse() : [];
    const preflight = run?.preflight || {};
    const preflightChecks = Array.isArray(preflight.checks) ? preflight.checks : [];
    const diag = run?.diagnostics || {};
    const artifacts = Array.isArray(run?.artifacts) ? run.artifacts : [];
    const activeArtifact =
      artifactTab && artifacts.includes(artifactTab)
        ? artifactTab
        : artifacts.includes('filled_live_page')
          ? 'filled_live_page'
          : artifacts.includes('live_page')
            ? 'live_page'
            : artifacts[0] || '';
    const missingRequired = reqFields.filter(
      (f) =>
        !(run?.answers || {})[f.id] &&
        !(f.type === 'file' && f.source === 'uploaded_resume' && f.attachment_ready)
    );

    return (
      <>
        <div className="toolbar">
          <button
            type="button"
            className="secondary"
            onClick={() => {
              select(null);
              setRun(null);
              setStatus('');
            }}
          >
            All dry runs
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => act(async () => setRun(await request(base)))}>
            Refresh
          </button>
          {run && !run.error && openWatch && (
            <ActionButton size="sm" variant="primary" type="button" onClick={() => openWatch(run.id)}>
              <Eye className="h-3.5 w-3.5" /> Open Live Watch Window
            </ActionButton>
          )}
          {run && !run.error && ['needs_approval', 'failed', 'rejected'].includes(run.state) && (
            <button type="button" className="secondary" disabled={busy} onClick={reinspect}>
              Re-inspect form
            </button>
          )}
          {run && !run.error && run.state === 'needs_approval' && (
            <ActionButton size="sm" type="button" loading={busy} onClick={suggestAnswersWithAi}>
              <Sparkles className="h-3.5 w-3.5" /> AI Draft Missing Answers
            </ActionButton>
          )}
        </div>
        <Feedback error={error || run?.error} status={status} />
        {!run && <p role="status">Loading preview…</p>}
        {run && !run.error && (
          <article className="card review-detail space-y-4">
            <PanelBar title={run.title || selected.title} description={run.company || selected.company}>
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone={progressPct >= 85 ? 'emerald' : progressPct >= 50 ? 'sky' : 'amber'}>
                  {progressPct}% Work Finished
                </Pill>
                <Pill tone={formPct >= 80 ? 'emerald' : 'neutral'}>
                  {formPct}% Form Filled
                </Pill>
                {reqTotal > 0 && (
                  <Pill tone={reqReady === reqTotal ? 'emerald' : 'amber'}>
                    {reqReady}/{reqTotal} Required Ready
                  </Pill>
                )}
                <Badge value={prog.is_submitted ? 'applied' : run.state} />
              </div>
            </PanelBar>

            {/* Per-Application Work Completion & 7-Stage Pipeline Bar */}
            <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3.5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-[var(--jm-text)]">
                  {prog.current_stage || label(run.state)}
                </span>
                <span className="font-mono font-bold text-emerald-400">
                  {progressPct}% overall · {prog.fillable_answered ?? 0}/{prog.fillable_total ?? 0} fillable fields pre-filled
                </span>
              </div>
              <progress className="jm-progress" value={progressPct} max={100} aria-label="Application work finished percentage" />
              {!!prog.stages?.length && (
                <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 lg:grid-cols-7">
                  {prog.stages.map((st) => (
                    <div
                      key={st.id}
                      className={`rounded-lg border px-2 py-1.5 text-[11px] ${
                        st.status === 'done'
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                          : st.status === 'active'
                            ? 'border-sky-500/50 bg-sky-500/15 text-sky-300'
                            : st.status === 'failed'
                              ? 'border-rose-500/40 bg-rose-500/10 text-rose-300'
                              : 'border-[var(--jm-border)] bg-[var(--jm-surface)] text-[var(--jm-muted)]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1 font-semibold">
                        <span>{st.label}</span>
                        <span>{st.pct}%</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Live Background Activity Feed right inside the Preview Window */}
            <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3.5 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong className="flex items-center gap-1.5 text-xs uppercase tracking-wider text-[var(--jm-muted)]">
                  <Activity className="h-3.5 w-3.5 text-lime-400" /> Live Headless Execution Console ({auditSteps.length} steps)
                </strong>
                {(run.state === 'queued' || run.state === 'inspecting') && (
                  <Pill tone="sky">Live worker streaming (1.5s)</Pill>
                )}
              </div>
              {Object.keys(diag).length > 0 && (
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-[11px] text-[var(--jm-muted)]">
                  <Terminal className="h-3.5 w-3.5 shrink-0 text-sky-400" />
                  <span>Engine: <strong className="text-[var(--jm-text)]">{diag.extractor || run.ats_type}</strong></span>
                  {diag.http_status && <span>· HTTP {diag.http_status}</span>}
                  {diag.forms_found !== undefined && <span>· Forms: {diag.forms_found}</span>}
                  {diag.inputs_found !== undefined && <span>· Inputs: {diag.inputs_found}</span>}
                  {diag.duration_ms !== undefined && <span>· {diag.duration_ms}ms</span>}
                  {diag.page_title && <span className="truncate">· “{diag.page_title}”</span>}
                </div>
              )}
              {auditSteps.length === 0 ? (
                <p className="text-xs text-[var(--jm-muted)]">Waiting for worker lease…</p>
              ) : (
                <ol className="max-h-48 space-y-1.5 overflow-y-auto pr-1 text-xs">
                  {auditSteps.map((entry, idx) => (
                    <li
                      key={`${entry.event}-${entry.at}-${idx}`}
                      className="flex items-start justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Pill
                            tone={
                              entry.event === 'failed' || entry.event === 'rejected'
                                ? 'rose'
                                : entry.event === 'autopilot_approved' || entry.event === 'approved'
                                  ? 'emerald'
                                  : 'sky'
                            }
                          >
                            {label(entry.event)}
                          </Pill>
                          {entry.detail && (
                            <span className="text-[var(--jm-text)]">{entry.detail}</span>
                          )}
                        </div>
                      </div>
                      <span className="flex shrink-0 items-center gap-1 text-[11px] tabular-nums text-[var(--jm-muted)]">
                        <Clock className="h-3 w-3" /> {formatStepTime(entry.at)}
                      </span>
                    </li>
                  ))}
                </ol>
              )}
            </div>

            {/* Preference Validation Matrix & Blocker Debugger */}
            {preflightChecks.length > 0 && (
              <div
                className={`rounded-xl border p-3.5 space-y-2 text-xs ${
                  preflight.passed === false
                    ? 'border-rose-500/40 bg-rose-500/5'
                    : 'border-emerald-500/30 bg-emerald-500/5'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <strong className="flex items-center gap-1.5 text-xs uppercase tracking-wider text-[var(--jm-text)]">
                    <ShieldCheck className={`h-4 w-4 ${preflight.passed === false ? 'text-rose-400' : 'text-emerald-400'}`} />
                    Preference Pre-Flight Validation
                  </strong>
                  <Pill tone={preflight.passed === false ? 'rose' : 'emerald'}>
                    {preflight.passed === false ? 'Preference Hold' : 'All Preferences Validated'}
                  </Pill>
                </div>
                <div className="grid gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
                  {preflightChecks.map((chk) => (
                    <div
                      key={chk.key}
                      className="rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5"
                    >
                      <div className="flex items-center justify-between gap-1 font-semibold">
                        <span className="text-[var(--jm-text)]">{chk.label}</span>
                        <Pill tone={chk.passed ? 'emerald' : 'rose'}>
                          {chk.passed ? 'Pass' : 'Blocked'}
                        </Pill>
                      </div>
                      <p className="mt-0.5 text-[11px] text-[var(--jm-muted)]">{chk.detail}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {(run.state === 'failed' || missingRequired.length > 0) && (
              <div className="rounded-xl border border-amber-500/35 bg-amber-500/5 p-3.5 text-xs space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <strong className="flex items-center gap-1.5 text-amber-400">
                    <AlertTriangle className="h-4 w-4" />
                    {run.state === 'failed'
                      ? 'Why This Inspection Failed'
                      : `Why Autopilot Paused (${missingRequired.length} Required Field${missingRequired.length === 1 ? '' : 's'} Needed)`}
                  </strong>
                  <div className="flex flex-wrap gap-2">
                    {openPanel && (
                      <button type="button" className="secondary text-xs" onClick={() => openPanel('Profile')}>
                        Update Profile Facts
                      </button>
                    )}
                    <button type="button" className="secondary text-xs" disabled={busy} onClick={reinspect}>
                      Retry Headless Scan
                    </button>
                  </div>
                </div>
                {run.reason && <p className="text-[var(--jm-text)]">{run.reason}</p>}
                {missingRequired.length > 0 && (
                  <p className="text-[var(--jm-muted)]">
                    Unfilled required controls:{' '}
                    <strong className="text-[var(--jm-text)]">
                      {missingRequired.map((f) => f.label).join(', ')}
                    </strong>
                    . Fill them in the review form below, click AI Draft Missing Answers, or save LinkedIn/Profile links in Profile.
                  </p>
                )}
              </div>
            )}

            {run.reason && <p className="subtle">{run.reason}</p>}
            <div className="flex flex-wrap items-center gap-3">
              <ExternalLink url={run.destination}>Open on employer site</ExternalLink>
              <a
                href={`${base}/resume`}
                className="text-xs font-semibold text-emerald-400 hover:underline"
              >
                Download Résumé PDF for this role
              </a>
              {run.state === 'approved' && !prog.is_submitted && (
                <button
                  type="button"
                  className="secondary text-xs"
                  onClick={() => setReceiptOpen((o) => !o)}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" /> Record Submitted Receipt (→ 100%)
                </button>
              )}
            </div>

            {receiptOpen && run.state === 'approved' && !prog.is_submitted && (
              <form
                onSubmit={recordSubmittedReceipt}
                className="space-y-2.5 rounded-xl border border-emerald-500/35 bg-emerald-500/5 p-3 text-xs"
              >
                <strong className="block text-[var(--jm-text)]">
                  Mark Submitted &amp; Verify Confirmation Receipt
                </strong>
                <div className="grid gap-2 sm:grid-cols-2">
                  <input
                    required
                    name="reference"
                    minLength={3}
                    placeholder="Confirmation code or reference (e.g. GH-89241)"
                    className="rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                  />
                  <select
                    name="source"
                    defaultValue="confirmation_page"
                    className="rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                  >
                    <option value="confirmation_page">Confirmation Page</option>
                    <option value="confirmation_email">Confirmation Email</option>
                  </select>
                </div>
                <textarea
                  required
                  name="excerpt"
                  rows={2}
                  placeholder="Paste confirmation message excerpt (e.g. Thank you for applying to GitLab...)"
                  className="w-full rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                />
                <div className="flex gap-2">
                  <button type="submit" disabled={busy}>
                    Confirm 100% Applied
                  </button>
                  <button type="button" className="secondary" onClick={() => setReceiptOpen(false)}>
                    Cancel
                  </button>
                </div>
              </form>
            )}

            <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong className="text-[var(--jm-text)]">Résumé Document Attached for Applying</strong>
                <Pill tone={run.resume_mode === 'uploaded' && run.uploaded_resume?.has_file ? 'emerald' : 'sky'}>
                  {run.resume_mode === 'uploaded'
                    ? run.uploaded_resume?.has_file
                      ? `Original Uploaded (${run.uploaded_resume.filename})`
                      : 'Original binary missing — RenderCV PDF fallback'
                    : run.resume_mode === 'studio_pdf'
                      ? 'Saved Résumé Studio PDF'
                      : 'Role-Tailored RenderCV PDF'}
                </Pill>
              </div>
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  size="sm"
                  variant={(run.resume_mode || 'uploaded') === 'uploaded' ? 'primary' : 'secondary'}
                  type="button"
                  disabled={busy}
                  onClick={() => updateResumeChoice('uploaded')}
                >
                  Use Uploaded Original PDF
                </ActionButton>
                <ActionButton
                  size="sm"
                  variant={run.resume_mode === 'tailored_pdf' ? 'primary' : 'secondary'}
                  type="button"
                  disabled={busy}
                  onClick={() => updateResumeChoice('tailored_pdf')}
                >
                  Use RenderCV Tailored PDF
                </ActionButton>
                {!!run.saved_resumes?.length && (
                  <select
                    aria-label="Choose saved Resume Studio version"
                    value={run.resume_mode === 'studio_pdf' ? (run.resume_document_id || '') : ''}
                    onChange={(e) => {
                      if (e.target.value) updateResumeChoice('studio_pdf', e.target.value);
                    }}
                    className="rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1 text-xs text-[var(--jm-text)]"
                  >
                    <option value="">Attach Saved Studio Version…</option>
                    {run.saved_resumes.map((doc) => (
                      <option key={doc.id} value={doc.id}>
                        {doc.title}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            </div>

            {run.state === 'approved' && <ApprovedAnswers key={run.id} runId={run.id} />}
            <div className="rounded-xl border border-emerald-500/30 bg-[var(--jm-elevated)] p-3.5 text-xs space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong className="flex items-center gap-1.5 text-[var(--jm-text)]">
                  <Activity className={`h-4 w-4 ${['queued', 'inspecting'].includes(run.state) ? 'text-amber-400 animate-pulse' : 'text-emerald-400'}`} />
                  Live Headless Browser Theater &amp; Form-Fill Stream
                </strong>
                <div className="flex flex-wrap items-center gap-2">
                  <Pill tone={['queued', 'inspecting'].includes(run.state) ? 'amber' : 'emerald'}>
                    {['queued', 'inspecting'].includes(run.state) ? 'Streaming Chromium Frames (900ms)' : 'Live Browser Trace Captured'}
                  </Pill>
                  {artifacts.includes('filled_live_page') && (
                    <Pill tone="lime">Auto-Filled DOM Verified</Pill>
                  )}
                </div>
              </div>
              <p className="text-[11px] text-[var(--jm-muted)]">
                Watch headless Chromium navigate, detect employer controls, type your verified answers, attach your résumé, and pause safely at the Submit button (strict read-only network guard blocks accidental submission).
              </p>
              {['queued', 'inspecting'].includes(run.state) && (
                <div className="overflow-hidden rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)]">
                  <img
                    src={`${base}/live-frame?t=${frameTick}`}
                    alt="Live streaming headless Chromium browser"
                  />
                </div>
              )}
            </div>
            <div className="review-layout">
              <div className="review-evidence space-y-3">
                {artifacts.length > 0 ? (
                  <>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <strong className="flex items-center gap-1.5 text-xs uppercase tracking-wider text-[var(--jm-muted)]">
                        <Eye className="h-3.5 w-3.5 text-emerald-400" /> Visual Headless Captures
                      </strong>
                      <div className="segmented" role="group" aria-label="Preview snapshot tab">
                        {artifacts.map((kind) => (
                          <button
                            key={kind}
                            type="button"
                            aria-pressed={activeArtifact === kind}
                            onClick={() => setArtifactTab(kind)}
                          >
                            {kind === 'filled_live_page'
                              ? 'Live Auto-Fill DOM'
                              : kind === 'live_page'
                                ? 'Live Employer Page'
                                : kind === 'fields'
                                  ? 'Field Inventory'
                                  : 'Pre-Fill Summary'}
                          </button>
                        ))}
                      </div>
                    </div>
                    {activeArtifact && (
                      <div className="overflow-hidden rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)]">
                        <img
                          loading="lazy"
                          src={`${base}/artifacts/${activeArtifact}?v=${run.review_version}&t=${frameTick}`}
                          alt={`${activeArtifact} screenshot`}
                        />
                      </div>
                    )}
                  </>
                ) : (
                  <p className="subtle">Visual browser screenshots appear here once headless inspection runs.</p>
                )}
              </div>
              {run.state === 'needs_approval' && (
                <form className="review-editor space-y-4" onSubmit={review}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3>Structured ATS Form Review</h3>
                    <Pill tone="sky">Grounded Copilot</Pill>
                  </div>
                  <p className="subtle">Fields are organized by section. Review dropdowns, contacts, and screening drafts before approving.</p>
                  {grouped.map((group) => (
                    <fieldset key={group.key} className="space-y-2.5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3">
                      <legend className="px-1.5 text-xs font-bold uppercase tracking-wider text-emerald-400">
                        {group.title} ({group.items.length})
                      </legend>
                      {group.items.map((field) => (
                        <label key={field.id} className="block space-y-1 text-xs">
                          <span className="flex flex-wrap items-center gap-1.5 font-medium text-[var(--jm-text)]">
                            <span>{field.label}{field.required ? ' *' : ''}</span>
                            {field.source && (
                              <Pill
                                tone={
                                  field.source === 'handoff_required'
                                    ? field.required
                                      ? 'rose'
                                      : 'neutral'
                                    : String(field.source).startsWith('ai_copilot')
                                      ? 'amber'
                                      : 'emerald'
                                }
                              >
                                {field.source === 'handoff_required' && !field.required
                                  ? 'Optional · Employer Site'
                                  : label(field.source)}
                              </Pill>
                            )}
                          </span>
                          {field.type === 'file' ? (
                            <span className="block rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-[11px] text-[var(--jm-muted)]">
                              {field.attachment_ready
                                ? `Auto-attach ${field.attachment_filename} via Chrome Companion (or download above).`
                                : `Upload ${field.attachment_filename || 'your résumé'} on employer site (re-upload PDF in Résumé Studio for auto-attach).`}
                            </span>
                          ) : ['password', 'hidden'].includes(field.type) || field.source === 'handoff_required' ? (
                            <span className="block text-[11px] text-[var(--jm-muted)]">
                              {field.source === 'handoff_required' && !field.required
                                ? 'Optional voluntary disclosure — does not block approval; complete on employer site only if desired.'
                                : 'Complete directly on employer site.'}
                            </span>
                          ) : field.options?.length ? (
                            <select
                              name={field.id}
                              key={`${field.id}:${run.answers?.[field.id] ?? ''}`}
                              defaultValue={run.answers?.[field.id] ?? ''}
                              className="w-full rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                            >
                              <option value="">-- Select option --</option>
                              {field.options.map((opt) => (
                                <option key={opt} value={opt}>
                                  {opt}
                                </option>
                              ))}
                            </select>
                          ) : field.type === 'textarea' ? (
                            <textarea
                              name={field.id}
                              rows={3}
                              maxLength={2000}
                              key={`${field.id}:${run.answers?.[field.id] ?? ''}`}
                              defaultValue={run.answers?.[field.id] ?? ''}
                            />
                          ) : (
                            <input
                              type={field.type === 'number' ? 'number' : field.type === 'email' ? 'email' : field.type === 'url' ? 'url' : field.type === 'tel' ? 'tel' : 'text'}
                              step={field.type === 'number' ? 'any' : undefined}
                              name={field.id}
                              maxLength={500}
                              key={`${field.id}:${run.answers?.[field.id] ?? ''}`}
                              defaultValue={run.answers?.[field.id] ?? ''}
                            />
                          )}
                        </label>
                      ))}
                    </fieldset>
                  ))}
                  <div className="toolbar">
                    <button type="submit" disabled={busy} value="approve">
                      Approve preview
                    </button>
                    <button type="submit" className="secondary" disabled={busy} value="reject">
                      Reject preview
                    </button>
                  </div>
                </form>
              )}
            </div>
            <details>
              <summary>Activity</summary>
              <ol>
                {run.audit?.map((entry, index) => (
                  <li key={index}>
                    {label(entry.event)} · {new Date(entry.at).toLocaleString()}
                  </li>
                ))}
              </ol>
            </details>
          </article>
        )}
      </>
    );
  }

  const visible = list.items?.filter((item) => !reviewOnly || item.state === 'needs_approval');

  return (
    <div className="space-y-4">
      <PanelBar
        title="Application Autopilot & Previews"
        description="Configure Autopilot vs Guided Review, watch live headless browser fills, and auto-reuse verified screening answers."
      >
        <ActionButton size="sm" loading={busy} onClick={runAutopilotSweep}>
          <Zap className="h-3.5 w-3.5" /> Run Autopilot Queue
        </ActionButton>
        <ActionButton
          size="sm"
          variant="secondary"
          loading={busy}
          onClick={() =>
            act(async () => {
              setStatus('');
              const res = await request('/api/dry-runs/recheck-paused', 'POST');
              await list.refresh();
              setStatus(`Re-evaluated ${res.checked} paused app(s): updated ${res.updated}, auto-approved ${res.approved}.`);
            })
          }
        >
          <Sparkles className="h-3.5 w-3.5" /> Auto-Resolve Paused Apps
        </ActionButton>
        <button type="button" className="secondary" disabled={busy || list.refreshing} onClick={() => act(list.refresh)}>
          <Icon name="refresh" /> Refresh
        </button>
      </PanelBar>

      <GlassCard className="p-4 space-y-3">
        <PreviewControl />
        <div>
          <p className="mb-2 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
            <Bot className="h-3.5 w-3.5 text-emerald-400" /> Execution Mode &amp; Final Submit Guard
          </p>
          <p className="mb-2 text-xs text-[var(--jm-muted)]">
            Autopilot automatically queues, inspects, drafts AI screening answers, and approves low-risk <code>DIRECT_ATS</code> jobs up to your daily limit (requires matches ≥ your Settings <code>min_match_score</code>). Final submission on external portals uses <strong>Chrome Companion</strong> so CAPTCHAs &amp; legal attestations stay safe.
          </p>
          <div className="option-card-grid">
            {MODES.map(([id, title, hint]) => (
              <button
                key={id}
                type="button"
                className="option-card"
                disabled={busy || !prefsRes.data}
                aria-pressed={currentMode === id}
                onClick={() => setAutomationMode(id)}
              >
                <strong>{title}</strong>
                <span className="subtle">{hint}</span>
              </button>
            ))}
          </div>
        </div>
      </GlassCard>

      <details className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3.5 text-xs">
        <summary className="cursor-pointer font-semibold text-[var(--jm-text)]">
          Reusable Screening Answer Bank ({savedAnswersRes.data?.answers?.length ?? 0} auto-saved answers)
        </summary>
        <div className="mt-3 space-y-2.5">
          <p className="text-[11px] text-[var(--jm-muted)]">
            Every non-sensitive screening answer you approve is auto-saved here and reused on future forms so Autopilot never pauses twice on the same question.
          </p>
          <form
            className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]"
            onSubmit={(e) => {
              e.preventDefault();
              act(async () => {
                await request('/api/dry-runs/saved-answers', 'PUT', {
                  question_label: newAnsLabel.trim(),
                  answer: newAnsValue.trim(),
                });
                setNewAnsLabel('');
                setNewAnsValue('');
                await savedAnswersRes.refresh();
                setStatus('Saved reusable screening answer.');
              });
            }}
          >
            <input
              required
              value={newAnsLabel}
              onChange={(e) => setNewAnsLabel(e.target.value)}
              placeholder="Question (e.g. How did you hear about this job?)"
              className="rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
            />
            <input
              required
              value={newAnsValue}
              onChange={(e) => setNewAnsValue(e.target.value)}
              placeholder="Saved answer (e.g. Company Careers Page)"
              className="rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
            />
            <ActionButton size="sm" type="submit" loading={busy}>
              Save Answer
            </ActionButton>
          </form>
          {!!savedAnswersRes.data?.answers?.length && (
            <ul className="max-h-44 space-y-1.5 overflow-y-auto">
              {savedAnswersRes.data.answers.map((item) => (
                <li
                  key={item.question_key}
                  className="flex items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5"
                >
                  <div className="min-w-0">
                    <div className="truncate font-medium text-[var(--jm-text)]">{item.question_label}</div>
                    <div className="truncate text-[11px] text-emerald-400">{item.answer}</div>
                  </div>
                  <button
                    type="button"
                    className="quiet text-[11px]"
                    disabled={busy}
                    onClick={() =>
                      act(async () => {
                        await request(`/api/dry-runs/saved-answers/${encodeURIComponent(item.question_key)}`, 'DELETE');
                        await savedAnswersRes.refresh();
                      })
                    }
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </details>

      <div className="segmented" role="group" aria-label="Preview filter">
        <button type="button" aria-pressed={!reviewOnly} onClick={() => setReviewOnly(false)}>
          All previews
        </button>
        <button type="button" aria-pressed={reviewOnly} onClick={() => setReviewOnly(true)}>
          Needs review
        </button>
      </div>

      <Feedback error={error || list.loadError} status={status} />
      {list.items === null && !list.loadError && <p role="status">Loading dry runs…</p>}
      {visible?.length === 0 && (
        <EmptyState icon="reviews" title={reviewOnly ? 'Nothing awaiting review' : 'No previews yet'}>
          {!reviewOnly && 'Run Autopilot Queue above or queue a preview from an eligible DIRECT_ATS match.'}
        </EmptyState>
      )}
      {!!visible?.length && (
        <ul className="record-list">
          {visible.map((item) => (
            <li className="record-row" key={item.id}>
              <div className="role-heading w-full">
                <CompanyMark company={item.company} />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="company">{item.company}</p>
                    {item.ats_type && <Pill tone="neutral">{item.ats_type}</Pill>}
                    <Pill tone={(item.progress_pct ?? 0) >= 85 ? 'emerald' : (item.progress_pct ?? 0) >= 50 ? 'sky' : 'amber'}>
                      {item.progress_pct ?? 15}% done
                    </Pill>
                    <Pill tone="neutral">Form {item.form_pct ?? 0}%</Pill>
                  </div>
                  <h3>{item.title}</h3>
                  <progress className="jm-progress" value={item.progress_pct ?? 15} max={100} />
                  <p className="subtle">
                    {item.current_stage || item.reason || label(item.state)}
                    {item.fillable_total > 0 && ` · ${item.fillable_answered}/${item.fillable_total} fields pre-filled`}
                  </p>
                </div>
              </div>
              <Badge value={item.is_submitted ? 'applied' : item.state} />
              <div className="flex flex-wrap items-center gap-1.5">
                {openWatch && (
                  <button type="button" className="secondary" onClick={() => openWatch(item.id)}>
                    <Eye className="inline h-3.5 w-3.5 mr-1" /> Watch Live
                  </button>
                )}
                <button type="button" className="secondary" onClick={() => select(item)}>
                  Preview &amp; Activity <Icon name="arrow" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
