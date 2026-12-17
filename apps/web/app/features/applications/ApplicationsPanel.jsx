import { useState } from 'react';
import { Pill } from '../../components/ui';
import { label, request, useAction, useLiveResource } from '../../lib/client';
import Icon from '../../components/workspace-icon';
import { Badge, CompanyMark, EmptyState, Feedback, PanelBar, SearchField } from '../../components/workspace-ui';
import ApplicationDetail from './ApplicationDetail';
import ApplicationForm from './ApplicationForm';

const KANBAN_STAGES = [
  { key: 'saved', title: 'Saved' },
  { key: 'queued', title: 'Queue / Preview', match: ['queued', 'needs_approval'] },
  { key: 'referral_requested', title: 'Referral Requested' },
  { key: 'applied', title: 'Applied' },
  { key: 'replied', title: 'Replied' },
  { key: 'interview', title: 'Interview' },
  { key: 'offer', title: 'Offer' },
];

const QUICK_NEXT = {
  saved: [{ state: 'referral_requested', label: 'Mark referral requested' }],
  queued: [{ state: 'referral_requested', label: 'Mark referral requested' }],
  referral_requested: [{ state: 'replied', label: 'Mark replied' }, { state: 'interview', label: 'Move to interview' }],
  applied: [{ state: 'replied', label: 'Mark replied' }, { state: 'interview', label: 'Move to interview' }],
  replied: [{ state: 'interview', label: 'Move to interview' }, { state: 'offer', label: 'Record offer' }],
  interview: [{ state: 'offer', label: 'Record offer' }],
};

