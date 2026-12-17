'use client';

import { useState } from 'react';
import { Bell, CheckCircle2, Mail, Send, ShieldAlert, Sparkles } from 'lucide-react';
import { ActionButton, GlassCard, Pill } from '../../components/ui';
import { label, request, useAction, useLiveResource } from '../../lib/client';
import { EmptyState, Feedback, PanelBar, SearchField } from '../../components/workspace-ui';

const fmtTime = new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'Asia/Kolkata',
});

const CHECKIN_OUTCOMES = [
  { state: 'replied', title: 'Called / Mailed' },
  { state: 'interview', title: 'Interview / Screen' },
  { state: 'offer', title: 'Offer' },
  { state: 'rejected', title: 'Rejected' },
];

export default function UpdatesPanel({ openPanel }) {
  const [days, setDays] = useState(30);
  const [kind, setKind] = useState('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState(null);
  const [digestPreview, setDigestPreview] = useState(null);
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();

  const feed = useLiveResource(`/api/updates/feed?days=${days}&kind=${kind}&q=${encodeURIComponent(query)}`, {
    key: `updates-${days}-${kind}-${query}`,
    scopes: [
      'job_alerts_inbox',
      'notification_deliveries',
      'application_tracking_events',
      'tracked_applications',
      'outreach_drafts',
      'application_dry_runs',
    ],
    fallbackInterval: 20000,
  });

  const data = feed.data || {};
  const kpis = data.kpis || {};
  const guards = data.placeholder_guards || [];
  const checkins = data.weekly_checkin_apps || [];
  const items = data.items || [];
  const activeItem = items.find((i) => i.id === selectedId) || items[0] || null;

  function triggerDigest(dispatch) {
    act(async () => {
      setStatus('');
      const res = await request('/api/updates/morning-digest', 'POST', { dispatch });
      setDigestPreview(res);
      if (dispatch) {
        const sent = (res.dispatched || []).filter((d) => d.status === 'sent').map((d) => d.channel);
        setStatus(
          sent.length
            ? `Morning Progress Digest sent via ${sent.join(', ')}.`
            : 'Digest generated. Connect Telegram, Gmail, or WhatsApp in Settings to push automatically.'
        );
      } else {
        setStatus('Generated live Morning Progress Digest preview.');
      }
      await feed.refresh();
    });
  }

  function quickCheckin(app, nextState) {
    act(async () => {
      setStatus('');
      await request(`/api/applications/${app.id}/status`, 'PATCH', {
        revision: app.revision,
        state: nextState,
        note: `Weekly check-in: ${label(nextState)}`,
      });
      setStatus(`Updated ${app.company} — ${app.title} to ${label(nextState)}.`);
      await feed.refresh();
    });
  }

  return (
    <div className="space-y-4">
      <PanelBar
        title="Updates, Inbox & Morning Digest"
        description="Unified employer replies, verification OTPs, outbound dispatches, weekly outcomes, and your 7:00 AM brief."
      >
        <ActionButton size="sm" variant="secondary" type="button" loading={busy} onClick={() => triggerDigest(false)}>
          <Sparkles className="h-3.5 w-3.5" /> Preview Morning Brief
        </ActionButton>
        <ActionButton size="sm" type="button" loading={busy} onClick={() => triggerDigest(true)}>
          <Send className="h-3.5 w-3.5" /> Send Digest Now
        </ActionButton>
      </PanelBar>

      <Feedback error={error || feed.loadError} status={status} />

      {/* Top KPI Summary Strip */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <GlassCard className="p-3.5">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-[var(--jm-muted)]">Active Pipeline</p>
          <p className="mt-1 text-2xl font-bold text-[var(--jm-text)]">{kpis.applications ?? 0}</p>
        </GlassCard>
        <GlassCard className="p-3.5">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-[var(--jm-muted)]">Replies &amp; OTPs</p>
          <p className="mt-1 text-2xl font-bold text-emerald-400">{kpis.replies_and_otps ?? 0}</p>
        </GlassCard>
        <GlassCard className="p-3.5">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-[var(--jm-muted)]">Outreach &amp; Alerts</p>
          <p className="mt-1 text-2xl font-bold text-[var(--jm-text)]">
            {(kpis.outreach_items ?? 0) + (kpis.dispatches ?? 0)}
          </p>
        </GlassCard>
        <GlassCard className="p-3.5">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-[var(--jm-muted)]">Placeholder Guards</p>
          <p className="mt-1 text-2xl font-bold text-amber-400">{kpis.placeholder_alerts ?? 0}</p>
        </GlassCard>
      </div>

      {/* Placeholder Answer Guard Banner */}
      {guards.length > 0 && (
        <GlassCard className="border-amber-500/40 bg-amber-500/5 p-4" role="status">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1">
              <p className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-amber-400">
                <ShieldAlert className="h-4 w-4" /> Placeholder Answer Guard ({guards.length} needing real values)
              </p>
              <ul className="space-y-1 text-xs text-[var(--jm-muted)]">
                {guards.slice(0, 4).map((g) => (
                  <li key={g.id}>
                    <strong className="text-[var(--jm-text)]">{g.label}</strong> is set to <code>{g.value}</code> — {g.hint}
                  </li>
                ))}
              </ul>
            </div>
            <ActionButton
              size="sm"
              variant="secondary"
              type="button"
              onClick={() => openPanel?.(guards[0].surface === 'profile' ? 'Profile' : 'Dry runs')}
            >
              Fix Placeholders
            </ActionButton>
          </div>
        </GlassCard>
      )}

      {/* Morning Progress Digest Preview */}
      {digestPreview && (
        <GlassCard className="p-4">
          <div className="mb-2 flex items-center justify-between gap-2">
            <strong className="flex items-center gap-2 text-sm text-[var(--jm-text)]">
              <Bell className="h-4 w-4 text-emerald-400" /> {digestPreview.subject}
            </strong>
            <Pill tone="lime">7:00 AM Brief Ready</Pill>
          </div>
          <pre className="whitespace-pre-wrap rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs text-[var(--jm-text)]">
            {digestPreview.body}
          </pre>
        </GlassCard>
      )}

      {/* Weekly Interview Feedback Matrix */}
      {checkins.length > 0 && (
        <GlassCard className="p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-[var(--jm-text)]">Weekly Outcome Check-In</h3>
              <p className="text-xs text-[var(--jm-muted)]">
                Did any of these active applications move forward this week? Update with 1 click.
              </p>
            </div>
            <Pill tone="sky">{checkins.length} active</Pill>
          </div>
          <div className="space-y-2">
            {checkins.slice(0, 6).map((app) => (
              <div
                key={app.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs"
              >
                <div>
                  <strong className="text-[var(--jm-text)]">{app.company}</strong> · {app.title}{' '}
                  <span className="text-[var(--jm-muted)]">({label(app.state)})</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {CHECKIN_OUTCOMES.filter((o) => o.state !== app.state).map((o) => (
                    <button
                      key={o.state}
                      type="button"
                      className="pill-toggle"
                      disabled={busy}
                      onClick={() => quickCheckin(app, o.state)}
                    >
                      {o.title}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </GlassCard>
      )}

      {/* Master-Detail Activity & Inbox Feed */}
      <div className="filter-bar filter-surface">
        <SearchField label="Search company, reply, OTP, or alert" value={query} onChange={setQuery} />
        <div className="segmented" role="group" aria-label="Feed filter">
          {[
            ['all', 'All'],
            ['replies', 'Replies & OTPs'],
            ['applications', 'Applications'],
            ['outreach', 'Outreach'],
            ['dispatches', 'Dispatches'],
          ].map(([k, title]) => (
            <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)}>
              {title}
            </button>
          ))}
        </div>
        <select
          aria-label="Timeframe"
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
          className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
        >
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
        </select>
      </div>

      {!feed.data && !feed.loadError && <p role="status">Loading inbox and activity timeline…</p>}
      {feed.data && items.length === 0 && (
        <EmptyState icon="updates" title="No updates match this filter yet">
          Sync Gmail alerts &amp; OTPs in Settings or send outreach from Matches to populate your live inbox here.
        </EmptyState>
      )}

      {items.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-2">
            {items.map((item) => {
              const selected = activeItem?.id === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedId(item.id)}
                  className={`flex w-full items-start justify-between gap-3 rounded-xl border p-3 text-left transition ${
                    selected
                      ? 'border-emerald-500/60 bg-emerald-500/10'
                      : 'border-[var(--jm-border)] bg-[var(--jm-surface)] hover:bg-[var(--jm-elevated)]'
                  }`}
                >
                  <div className="min-w-0 space-y-1">
                    <p className="truncate text-xs font-semibold text-[var(--jm-text)]">{item.title}</p>
                    <p className="truncate text-[11px] text-[var(--jm-muted)]">{item.subtitle}</p>
                  </div>
                  <div className="flex flex-none flex-col items-end gap-1">
                    <Pill tone={item.otp_code ? 'amber' : item.kind === 'replies' ? 'lime' : 'neutral'}>
                      {item.otp_code ? `OTP ${item.otp_code}` : label(item.category)}
                    </Pill>
                    <span className="text-[10px] text-[var(--jm-muted)]">
                      {fmtTime.format(new Date(item.timestamp))}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>

          {activeItem && (
            <GlassCard className="h-fit space-y-3 p-5">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <Pill tone={activeItem.otp_code ? 'amber' : 'emerald'}>{label(activeItem.category)}</Pill>
                  <h3 className="mt-2 text-base font-bold text-[var(--jm-text)]">{activeItem.title}</h3>
                  <p className="text-xs text-[var(--jm-muted)]">{activeItem.subtitle}</p>
                </div>
                {activeItem.otp_code && (
                  <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-center">
                    <p className="text-[10px] uppercase tracking-wider text-amber-300">Portal OTP</p>
                    <p className="text-lg font-bold tracking-widest text-amber-200">{activeItem.otp_code}</p>
                  </div>
                )}
              </div>
              <pre className="whitespace-pre-wrap rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs leading-relaxed text-[var(--jm-text)]">
                {activeItem.body || 'No message body stored.'}
              </pre>
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  size="sm"
                  variant="secondary"
                  type="button"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(activeItem.otp_code || activeItem.body || activeItem.title);
                      setStatus(activeItem.otp_code ? `Copied OTP ${activeItem.otp_code}.` : 'Copied update text.');
                    } catch {}
                  }}
                >
                  <Mail className="h-3.5 w-3.5" /> {activeItem.otp_code ? 'Copy OTP' : 'Copy Message'}
                </ActionButton>
                {activeItem.url && (
                  <a
                    href={activeItem.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-[var(--jm-border-strong)] bg-[var(--jm-elevated)] px-3 text-xs font-semibold text-[var(--jm-text)] hover:border-[var(--jm-accent)]"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" /> Open Job Link
                  </a>
                )}
              </div>
            </GlassCard>
          )}
        </div>
      )}
    </div>
  );
}
