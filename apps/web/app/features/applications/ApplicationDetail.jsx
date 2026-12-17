import { useEffect, useState } from 'react';
import { Pill } from '../../components/ui';
import { ExternalLink, label, request, useAction, useWorkspaceLive } from '../../lib/client';
import { Badge, Feedback, PanelBar } from '../../components/workspace-ui';
import InterviewCalendar from './InterviewCalendar';

export default function ApplicationDetail({ id, onChanged, openPanel }) {
  const [item, setItem] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();
  const { subscribe } = useWorkspaceLive();
  const path = '/api/applications/' + id;

  useEffect(() => {
    let active = true;
    const load = () =>
      request(path)
        .then((data) => {
          if (active) {
            setItem(data);
            setLoadError('');
          }
        })
        .catch((failure) => {
          if (active) setLoadError(failure.message);
        });
    load();
    const unsubscribe = subscribe(['tracked_applications', 'application_tracking_events'], load);
    return () => {
      active = false;
      unsubscribe();
    };
  }, [path, subscribe]);

  function update(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const { state, note } = Object.fromEntries(new FormData(form));
    act(async () => {
      setStatus('');
      await request(path + '/status', 'PATCH', {
        revision: item.revision,
        state,
        ...(note.trim() && { note }),
      });
      form.reset();
      setItem(await request(path));
      await onChanged();
      setStatus('Application status updated.');
    });
  }

  function createOutreach() {
    act(async () => {
      setStatus('');
      await request('/api/outreach', 'POST', {
        job_id: item.job_id || null,
        application_id: item.id,
        company: item.company,
        role_title: item.title,
        recipient_channel: 'email',
        tone: 'formal',
      });
      setStatus('Grounded outreach draft created in Settings → Outreach.');
    });
  }

  if (loadError) return <p role="alert">{loadError}</p>;
  if (!item) return <p role="status">Loading application…</p>;

  return (
    <article className="card application-detail">
      <PanelBar title={item.title} description={item.company}>
        <Badge value={item.state} />
      </PanelBar>
      <div className="toolbar">
        <ExternalLink url={item.posting_url}>Open on employer site</ExternalLink>
        {item.dry_run?.id && openPanel && (
          <button
            type="button"
            className="secondary"
            onClick={() => openPanel('Dry runs', { runId: item.dry_run.id })}
          >
            Open Live Form Preview &amp; Activity ({item.dry_run.progress_pct}%)
          </button>
        )}
        <button type="button" className="secondary" disabled={busy} onClick={createOutreach}>
          Prepare outreach draft
        </button>
        {status && openPanel && (
          <button type="button" className="quiet" onClick={() => openPanel('Settings')}>
            Open in Settings
          </button>
        )}
      </div>
      {item.dry_run && (
        <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3.5 space-y-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <strong className="text-[var(--jm-text)]">{item.dry_run.current_stage}</strong>
            <div className="flex gap-1.5">
              <Pill tone={(item.dry_run.progress_pct ?? 0) >= 85 ? 'emerald' : 'sky'}>
                {item.dry_run.progress_pct ?? 0}% Work Finished
              </Pill>
              <Pill tone="neutral">Form {item.dry_run.form_pct ?? 0}%</Pill>
            </div>
          </div>
          <progress className="jm-progress" value={item.dry_run.progress_pct ?? 0} max={100} />
          {!!item.dry_run.audit?.length && (
            <div className="flex flex-wrap gap-1 pt-1 text-[11px] text-[var(--jm-muted)]">
              {item.dry_run.audit.slice(-6).map((st, idx) => (
                <span key={idx} className="rounded bg-[var(--jm-surface)] px-1.5 py-0.5">
                  {label(st.event)}{st.detail ? `: ${st.detail}` : ''}
                </span>
              ))}
            </div>
          )}
        </div>
      )}
      <Feedback error={error} status={status} />
      <div className="review-layout">
        {item.receipt_ref && (
          <section className="receipt-panel">
            <h3>Employer receipt</h3>
            <dl>
              <div>
                <dt>Receipt</dt>
                <dd>{item.receipt_ref}</dd>
              </div>
              <div>
                <dt>Source</dt>
                <dd>{label(item.receipt_source)}</dd>
              </div>
              <div>
                <dt>Submitted</dt>
                <dd>{item.applied_on}</dd>
              </div>
              <div>
                <dt>Confirmation</dt>
                <dd>{item.receipt_excerpt}</dd>
              </div>
            </dl>
          </section>
        )}
        {!!item.allowed_transitions?.length && (
          <form className="review-editor" onSubmit={update}>
            <h3>Update application</h3>
            <label>
              Update status{' '}
              <select name="state" required>
                <option value="">Select status</option>
                {item.allowed_transitions.map((state) => (
                  <option key={state} value={state}>
                    {label(state)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Note <textarea name="note" maxLength={600} />
            </label>
            <div>
              <button type="submit" disabled={busy}>
                Save status
              </button>
            </div>
          </form>
        )}
      </div>
      {item.state === 'interview' && <InterviewCalendar item={item} />}
      <details>
        <summary>Status history</summary>
        <ol>
          {item.history?.map((entry, index) => (
            <li key={index}>
              {label(entry.state)} · {new Date(entry.occurred_at).toLocaleString()}
              {entry.note && <p>{entry.note}</p>}
            </li>
          ))}
        </ol>
      </details>
    </article>
  );
}