export default function ApplicationsPanel({ postingDraft, clearPostingDraft, openPanel }) {
  const [selected, select] = useState(null);
  const [query, setQuery] = useState('');
  const [state, setState] = useState('');
  const [viewMode, setViewMode] = useState('list');
  const [statusMessage, setStatusMessage] = useState('');
  const list = useLiveResource('/api/applications?limit=100', {
    key: 'applications',
    scopes: ['tracked_applications', 'application_tracking_events'],
    fallbackInterval: 20000,
  });
  const followUps = useLiveResource('/api/outreach/follow-ups', {
    key: 'follow-ups',
    scopes: ['tracked_applications', 'outreach_drafts'],
    fallbackInterval: 60000,
  });
  const { busy, error, act } = useAction();

  if (selected) {
    return (
      <>
        <div className="toolbar">
          <button type="button" className="secondary" onClick={() => select(null)}>
            All applications
          </button>
        </div>
        <ApplicationDetail key={selected} id={selected} onChanged={list.refresh} openPanel={openPanel} />
      </>
    );
  }

  function advanceStage(item, nextState) {
    act(async () => {
      setStatusMessage('');
      await request(`/api/applications/${item.id}/status`, 'PATCH', {
        revision: item.revision,
        state: nextState,
        note: `Moved to ${label(nextState)} from Kanban board`,
      });
      await list.refresh();
      setStatusMessage(`${item.company} — ${item.title} moved to ${label(nextState)}.`);
    });
  }

  const states = [...new Set((list.items || []).map((item) => item.state))].sort();
  const visible = list.items?.filter(
    (item) =>
      (!state || item.state === state) &&
      [item.title, item.company, item.receipt_ref].join(' ').toLowerCase().includes(query.trim().toLowerCase())
  );
  const staleCount =
    (followUps.data?.stale_applications?.length || 0) +
    (followUps.data?.stale_outreach?.length || 0);

  return (
    <>
      <PanelBar title="Application tracker" description="Track saved roles, employer receipts, follow-ups, and interview stages.">
        <div className="segmented" role="group" aria-label="Tracker layout">
          <button
            type="button"
            aria-pressed={viewMode === 'list'}
            onClick={() => setViewMode('list')}
          >
            List
          </button>
          <button
            type="button"
            aria-pressed={viewMode === 'kanban'}
            onClick={() => setViewMode('kanban')}
          >
            Kanban Board
          </button>
        </div>
        <button type="button" className="secondary" disabled={busy || list.refreshing} onClick={() => act(list.refresh)}>
          <Icon name="refresh" /> Refresh
        </button>
      </PanelBar>

      {staleCount > 0 && (
        <div className="nudges-banner" role="status">
          <div>
            <strong>{staleCount} stale application{staleCount === 1 ? '' : 's'} (72h+ without response)</strong>
            <p className="subtle">Generate warm recruiter or hiring-manager follow-ups in Settings → Outreach Pack.</p>
          </div>
          {openPanel && (
            <button type="button" className="secondary" onClick={() => openPanel('settings')}>
              Open Follow-up Queue
            </button>
          )}
        </div>
      )}

      <ApplicationForm onSaved={list.refresh} draft={postingDraft} clearDraft={clearPostingDraft} />
      <div className="filter-bar filter-surface">
        <SearchField label="Search applications" value={query} onChange={setQuery} />
        <label className="state-filter">
          <span className="sr-only">Application status</span>
          <select value={state} onChange={(event) => setState(event.target.value)}>
            <option value="">All statuses</option>
            {states.map((value) => (
              <option key={value} value={value}>
                {label(value)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <Feedback error={error || list.loadError} status={statusMessage} />
      {list.items === null && !list.loadError && <p role="status">Loading applications…</p>}
      {visible?.length === 0 && (
        <EmptyState
          icon="applications"
          title={list.items.length ? 'No matching applications' : 'No applications recorded yet'}
        >
          {list.items.length
            ? 'Try a different search or status.'
            : 'Save a posting or record an employer receipt to start tracking it.'}
        </EmptyState>
      )}
      {!!visible?.length && viewMode === 'list' && (
        <ul className="record-list">
          {visible.map((item) => (
            <li key={item.id} className="record-row">
              <div className="role-heading">
                <CompanyMark company={item.company} />
                <div>
                  <p className="company">{item.company}</p>
                  <h3>{item.title}</h3>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    {item.dry_run && (
                      <Pill tone={(item.dry_run.progress_pct ?? 0) >= 85 ? 'emerald' : (item.dry_run.progress_pct ?? 0) >= 50 ? 'sky' : 'amber'}>
                        {item.dry_run.progress_pct ?? 10}% done
                      </Pill>
                    )}
                    {item.dry_run?.fillable_total > 0 && (
                      <Pill tone="neutral">Form {item.dry_run.form_pct ?? 0}%</Pill>
                    )}
                    {item.dry_run?.current_stage && (
                      <span className="text-xs text-[var(--jm-muted)]">{item.dry_run.current_stage}</span>
                    )}
                  </div>
                  {(item.applied_on || item.receipt_ref) && (
                    <p className="subtle">{[item.applied_on, item.receipt_ref].filter(Boolean).join(' · ')}</p>
                  )}
                </div>
              </div>
              <Badge value={item.state} />
              <div className="flex flex-wrap items-center gap-1.5">
                {item.dry_run?.id && openPanel && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => openPanel('Dry runs', { runId: item.dry_run.id })}
                  >
                    Live Preview
                  </button>
                )}
                <button type="button" className="secondary" onClick={() => select(item.id)}>
                  Details <Icon name="arrow" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {!!visible?.length && viewMode === 'kanban' && (
        <div className="kanban-board" aria-label="Application pipeline Kanban board">
          {KANBAN_STAGES.map((col) => {
            const matchStates = col.match || [col.key];
            const cards = visible.filter((item) => matchStates.includes(item.state));
            return (
              <section key={col.key} className="kanban-col" aria-label={col.title}>
                <header className="kanban-col-head">
                  <strong>{col.title}</strong>
                  <span className="kanban-count">{cards.length}</span>
                </header>
                <div className="kanban-cards">
                  {cards.length === 0 && <p className="subtle">No roles</p>}
                  {cards.map((item) => {
                    const moves = QUICK_NEXT[item.state] || [];
                    return (
                      <article key={item.id} className="kanban-card">
                        <div className="role-heading">
                          <CompanyMark company={item.company} />
                          <div>
                            <p className="company">{item.company}</p>
                            <h4>{item.title}</h4>
                          </div>
                        </div>
                        <div className="space-y-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {item.dry_run && (
                              <Pill tone={(item.dry_run.progress_pct ?? 0) >= 85 ? 'emerald' : 'sky'}>
                                {item.dry_run.progress_pct ?? 10}% done
                              </Pill>
                            )}
                            {item.dry_run?.fillable_total > 0 && (
                              <Pill tone="neutral">Form {item.dry_run.form_pct ?? 0}%</Pill>
                            )}
                          </div>
                          {item.dry_run && (
                            <progress className="jm-progress" value={item.dry_run.progress_pct ?? 10} max={100} />
                          )}
                        </div>
                        {(item.applied_on || item.receipt_ref) && (
                          <p className="subtle">{[item.applied_on, item.receipt_ref].filter(Boolean).join(' · ')}</p>
                        )}
                        <div className="kanban-actions">
                          {item.dry_run?.id && openPanel && (
                            <button
                              type="button"
                              className="quiet"
                              onClick={() => openPanel('Dry runs', { runId: item.dry_run.id })}
                            >
                              Live Preview
                            </button>
                          )}
                          {moves.map((m) => (
                            <button
                              key={m.state}
                              type="button"
                              className="quiet"
                              disabled={busy}
                              onClick={() => advanceStage(item, m.state)}
                            >
                              {m.label}
                            </button>
                          ))}
                          <button type="button" className="secondary" onClick={() => select(item.id)}>
                            Details <Icon name="arrow" />
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>
      )}
    </>
  );
}
