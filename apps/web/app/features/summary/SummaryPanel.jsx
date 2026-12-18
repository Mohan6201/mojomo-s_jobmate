import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Cpu,
  Eye,
  Layers,
  Mail,
  Pause,
  Play,
  Radar,
  SlidersHorizontal,
  Sparkles,
  TrendingUp,
  Zap,
} from 'lucide-react';
import { ActionButton, GlassCard, Pill, SkeletonBlock } from '../../components/ui';
import { label, request, useAction, useLiveResource } from '../../lib/client';
import Icon from '../../components/workspace-icon';
import { Badge, FitScore, listingLocation } from '../../components/workspace-ui';

const dateTime = new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'Asia/Kolkata',
});

const timeOnly = new Intl.DateTimeFormat('en-IN', {
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
  timeZone: 'Asia/Kolkata',
});

const RUN_STATE_TONE = {
  queued: 'sky',
  inspecting: 'amber',
  needs_approval: 'amber',
  approved: 'emerald',
  applied: 'emerald',
  rejected: 'neutral',
  failed: 'rose',
};

const WORKER_PHASE_TONE = {
  enqueued: 'emerald',
  completed_run: 'emerald',
  synced: 'emerald',
  tailoring: 'lime',
  inspecting: 'amber',
  rendering_preview: 'sky',
  polling_board: 'sky',
  watching: 'emerald',
  standby: 'neutral',
  paused: 'amber',
  cap_reached: 'amber',
  blocked: 'rose',
  error: 'rose',
  board_retry: 'amber',
};

function formatTimeSafe(value) {
  if (!value) return 'just now';
  try {
    return timeOnly.format(new Date(value)) + ' IST';
  } catch {
    return String(value);
  }
}

export default function SummaryPanel({ openPanel, openWatch, watchRefreshKey }) {
  const [feedMode, setFeedMode] = useState('profile');
  const [runFilter, setRunFilter] = useState('all');
  const [feedFilter, setFeedFilter] = useState('all');
  const [showAllReady, setShowAllReady] = useState(false);
  const [showAllBlockers, setShowAllBlockers] = useState(false);
  const [opStatus, setOpStatus] = useState('');
  const [autoStatus, setAutoStatus] = useState('');
  const [blockerDrafts, setBlockerDrafts] = useState({});
  const [decisionDrafts, setDecisionDrafts] = useState({});
  const { busy: opBusy, error: opError, act: opAct } = useAction();
  const { busy: autoBusy, error: autoError, act: autoAct } = useAction();
  const blockersRes = useLiveResource('/api/dry-runs/blockers', {
    key: 'blockers',
    scopes: ['application_dry_runs'],
    fallbackInterval: 12000,
  });
  const agentRuns = useLiveResource('/api/agents/runs?limit=4', {
    key: 'runs',
    scopes: ['agent_runs', 'jobs'],
    fallbackInterval: 25000,
  });
  const { data: summary, loadError, refreshing, live, refresh } = useLiveResource('/api/summary', {
    scopes: [
      'jobs',
      'job_observations',
      'job_matches',
      'job_routes',
      'application_dry_runs',
      'application_tracking_events',
      'tracked_applications',
      'preferences',
      'profile_revisions',
      'ingestion_status',
      'worker_telemetry',
      'agent_runs',
      'security_audit_logs',
      'notification_deliveries',
      'owner',
    ],
    fallbackInterval: 5000,
  });

  const refreshButton = (
    <button type="button" className="secondary" disabled={refreshing} onClick={refresh}>
      {refreshing ? 'Refreshing…' : 'Refresh now'}
    </button>
  );

  useEffect(() => {
    if (!watchRefreshKey) return;
    refresh();
    blockersRes.refresh();
  }, [watchRefreshKey]);

  if (!summary) {
    return loadError ? (
      <>
        <p role="alert">{loadError}</p>
        {refreshButton}
      </>
    ) : (
      <div className="space-y-4" role="status" aria-label="Loading summary">
        <SkeletonBlock className="h-44 w-full" />
        <SkeletonBlock className="h-24 w-full" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <SkeletonBlock className="h-32" />
          <SkeletonBlock className="h-32" />
          <SkeletonBlock className="h-32" />
          <SkeletonBlock className="h-32" />
        </div>
      </div>
    );
  }

  const profile = summary.profile_snapshot || {};
  const brain = summary.career_brain || {};
  const pendingDecisions = Array.isArray(summary.pending_decisions) ? summary.pending_decisions : [];
  const roleProfile = summary.role_profile || {};
  const actionableBlockers = Array.isArray(blockersRes.data?.actionable_blockers)
    ? blockersRes.data.actionable_blockers
    : (blockersRes.items || []).filter((b) => !b.sensitive);
  const handoffOnly = Array.isArray(blockersRes.data?.handoff_only)
    ? blockersRes.data.handoff_only
    : (blockersRes.items || []).filter((b) => b.sensitive);
  const funnel = summary.funnel || {};
  const sources = summary.source_breakdown || [];
  const topMatches = summary.top_matches || [];
  const recentListings = summary.recent_listings || [];
  const autopilot = summary.autopilot_live || {};
  const mode = autopilot.automation_mode || 'review';
  const isAutopilot = mode === 'autopilot';
  const workers = autopilot.workers || [];
  const pipelineRuns = autopilot.pipeline_runs || [];
  const readyToSubmit = pipelineRuns.filter(
    (r) =>
      r.clean_ready ??
      (r.state === 'approved' &&
        r.tracked_state !== 'applied' &&
        !(r.reason || '').toLowerCase().startsWith('autopilot paused'))
  );
  const readyToSubmitCount = autopilot.ready_to_submit_count ?? readyToSubmit.length;
  const skippedDiagnostics = autopilot.skipped_diagnostics || [];
  const backgroundFeed = autopilot.background_feed || [];
  const integrations = summary.integrations_health || {};
  const llmHealth = integrations.llm || {};
  const gmailHealth = integrations.gmail || {};
  const runCounts = autopilot.dry_run_counts || {};
  const filteredPipelineRuns = pipelineRuns.filter((r) => {
    const effective = r.tracked_state === 'applied' ? 'applied' : r.state;
    if (runFilter === 'ready') return r.clean_ready || (effective === 'approved' && !r.stale_paused);
    if (runFilter === 'review') return effective === 'needs_approval' || Boolean(r.stale_paused);
    if (runFilter === 'failed') return effective === 'failed';
    if (runFilter === 'live') return effective === 'queued' || effective === 'inspecting';
    return true;
  });
  const filteredFeed = backgroundFeed.filter((ev) => {
    if (feedFilter === 'all') return true;
    const cat = ev.category || (ev.kind === 'board_sync' ? 'boards' : ev.kind === 'alert' ? 'inbox' : 'application');
    return cat === feedFilter;
  });
  const visibleBlockers = showAllBlockers ? actionableBlockers : actionableBlockers.slice(0, 4);
  const visibleReady = showAllReady ? readyToSubmit : readyToSubmit.slice(0, 4);
  const showThresholdHint =
    isAutopilot &&
    !autopilot.previews_paused &&
    autopilot.employer_ats_enabled &&
    (autopilot.direct_ats_ready_count ?? 0) === 0 &&
    (autopilot.best_live_score ?? 0) < (autopilot.min_match_score ?? 75);

  return (
    <>
      {loadError && <p role="alert">Refresh failed. {loadError}</p>}

      <section className="overview-hero" aria-labelledby="briefing-title">
        <img src="/workspace/images/radar-hero.jpg" alt="" className="hero-bg-art" />
        <div className="hero-scrim" aria-hidden="true" />
        <div className="briefing">
          <div className="flex flex-wrap items-center gap-2">
            <p className="briefing-date">
              {new Intl.DateTimeFormat('en-IN', {
                weekday: 'long',
                day: 'numeric',
                month: 'long',
                timeZone: 'Asia/Kolkata',
              }).format(new Date(summary.as_of))}
            </p>
            {roleProfile.domain_label && (
              <Pill tone="lime">Adaptive Radar: {roleProfile.domain_label}</Pill>
            )}
            <Pill
              tone={
                isAutopilot
                  ? autopilot.previews_paused
                    ? 'amber'
                    : 'emerald'
                  : mode === 'review'
                    ? 'sky'
                    : 'neutral'
              }
            >
              <Zap className="h-3 w-3" />
              {isAutopilot
                ? autopilot.previews_paused
                  ? 'Autopilot Paused'
                  : 'Autopilot Live'
                : mode === 'review'
                  ? 'Guided Review'
                  : 'Notify Only'}
            </Pill>
          </div>
          <h2 id="briefing-title">
            {profile.name ? `${profile.name.split(/\s+/)[0]}, your job pipeline` : 'Track every opening in one place'}
          </h2>
          <p className="briefing-caption">
            {profile.has_profile
              ? `${summary.preferred_match_count ?? 0} role matches and ${summary.skill_match_count ?? 0} skill-aligned openings across ${summary.active_job_count ?? 0} active jobs.`
              : 'Approve your résumé profile and preferences to rank openings against your skills.'}
          </p>
          {profile.has_profile && (
            <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
              {profile.resume_filename && <Pill tone="neutral">Résumé: {profile.resume_filename}</Pill>}
              {brain.primary_cloud && <Pill tone="sky">Primary Cloud: {brain.primary_cloud}</Pill>}
              <Pill tone="emerald">{profile.skill_count ?? 0} verified skills</Pill>
              {profile.experience_years && <Pill tone="neutral">{profile.experience_years} yrs exp</Pill>}
              {profile.target_roles?.length > 0 && (
                <Pill tone="neutral">{profile.target_roles.length} target roles</Pill>
              )}
              {profile.locations?.length > 0 && (
                <Pill tone="neutral">{profile.locations.slice(0, 2).join(', ')}</Pill>
              )}
              {brain.notice_days != null && (
                <Pill tone="neutral">
                  Notice: {brain.notice_days === 0 ? 'Immediate (0d)' : `${brain.notice_days}d`}
                </Pill>
              )}
            </div>
          )}
          <div className="toolbar">
            <button
              type="button"
              className="hero-action"
              onClick={() => openPanel('Matches', { scope: profile.target_roles?.length ? 'preferred' : 'all' })}
            >
              Browse profile matches <Icon name="arrow" />
            </button>
            <button type="button" className="secondary" onClick={() => openPanel('Profile')}>
              Review résumé &amp; profile
            </button>
          </div>
        </div>
        <div className="briefing-queue">
          <div className="space-y-1.5">
            <div>
              <strong>{readyToSubmitCount}</strong>{' '}
              {readyToSubmitCount === 1 ? 'verified app' : 'verified apps'} ready to submit
            </div>
            <div className="text-xs text-[var(--jm-muted)]">
              <strong>{summary.awaiting_review_count}</strong>{' '}
              {summary.awaiting_review_count === 1 ? 'preview' : 'previews'} awaiting review
            </div>
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" className="quiet" onClick={() => openPanel('Dry runs')}>
              Open previews <Icon name="arrow" />
            </button>
          </div>
        </div>
      </section>

      {!profile.has_profile && (
        <GlassCard className="mb-5 border-emerald-500/35 p-4" aria-label="Workspace quick-start onboarding">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-[var(--jm-text)]">Activate Your Private Workspace</h3>
              <p className="text-xs text-[var(--jm-muted)]">
                Your isolated workspace is ready. Complete these 3 steps to start live ATS scoring and Autopilot form pre-fills.
              </p>
            </div>
            <Pill tone="emerald">Isolated Workspace</Pill>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs">
              <strong className="text-[var(--jm-text)]">1. Upload &amp; Approve Résumé</strong>
              <p className="mt-1 text-[11px] text-[var(--jm-muted)]">Parse verified skills, experience, and contact details without hallucinated edits.</p>
              <ActionButton size="sm" variant="secondary" type="button" className="mt-2.5" onClick={() => openPanel('Profile')}>
                Open Profile
              </ActionButton>
            </div>
            <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs">
              <strong className="text-[var(--jm-text)]">2. Target Roles &amp; Mode Rules</strong>
              <p className="mt-1 text-[11px] text-[var(--jm-muted)]">Lock Hybrid/Onsite/Remote preferences, minimum match score, and daily caps.</p>
              <ActionButton size="sm" variant="secondary" type="button" className="mt-2.5" onClick={() => openPanel('Settings')}>
                Open Preferences
              </ActionButton>
            </div>
            <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs">
              <strong className="text-[var(--jm-text)]">3. Connect Gmail / Alerts &amp; LLM</strong>
              <p className="mt-1 text-[11px] text-[var(--jm-muted)]">Optional: stream job alerts &amp; OTP codes via Gmail OAuth and connect Gemini/LLM.</p>
              <ActionButton size="sm" variant="secondary" type="button" className="mt-2.5" onClick={() => openPanel('Settings')}>
                Open Integrations
              </ActionButton>
            </div>
          </div>
        </GlassCard>
      )}

      {(pendingDecisions.length > 0 || actionableBlockers.length > 0 || handoffOnly.length > 0) && (
        <GlassCard className="mb-5 border-amber-500/35 bg-amber-500/5 p-4" aria-label="Career Brain and pending decisions">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-amber-400" />
              <h3 className="text-sm font-bold text-[var(--jm-text)]">
                What Needs Your Decision Now ({pendingDecisions.length + actionableBlockers.length})
              </h3>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {actionableBlockers.length > 4 && (
                <button
                  type="button"
                  className="quiet text-xs"
                  onClick={() => setShowAllBlockers((v) => !v)}
                >
                  {showAllBlockers ? 'Show top 4' : `Show all (${actionableBlockers.length})`}
                </button>
              )}
              <button type="button" className="quiet text-xs" onClick={() => openPanel('Dry runs')}>
                Open Review Queue →
              </button>
            </div>
          </div>

          {pendingDecisions.length > 0 && (
            <div className="mb-3 grid gap-3 md:grid-cols-2">
              {pendingDecisions.map((dec) => {
                const draftVal = decisionDrafts[dec.id] || '';
                return (
                  <div
                    key={dec.id}
                    className="flex flex-col justify-between gap-2.5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] p-3"
                  >
                    <div>
                      <div className="mb-1 flex flex-wrap items-center gap-1.5">
                        <Pill tone={dec.priority === 'high' ? 'amber' : 'sky'}>
                          {dec.priority === 'high' ? 'Résumé Cascade' : '1-Time Setup'}
                        </Pill>
                        <span className="text-xs font-bold text-[var(--jm-text)]">{dec.title}</span>
                      </div>
                      <p className="text-[11px] text-[var(--jm-muted)]">{dec.prompt}</p>
                      {Array.isArray(dec.suggested_roles) && dec.suggested_roles.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {dec.suggested_roles.map((r) => (
                            <Pill key={r} tone="lime">{r}</Pill>
                          ))}
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {Array.isArray(dec.presets) &&
                        dec.presets.map((preset) => (
                          <ActionButton
                            key={preset.value}
                            size="sm"
                            variant="secondary"
                            loading={autoBusy}
                            onClick={() =>
                              autoAct(async () => {
                                const res = await request('/api/summary/resolve-decision', 'POST', {
                                  decision_id: dec.id,
                                  action: 'apply',
                                  value: preset.value,
                                });
                                setAutoStatus(res.detail || 'Saved decision.');
                                await Promise.all([refresh(), blockersRes.refresh()]);
                              })
                            }
                          >
                            {preset.label}
                          </ActionButton>
                        ))}
                      {dec.id === 'salary_expectation' && (
                        <>
                          <input
                            type="text"
                            value={draftVal}
                            onChange={(e) => setDecisionDrafts((p) => ({ ...p, [dec.id]: e.target.value }))}
                            placeholder="e.g. INR 1600000 or 16 LPA"
                            className="min-w-[9rem] flex-1 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                          />
                          <ActionButton
                            size="sm"
                            loading={autoBusy}
                            disabled={!draftVal.trim()}
                            onClick={() =>
                              autoAct(async () => {
                                const res = await request('/api/summary/resolve-decision', 'POST', {
                                  decision_id: dec.id,
                                  action: 'apply',
                                  value: draftVal.trim(),
                                });
                                setAutoStatus(res.detail || 'Saved expectation.');
                                await Promise.all([refresh(), blockersRes.refresh()]);
                              })
                            }
                          >
                            Save
                          </ActionButton>
                        </>
                      )}
                      {dec.id === 'missing_resume_file' ? (
                        <ActionButton size="sm" variant="secondary" onClick={() => openPanel('Profile')}>
                          {dec.action_label || 'Upload in Profile'}
                        </ActionButton>
                      ) : !dec.presets ? (
                        <>
                          <ActionButton
                            size="sm"
                            loading={autoBusy}
                            onClick={() =>
                              autoAct(async () => {
                                const res = await request('/api/summary/resolve-decision', 'POST', {
                                  decision_id: dec.id,
                                  action: 'apply',
                                  value: draftVal,
                                });
                                setAutoStatus(res.detail || 'Applied update.');
                                await Promise.all([refresh(), blockersRes.refresh()]);
                              })
                            }
                          >
                            {dec.action_label || 'Apply'}
                          </ActionButton>
                          {dec.dismiss_label && (
                            <ActionButton
                              size="sm"
                              variant="secondary"
                              loading={autoBusy}
                              onClick={() =>
                                autoAct(async () => {
                                  const res = await request('/api/summary/resolve-decision', 'POST', {
                                    decision_id: dec.id,
                                    action: 'dismiss',
                                    value: '',
                                  });
                                  setAutoStatus(res.detail || 'Dismissed.');
                                  await refresh();
                                })
                              }
                            >
                              {dec.dismiss_label}
                            </ActionButton>
                          )}
                        </>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {visibleBlockers.length > 0 && (
            <div className="grid gap-3 md:grid-cols-2">
              {visibleBlockers.map((blk) => {
                const draft = blockerDrafts[blk.question_key] ?? blk.suggested_answer ?? '';
                const useTextarea = blk.type === 'textarea' || draft.length > 90;
                return (
                  <div
                    key={blk.question_key}
                    className="flex flex-col justify-between gap-2.5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] p-3"
                  >
                    <div>
                      <div className="mb-1 flex flex-wrap items-center gap-1.5">
                        <Pill tone="amber">
                          Unblocks {blk.affected_count} app{blk.affected_count > 1 ? 's' : ''}
                        </Pill>
                        {blk.needs_ai_review && <Pill tone="sky">AI Draft Ready — Review</Pill>}
                        <span className="text-[11px] text-[var(--jm-muted)]">{blk.companies.slice(0, 3).join(', ')}</span>
                      </div>
                      <p className="text-xs font-semibold text-[var(--jm-text)]">{blk.question_label}</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {blk.options && blk.options.length > 0 ? (
                        <select
                          value={draft}
                          onChange={(e) => setBlockerDrafts((p) => ({ ...p, [blk.question_key]: e.target.value }))}
                          className="min-w-[10rem] flex-1 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                        >
                          <option value="">Select verified answer…</option>
                          {blk.options.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>
                      ) : useTextarea ? (
                        <textarea
                          rows={3}
                          value={draft}
                          onChange={(e) => setBlockerDrafts((p) => ({ ...p, [blk.question_key]: e.target.value }))}
                          placeholder="Review or refine verified reusable answer…"
                          className="min-w-[12rem] flex-1 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                        />
                      ) : (
                        <input
                          type="text"
                          value={draft}
                          onChange={(e) => setBlockerDrafts((p) => ({ ...p, [blk.question_key]: e.target.value }))}
                          placeholder="Enter reusable verified answer…"
                          className="min-w-[10rem] flex-1 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                        />
                      )}
                      <ActionButton
                        size="sm"
                        loading={autoBusy}
                        disabled={!draft.trim()}
                        onClick={() =>
                          autoAct(async () => {
                            setAutoStatus('');
                            const res = await request('/api/dry-runs/blockers/resolve', 'POST', {
                              question_label: blk.question_label,
                              answer: draft.trim(),
                            });
                            setAutoStatus(
                              `Saved "${blk.question_label.slice(0, 36)}…" · updated ${res.updated}, auto-approved ${res.approved} app(s).`
                            );
                            await Promise.all([refresh(), blockersRes.refresh()]);
                          })
                        }
                      >
                        {blk.needs_ai_review ? 'Approve & Unblock' : 'Save & Unblock'} {blk.affected_count}
                      </ActionButton>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {handoffOnly.length > 0 && (
            <p className="mt-2.5 text-[11px] text-[var(--jm-muted)]">
              {handoffOnly.length} optional EEO / demographic disclosure{handoffOnly.length > 1 ? 's' : ''} ({handoffOnly.slice(0, 3).map((h) => h.question_label).join(', ')}) remain employer-site handoff-only by policy.
            </p>
          )}
        </GlassCard>
      )}

      <GlassCard
        className={`mb-5 p-4 ${isAutopilot && !autopilot.previews_paused ? 'border-emerald-500/35' : ''}`}
        aria-label="Live Autopilot mission control"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-2.5">
            <div
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
                isAutopilot && !autopilot.previews_paused
                  ? 'bg-emerald-500/15 text-emerald-400'
                  : 'bg-[var(--jm-elevated)] text-[var(--jm-muted)]'
              }`}
            >
              <Zap className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-bold text-[var(--jm-text)]">
                  Autopilot Live Monitor &amp; Background Activity
                </h3>
                <Pill tone={live ? 'emerald' : 'amber'}>
                  <span className={live ? 'sync-dot live' : 'sync-dot'} aria-hidden="true"></span>
                  {live ? 'Real-time stream' : '5s polling'}
                </Pill>
                <Pill tone="neutral">
                  ATS Cap {autopilot.today_used ?? 0}/{autopilot.daily_limit ?? 5} today
                </Pill>
                <Pill tone="neutral">
                  Min score {autopilot.min_match_score ?? 70}% · Best fit {autopilot.best_live_score ?? 0}%
                </Pill>
                <Pill tone={(autopilot.direct_ats_ready_count ?? 0) > 0 ? 'emerald' : 'neutral'}>
                  {autopilot.direct_ats_ready_count ?? 0} DIRECT_ATS ready
                </Pill>
              </div>
              <p className="mt-0.5 text-xs text-[var(--jm-muted)]">
                {isAutopilot
                  ? 'Autopilot scans every 15s for verified DIRECT_ATS openings, inspects forms, drafts answers, and stages approved autofills for Chrome Companion.'
                  : 'Switch Automation Mode to Autopilot in Settings or Dry runs to queue and inspect matching DIRECT_ATS applications automatically.'}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <ActionButton
              size="sm"
              loading={autoBusy}
              onClick={() =>
                autoAct(async () => {
                  setAutoStatus('');
                  const res = await request('/api/dry-runs/autopilot-sweep?limit=3', 'POST');
                  await refresh();
                  setAutoStatus(
                    res.queued > 0
                      ? `Autopilot queued ${res.queued} eligible DIRECT_ATS application(s).`
                      : res.reason || 'Sweep finished: 0 new eligible DIRECT_ATS matches above threshold.'
                  );
                })
              }
            >
              <Sparkles className="h-3.5 w-3.5" /> Run Sweep Now
            </ActionButton>
            <ActionButton
              size="sm"
              variant="secondary"
              loading={autoBusy}
              onClick={() =>
                autoAct(async () => {
                  setAutoStatus('');
                  const nextPaused = !autopilot.previews_paused;
                  await request('/api/dry-runs/control', 'PUT', { paused: nextPaused });
                  await refresh();
                  setAutoStatus(nextPaused ? 'Autopilot queue paused.' : 'Autopilot queue resumed.');
                })
              }
            >
              {autopilot.previews_paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
              {autopilot.previews_paused ? 'Resume Queue' : 'Pause Queue'}
            </ActionButton>
            {!isAutopilot && (
              <ActionButton
                size="sm"
                variant="secondary"
                loading={autoBusy}
                onClick={() =>
                  autoAct(async () => {
                    setAutoStatus('');
                    const prefs = await request('/api/preferences');
                    await request('/api/preferences', 'PUT', {
                      ...prefs,
                      automation_mode: 'autopilot',
                      approval_required: false,
                    });
                    await refresh();
                    setAutoStatus('Automation mode switched to Autopilot.');
                  })
                }
              >
                Enable Autopilot
              </ActionButton>
            )}
          </div>
        </div>

        {(autoError || autoStatus) && (
          <p
            role={autoError ? 'alert' : 'status'}
            className={`mt-2 text-xs ${autoError ? 'text-rose-400' : 'text-emerald-400'}`}
          >
            {autoError || autoStatus}
          </p>
        )}

        {showThresholdHint && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3.5 py-2.5 text-xs">
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
              <div className="text-[var(--jm-text)]">
                <strong>Autopilot is ON and scanning, but 0 jobs are queued yet:</strong> your{' '}
                <strong>Min match score is {autopilot.min_match_score}%</strong> while current live matches peak at{' '}
                <strong>{autopilot.best_live_score ?? 0}%</strong> ({autopilot.score_45_plus_count ?? 0} live jobs score
                45%+).
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {(autopilot.score_45_plus_count ?? 0) > 0 && (
                <ActionButton
                  size="sm"
                  loading={autoBusy}
                  onClick={() =>
                    autoAct(async () => {
                      setAutoStatus('Updating threshold to 50% and rebuilding matches & routes…');
                      const prefs = await request('/api/preferences');
                      await request('/api/preferences', 'PUT', { ...prefs, min_match_score: 50 });
                      let cursor = 0;
                      do {
                        const page = await request('/api/matches/rebuild?after_id=' + cursor, 'POST');
                        cursor = page.next_after_id;
                      } while (cursor != null);
                      const swept = await request('/api/dry-runs/autopilot-sweep?limit=3', 'POST');
                      await refresh();
                      setAutoStatus(
                        swept.queued > 0
                          ? `Threshold set to 50% and queued ${swept.queued} DIRECT_ATS application(s).`
                          : 'Threshold set to 50% and routes rebuilt. Check Matches for DIRECT_ATS candidates.'
                      );
                    })
                  }
                >
                  Set 50% threshold &amp; sweep
                </ActionButton>
              )}
              <ActionButton size="sm" variant="secondary" onClick={() => openPanel('Settings')}>
                <SlidersHorizontal className="h-3.5 w-3.5" /> Open Settings
              </ActionButton>
            </div>
          </div>
        )}

        <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
          {workers.length === 0 ? (
            <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2.5 text-xs text-[var(--jm-muted)] sm:col-span-2">
              Waiting for background workers (`dry-run-autopilot`, `ingestion-boards`) to report initial heartbeat…
            </div>
          ) : (
            workers.map((w) => (
              <div
                key={w.worker_name}
                className="flex items-start justify-between gap-2.5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2.5 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 font-semibold text-[var(--jm-text)]">
                    <Cpu className="h-3.5 w-3.5 shrink-0 text-lime-400" />
                    <span>
                      {w.worker_name === 'dry-run-autopilot'
                        ? 'Autopilot & Dry-Run Worker'
                        : 'Job Board Ingestion Worker'}
                    </span>
                  </div>
                  <p className="mt-1 text-[var(--jm-muted)]">{w.headline || 'Running'}</p>
                  <p className="mt-0.5 text-[11px] text-[var(--jm-muted)]">
                    Heartbeat: {formatTimeSafe(w.updated_at)}
                  </p>
                </div>
                <Pill tone={WORKER_PHASE_TONE[w.phase] || 'neutral'}>{label(w.phase)}</Pill>
              </div>
            ))
          )}
        </div>

        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4" aria-label="Integrations and Career Brain health">
          <button
            type="button"
            onClick={() => openPanel('Settings')}
            className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-left text-xs transition hover:border-[var(--jm-accent)]"
          >
            <div className="flex items-center justify-between gap-1.5">
              <span className="font-semibold text-[var(--jm-text)]">LLM Engine</span>
              <Pill tone={!llmHealth.configured ? 'rose' : llmHealth.quota_risk ? 'amber' : 'emerald'}>
                {!llmHealth.configured ? 'Unset' : llmHealth.quota_risk ? '429 Risk' : 'Ready'}
              </Pill>
            </div>
            <p className="mt-1 truncate text-[11px] text-[var(--jm-muted)]">
              {llmHealth.configured ? `${llmHealth.provider}/${llmHealth.model}` : 'Configure Gemini / LLM in Settings'}
            </p>
          </button>

          <button
            type="button"
            onClick={() => openPanel('Settings')}
            className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-left text-xs transition hover:border-[var(--jm-accent)]"
          >
            <div className="flex items-center justify-between gap-1.5">
              <span className="font-semibold text-[var(--jm-text)]">Gmail Alerts</span>
              <Pill tone={gmailHealth.configured ? 'emerald' : 'neutral'}>
                {gmailHealth.configured ? `${gmailHealth.parsed_jobs ?? 0}/${gmailHealth.inbox_total ?? 0}` : 'Off'}
              </Pill>
            </div>
            <p className="mt-1 truncate text-[11px] text-[var(--jm-muted)]">
              {gmailHealth.configured
                ? `${gmailHealth.parsed_jobs ?? 0} parsed jobs${gmailHealth.pending_naukri_zero ? ` · ${gmailHealth.pending_naukri_zero} historical Naukri @ 0` : ''}`
                : 'Connect Gmail OAuth / App Password'}
            </p>
          </button>

          <button
            type="button"
            onClick={() => openPanel('Settings')}
            className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-left text-xs transition hover:border-[var(--jm-accent)]"
          >
            <div className="flex items-center justify-between gap-1.5">
              <span className="font-semibold text-[var(--jm-text)]">Channels &amp; Ext</span>
              <Pill
                tone={
                  integrations.telegram?.configured || integrations.whatsapp?.configured || integrations.extension_connected
                    ? 'emerald'
                    : 'neutral'
                }
              >
                {[
                  integrations.telegram?.configured && 'TG',
                  integrations.whatsapp?.configured && 'WA',
                  integrations.extension_connected && 'Ext',
                ]
                  .filter(Boolean)
                  .join(' · ') || 'None'}
              </Pill>
            </div>
            <p className="mt-1 truncate text-[11px] text-[var(--jm-muted)]">
              TG {integrations.telegram?.configured ? 'on' : 'off'} · WA {integrations.whatsapp?.configured ? 'on' : 'off'} · Chrome {integrations.extension_connected ? 'paired' : 'unpaired'}
            </p>
          </button>

          <button
            type="button"
            onClick={() => openPanel('Profile')}
            className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-left text-xs transition hover:border-[var(--jm-accent)]"
          >
            <div className="flex items-center justify-between gap-1.5">
              <span className="font-semibold text-[var(--jm-text)]">Career Brain Assets</span>
              <Pill tone={(integrations.tailored_resume_count ?? 0) > 0 ? 'emerald' : 'amber'}>
                {integrations.tailored_resume_count ?? 0} tailored
              </Pill>
            </div>
            <p className="mt-1 truncate text-[11px] text-[var(--jm-muted)]">
              {integrations.outreach_draft_count ?? 0} outreach · LinkedIn {integrations.linkedin_audit_at ? 'synced' : 'pending'}
            </p>
          </button>
        </div>

        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          <div className="min-w-0 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3">
            <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
              <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> Per-Application Live Status
              </h4>
              <div className="flex flex-wrap gap-1.5 text-[11px]">
                {[
                  ['all', `All ${pipelineRuns.length}`],
                  ['ready', `Ready ${readyToSubmit.length}`],
                  ['review', `Review ${runCounts.needs_approval ?? 0}`],
                  ['failed', `Failed ${runCounts.failed ?? 0}`],
                ].map(([key, caption]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setRunFilter(key)}
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold transition ${
                      runFilter === key
                        ? 'bg-[var(--jm-accent)] text-black'
                        : 'border border-[var(--jm-border)] bg-[var(--jm-surface)] text-[var(--jm-muted)]'
                    }`}
                  >
                    {caption}
                  </button>
                ))}
                {(runCounts.needs_approval ?? 0) > 0 && (
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    loading={autoBusy}
                    onClick={() =>
                      autoAct(async () => {
                        const res = await request('/api/dry-runs/recheck-paused', 'POST');
                        await refresh();
                        setAutoStatus(`Re-evaluated ${res.checked} paused app(s): updated ${res.updated}, auto-approved ${res.approved}.`);
                      })
                    }
                  >
                    Resolve Paused
                  </ActionButton>
                )}
              </div>
            </div>
            {filteredPipelineRuns.length === 0 ? (
              <p className="py-4 text-center text-xs text-[var(--jm-muted)]">
                {pipelineRuns.length === 0
                  ? 'No application dry-runs queued yet. Click Run Sweep Now or queue from Matches.'
                  : 'No runs match this filter.'}
              </p>
            ) : (
              <ul className="max-h-72 space-y-2 overflow-y-auto pr-1">
                {filteredPipelineRuns.map((run) => {
                  const steps = Array.isArray(run.audit) ? run.audit : [];
                  const lastStep = steps[steps.length - 1];
                  const effectiveState = run.tracked_state === 'applied' ? 'applied' : run.state;
                  return (
                    <li
                      key={run.id}
                      className="min-w-0 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] p-2.5 text-xs"
                    >
                      <div className="flex flex-col gap-2">
                        <div className="min-w-0">
                          <div className="break-words font-semibold text-[var(--jm-text)]">{run.title}</div>
                          <div className="text-[11px] text-[var(--jm-muted)]">
                            {run.company} · <span className="uppercase">{run.ats_type}</span> ·{' '}
                            {formatTimeSafe(run.updated_at)}
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-1.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Pill tone={(run.progress_pct ?? 15) >= 85 ? 'emerald' : (run.progress_pct ?? 15) >= 50 ? 'sky' : 'amber'}>
                              {run.progress_pct ?? 15}% done
                            </Pill>
                            {run.fillable_total > 0 && (
                              <Pill tone="neutral">Form {run.form_pct ?? 0}%</Pill>
                            )}
                            <Pill tone={run.stale_paused ? 'amber' : RUN_STATE_TONE[effectiveState] || 'neutral'}>
                              {run.stale_paused
                                ? 'Stale Pause — Check'
                                : effectiveState === 'approved'
                                  ? 'Approved · Ready Autofill'
                                  : label(effectiveState)}
                            </Pill>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            {run.destination && run.clean_ready && (
                              <a
                                href={run.destination}
                                target="_blank"
                                rel="noreferrer"
                                className="quiet text-[11px]"
                              >
                                Open ATS ↗
                              </a>
                            )}
                            {effectiveState === 'failed' && (
                              <button
                                type="button"
                                className="quiet text-[11px]"
                                disabled={autoBusy}
                                onClick={() =>
                                  autoAct(async () => {
                                    await request(`/api/dry-runs/${run.id}/retry`, 'POST');
                                    setAutoStatus(`Re-queued preview for ${run.company}.`);
                                    await refresh();
                                  })
                                }
                              >
                                Retry
                              </button>
                            )}
                            {effectiveState !== 'applied' && (effectiveState === 'failed' || run.stale_paused || effectiveState === 'needs_approval') && (
                              <button
                                type="button"
                                className="quiet text-[11px] text-rose-400"
                                disabled={autoBusy}
                                onClick={() =>
                                  autoAct(async () => {
                                    await request(`/api/dry-runs/${run.id}/dismiss`, 'POST');
                                    setAutoStatus(`Dismissed ${run.company} from active queue.`);
                                    await Promise.all([refresh(), blockersRes.refresh()]);
                                  })
                                }
                              >
                                Dismiss
                              </button>
                            )}
                            <button
                              type="button"
                              className="quiet text-[11px]"
                              onClick={() => (openWatch ? openWatch(run.id) : openPanel('Dry runs', { runId: run.id }))}
                            >
                              {['queued', 'inspecting'].includes(effectiveState) ? 'Watch Live Stream' : 'Watch & Submit'}
                            </button>
                          </div>
                        </div>
                      </div>
                      <div className="mt-1.5 space-y-1">
                        <progress className="jm-progress" value={run.progress_pct ?? 15} max={100} />
                        <p className="text-[11px] text-[var(--jm-muted)]">
                          {run.current_stage || label(effectiveState)}
                          {run.fillable_total > 0 && ` · ${run.fillable_answered}/${run.fillable_total} fields filled`}
                        </p>
                      </div>
                      {steps.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[11px] text-[var(--jm-muted)]">
                          {steps.slice(-4).map((st, idx) => (
                            <span key={`${run.id}-st-${idx}`} className="rounded bg-[var(--jm-elevated)] px-1.5 py-0.5">
                              {label(st.event)}
                            </span>
                          ))}
                          {lastStep?.detail && <span className="break-words">· {lastStep.detail}</span>}
                        </div>
                      )}
                      {run.reason && <p className="mt-1 text-[11px] text-[var(--jm-muted)]">{run.reason}</p>}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="min-w-0 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3">
            <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
              <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                <Activity className="h-3.5 w-3.5 text-lime-400" /> Background Activity Feed
              </h4>
              <div className="flex flex-wrap items-center gap-1">
                {[
                  ['all', 'All'],
                  ['application', 'Apps'],
                  ['inbox', 'Inbox'],
                  ['boards', 'Boards'],
                  ['system', 'System'],
                ].map(([key, caption]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setFeedFilter(key)}
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold transition ${
                      feedFilter === key
                        ? 'bg-[var(--jm-accent)] text-black'
                        : 'border border-[var(--jm-border)] bg-[var(--jm-surface)] text-[var(--jm-muted)]'
                    }`}
                  >
                    {caption}
                  </button>
                ))}
              </div>
            </div>
            {filteredFeed.length === 0 ? (
              <p className="py-4 text-center text-xs text-[var(--jm-muted)]">
                {backgroundFeed.length === 0
                  ? 'Background activity events will appear here as workers poll boards, score jobs, and run dry runs.'
                  : 'No activity events in this category yet.'}
              </p>
            ) : (
              <ul className="max-h-72 space-y-1.5 overflow-y-auto pr-1">
                {filteredFeed.map((ev) => (
                  <li
                    key={ev.id}
                    className="flex items-start justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Pill
                          tone={
                            ev.status === 'failed'
                              ? 'rose'
                              : ev.status === 'needs_approval' || ev.status === 'needs_attention'
                                ? 'amber'
                                : ev.kind === 'application_step'
                                  ? 'sky'
                                  : 'emerald'
                          }
                        >
                          {label(ev.event)}
                        </Pill>
                        <span className="truncate font-semibold text-[var(--jm-text)]">{ev.title}</span>
                      </div>
                      {ev.detail && <p className="mt-0.5 truncate text-[11px] text-[var(--jm-muted)]">{ev.detail}</p>}
                    </div>
                    <time className="shrink-0 text-[11px] tabular-nums text-[var(--jm-muted)]" dateTime={ev.at}>
                      {formatTimeSafe(ev.at)}
                    </time>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        {readyToSubmit.length > 0 && (
          <div className="mt-3 rounded-xl border border-emerald-500/35 bg-emerald-500/5 p-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-bold text-[var(--jm-text)]">
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                <span>Ready for Final Submit ({readyToSubmit.length} verified &amp; pre-filled)</span>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                {readyToSubmit.length > 4 && (
                  <button
                    type="button"
                    className="quiet text-xs"
                    onClick={() => setShowAllReady((v) => !v)}
                  >
                    {showAllReady ? 'Show fewer' : `Show all (${readyToSubmit.length})`}
                  </button>
                )}
                <button type="button" className="quiet text-xs" onClick={() => openPanel('Outreach')}>
                  Open Auto-Drafted Outreach →
                </button>
              </div>
            </div>
            <div className="grid gap-2 md:grid-cols-2">
              {visibleReady.map((run) => (
                <div
                  key={`ready-${run.id}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2 text-xs"
                >
                  <div className="min-w-0">
                    <div className="truncate font-semibold text-[var(--jm-text)]">{run.title}</div>
                    <div className="text-[11px] text-[var(--jm-muted)]">
                      {run.company} · <span className="uppercase">{run.ats_type}</span> · {run.fillable_answered}/{run.fillable_total} ready
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    {run.destination && (
                      <a href={run.destination} target="_blank" rel="noreferrer" className="quiet text-[11px]">
                        Open ATS ↗
                      </a>
                    )}
                    <ActionButton
                      size="sm"
                      onClick={() => (openWatch ? openWatch(run.id) : openPanel('Dry runs', { runId: run.id }))}
                    >
                      Watch &amp; Submit
                    </ActionButton>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {skippedDiagnostics.length > 0 && (
          <details className="mt-3 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3.5 py-2 text-xs">
            <summary className="cursor-pointer font-semibold text-[var(--jm-text)]">
              Preference &amp; Skip Debugger ({skippedDiagnostics.length} high-fit matches filtered out by rules)
            </summary>
            <ul className="mt-2 space-y-1.5 pb-2">
              {skippedDiagnostics.map((s) => (
                <li
                  key={s.job_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5"
                >
                  <div className="min-w-0">
                    <strong className="text-[var(--jm-text)]">{s.company}</strong> · {s.title}{' '}
                    <span className="text-[var(--jm-muted)]">
                      ({(s.locations || []).join(', ') || 'Unspecified'} · {s.workplace || 'mode unset'})
                    </span>
                    <p className="text-[11px] text-amber-400">
                      {s.route_reason || 'Filtered by routing preference'}
                      {s.blockers?.length ? ` (${s.blockers.join(', ')})` : ''}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <Pill tone="neutral">{s.score ?? 0}% fit</Pill>
                    <button
                      type="button"
                      className="quiet text-[11px]"
                      onClick={() => openPanel('Matches', { query: s.title, scope: 'all' })}
                    >
                      Inspect
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </details>
        )}
      </GlassCard>

      {topMatches.length > 0 && (
        <GlassCard className="mb-5 p-4" aria-label="Top Live Fits Showcase">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-emerald-400" />
              <h3 className="text-sm font-bold text-[var(--jm-text)]">Top Live Fits — 1-Click Watch &amp; Apply</h3>
            </div>
            <button type="button" className="quiet text-xs" onClick={() => openPanel('Matches')}>
              Explore All Matches →
            </button>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            {topMatches.slice(0, 3).map((job) => {
              const jid = job.job_id ?? job.id;
              const pct = Math.max(0, Math.min(100, Math.round(job.score ?? 0)));
              const dash = Math.round(100.5 * (1 - pct / 100) * 10) / 10;
              return (
                <div
                  key={`showcase-${jid}`}
                  className="flex flex-col justify-between gap-3 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3"
                >
                  <div className="flex items-start justify-between gap-2.5">
                    <div className="min-w-0">
                      <p className="text-[11px] font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                        {job.company}
                      </p>
                      <h4 className="mt-0.5 line-clamp-2 text-xs font-bold text-[var(--jm-text)]">{job.title}</h4>
                      <p className="mt-1 truncate text-[11px] text-[var(--jm-muted)]">{listingLocation(job)}</p>
                    </div>
                    <div className="relative flex h-11 w-11 shrink-0 items-center justify-center">
                      <svg className="fit-ring" viewBox="0 0 40 40" aria-hidden="true">
                        <circle className="fit-ring-track" cx="20" cy="20" r="16" />
                        <circle
                          className="fit-ring-fill"
                          cx="20"
                          cy="20"
                          r="16"
                          strokeDasharray="100.5"
                          strokeDashoffset={dash}
                        />
                      </svg>
                      <span className="absolute text-[11px] font-bold tabular-nums text-[var(--jm-text)]">
                        {pct}%
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    {job.route_strategy && <Badge value={job.route_strategy} />}
                    {job.route_strategy === 'DIRECT_ATS' && openWatch ? (
                      <ActionButton
                        size="sm"
                        loading={opBusy}
                        onClick={() =>
                          opAct(async () => {
                            const run = await request('/api/dry-runs/watch-run', 'POST', { job_id: job.job_id ?? job.id });
                            if (run?.id) openWatch(run.id);
                          })
                        }
                      >
                        <Eye className="h-3.5 w-3.5" /> Watch &amp; Apply
                      </ActionButton>
                    ) : (
                      <button
                        type="button"
                        className="quiet text-xs"
                        onClick={() => openPanel('Matches', { query: job.title, scope: 'all' })}
                      >
                        Open Match →
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </GlassCard>
      )}

      <GlassCard className="mb-5 p-4" aria-label="First-applicant operations">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-lime-400/15 text-lime-500">
              <Radar className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-[var(--jm-text)]">First-Applicant AI Radar</h3>
              <p className="text-xs text-[var(--jm-muted)]">
                Sync LinkedIn/Naukri email alerts, evaluate new ATS roles with LangGraph, and dispatch instant alerts.
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <ActionButton
              size="sm"
              loading={opBusy}
              onClick={() =>
                opAct(async () => {
                  setOpStatus('');
                  const res = await request('/api/agents/radar-sweep?limit=5', 'POST');
                  setOpStatus(`Evaluated ${res.evaluated} fresh high-fit role(s) via 4-agent LangGraph pipeline.`);
                  await Promise.all([refresh(), agentRuns.refresh()]);
                })
              }
            >
              <Sparkles className="h-3.5 w-3.5" /> Run AI Radar Sweep
            </ActionButton>
            <ActionButton
              size="sm"
              variant="secondary"
              loading={opBusy}
              onClick={() =>
                opAct(async () => {
                  setOpStatus('');
                  const res = await request('/api/channels/gmail/sync-alerts', 'POST');
                  setOpStatus(`Checked ${res.messages_processed} alert emails · ingested ${res.jobs_ingested} job(s).`);
                  await refresh();
                })
              }
            >
              <Mail className="h-3.5 w-3.5" /> Sync Gmail Alerts
            </ActionButton>
          </div>
        </div>
        {(opError || opStatus) && (
          <p
            role={opError ? 'alert' : 'status'}
            className={`mt-2 text-xs ${opError ? 'text-rose-400' : 'text-emerald-400'}`}
          >
            {opError || opStatus}
          </p>
        )}
        {!!agentRuns.items?.length && (
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {agentRuns.items.map((r) => (
              <div
                key={r.id}
                className="flex items-center justify-between gap-2 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 font-semibold text-[var(--jm-text)]">
                    <Bot className="h-3.5 w-3.5 shrink-0 text-lime-400" />
                    <span className="truncate">{r.summary || `${r.company || ''} ${r.title || ''}`}</span>
                  </div>
                </div>
                <Pill tone={r.status === 'needs_attention' ? 'amber' : 'emerald'}>{r.workflow_name}</Pill>
              </div>
            ))}
          </div>
        )}
      </GlassCard>

      <div className="summary-meta">
        <p className="sync-status">
          <span className={live ? 'sync-dot live' : 'sync-dot'} aria-hidden="true"></span>
          {live ? 'Live updates connected' : 'Refreshing periodically'}{' '}
          <span>
            · Updated {dateTime.format(new Date(summary.as_of))} IST
            {summary.last_sync_at && ` · Boards synced ${dateTime.format(new Date(summary.last_sync_at))}`}
          </span>
        </p>
        {refreshButton}
      </div>

      <div className="summary-metrics summary-metrics-4">
        <Metric
          value={summary.preferred_match_count ?? 0}
          title="Preferred role matches"
          icon="matches"
          action="Open role matches"
          onClick={() => openPanel('Matches', { scope: 'preferred' })}
        />
        <Metric
          value={summary.skill_match_count ?? 0}
          title={`Résumé skill matches (${summary.new_listing_count} new today)`}
          icon="profile"
          action="Filter by résumé skills"
          onClick={() => openPanel('Matches', { scope: 'all', locationFit: 'resume_skills', sort: 'skills' })}
        />
        <Metric
          value={summary.awaiting_review_count}
          title="Previews awaiting review"
          icon="reviews"
          action="View dry runs"
          onClick={() => openPanel('Dry runs')}
        />
        <Metric
          value={summary.total_tracked_count ?? summary.submitted_today_count}
          title={`Tracked applications (${summary.submitted_today_count} today)`}
          icon="applications"
          action="View applications"
          onClick={() => openPanel('Applications')}
        />
      </div>

      <div className="mb-4 grid gap-4 lg:grid-cols-2">
        <GlassCard className="min-w-0 p-4">
          <h3 className="mb-3 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
            <TrendingUp className="h-4 w-4 text-lime-500" /> Pipeline Funnel
          </h3>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            {[
              ['Active', funnel.active_jobs ?? summary.active_job_count ?? 0],
              ['Role Fit', funnel.preferred_matches ?? summary.preferred_match_count ?? 0],
              ['Skill Fit', funnel.skill_aligned ?? summary.skill_match_count ?? 0],
              ['Tracked', funnel.tracked ?? summary.total_tracked_count ?? 0],
              ['Interview', funnel.interviewing ?? 0],
              ['Offers', funnel.offers ?? 0],
            ].map(([name, val]) => (
              <div
                key={name}
                className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-2 text-center"
              >
                <div className="text-lg font-bold tabular-nums text-[var(--jm-text)]">{val}</div>
                <div className="text-[11px] text-[var(--jm-muted)]">{name}</div>
              </div>
            ))}
          </div>
        </GlassCard>

        <GlassCard className="min-w-0 p-4">
          <h3 className="mb-3 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
            <Layers className="h-4 w-4 text-emerald-400" /> Live Feed Sources
          </h3>
          <div className="flex flex-wrap gap-2">
            {sources.length === 0 ? (
              <p className="text-xs text-[var(--jm-muted)]">No active sources indexed yet.</p>
            ) : (
              sources.map((src) => (
                <Pill key={src.ats_type} tone="neutral">
                  <span className="capitalize text-[var(--jm-text)]">{src.ats_type}</span>
                  <span className="font-bold text-lime-500">{src.count}</span>
                </Pill>
              ))
            )}
          </div>
        </GlassCard>
      </div>

      <div className="summary-lists">
        <section className="card">
          <div className="panel-bar">
            <h2>
              <Icon name="matches" /> {feedMode === 'profile' ? 'Top matches for your profile' : 'Latest active listings'}
            </h2>
            <div className="segmented" role="group" aria-label="Listings view">
              <button
                type="button"
                aria-pressed={feedMode === 'profile'}
                onClick={() => setFeedMode('profile')}
              >
                Profile matches
              </button>
              <button
                type="button"
                aria-pressed={feedMode === 'recent'}
                onClick={() => setFeedMode('recent')}
              >
                Latest ingested
              </button>
            </div>
          </div>

          {feedMode === 'profile' ? (
            topMatches.length === 0 ? (
              <p className="empty">
                No scored profile matches yet. Approve your résumé profile and rebuild matches.
              </p>
            ) : (
              <ul className="summary-list">
                {topMatches.map((job) => (
                  <li key={job.job_id}>
                    <button
                      type="button"
                      className="summary-row-link"
                      onClick={() => openPanel('Matches', { query: job.title, scope: 'all' })}
                    >
                      <div>
                        <strong>{job.title}</strong>
                        <span>
                          {job.company} · {listingLocation(job)}
                        </span>
                        <div className="summary-tags">
                          {job.matched_roles?.slice(0, 2).map((role) => (
                            <span key={role} className="mini-chip">
                              {role}
                            </span>
                          ))}
                          {job.matched_skills?.slice(0, 4).map((skill) => (
                            <span key={skill} className="mini-chip chip-positive">
                              {skill}
                            </span>
                          ))}
                          {job.route_strategy && <Badge value={job.route_strategy} />}
                        </div>
                      </div>
                      <FitScore value={job.score} compact />
                    </button>
                  </li>
                ))}
              </ul>
            )
          ) : recentListings.length === 0 ? (
            <p className="empty">No active listings have been ingested.</p>
          ) : (
            <ul className="summary-list">
              {recentListings.map((job) => (
                <li key={job.id}>
                  <button
                    type="button"
                    className="summary-row-link"
                    onClick={() => openPanel('Matches', { query: job.title, scope: 'all' })}
                  >
                    <div>
                      <strong>{job.title}</strong>
                      <span>{job.company}</span>
                      <span>{listingLocation(job)}</span>
                      <time dateTime={job.first_seen_at}>{dateTime.format(new Date(job.first_seen_at))}</time>
                    </div>
                    <FitScore value={job.score} compact />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card">
          <h2>
            <Icon name="activity" /> Application activity
          </h2>
          {summary.application_activity.length === 0 ? (
            <p className="empty">No application updates recorded yet.</p>
          ) : (
            <ul className="summary-list">
              {summary.application_activity.map((event) => (
                <li key={event.event_id}>
                  <button
                    type="button"
                    className="summary-row-link"
                    onClick={() => openPanel('Applications')}
                  >
                    <div>
                      <strong>{event.title}</strong>
                      <span>
                        {event.company} ·{' '}
                        <span className="state" data-state={event.state}>
                          {label(event.state)}
                        </span>
                      </span>
                    </div>
                    <time dateTime={event.occurred_at}>{dateTime.format(new Date(event.occurred_at))}</time>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </>
  );
}

function Metric({ value, title, icon, action, onClick }) {
  return (
    <section className="card summary-metric jm-stagger-item">
      <div className="metric-heading">
        <span className="metric-icon">
          <Icon name={icon} />
        </span>
        <h2>{title}</h2>
      </div>
      <p>{value}</p>
      <button type="button" className="quiet metric-link" onClick={onClick}>
        {action} <Icon name="arrow" />
      </button>
    </section>
  );
}
