import { useState } from 'react';
import { Sparkles } from 'lucide-react';
import { ActionButton, Pill } from '../../components/ui';
import { label, request, useAction, useLiveResource } from '../../lib/client';
import Icon from '../../components/workspace-icon';
import { Badge, EmptyState, Feedback, PanelBar } from '../../components/workspace-ui';

export default function JobBoardsPanel() {
  const { items, loadError, refreshing, refresh } = useLiveResource('/api/boards', {
    key: 'boards',
    scopes: ['job_boards', 'ingestion_status'],
    fallbackInterval: 20000,
  });
  const recommended = useLiveResource('/api/boards/recommended', {
    scopes: ['job_boards', 'preferences'],
    fallbackInterval: 30000,
  });
  const [source, setSource] = useState('greenhouse');
  const [board, setBoard] = useState('');
  const [company, setCompany] = useState('');
  const [pollInterval, setPollInterval] = useState(600);
  const [probeName, setProbeName] = useState('');
  const [probed, setProbed] = useState([]);
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();

  function addBoard(event) {
    event.preventDefault();
    act(async () => {
      setStatus('');
      await request('/api/boards', 'POST', {
        source,
        board: board.trim(),
        company: company.trim(),
        poll_interval_seconds: Number(pollInterval),
      });
      setBoard('');
      setCompany('');
      setStatus('Job board added and queued for ingestion.');
      await refresh();
    });
  }

  return (
    <section className="card settings-section-card" aria-label="Job boards">
      <PanelBar
        title="Job boards & ingestion"
        description="Manage live Greenhouse, Lever, and Ashby boards polled by the worker."
      >
        <button
          type="button"
          className="secondary"
          disabled={busy || refreshing}
          onClick={() =>
            act(async () => {
              setStatus('');
              await request('/api/boards/sync', 'POST');
              setStatus('Sync requested for all enabled boards.');
              await refresh();
            })
          }
        >
          <Icon name="refresh" /> Sync all boards
        </button>
      </PanelBar>

      <Feedback error={error || loadError} status={status} />

      {!!recommended.data?.packs?.length && (
        <div className="mb-4 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <strong className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--jm-text)]">
              <Sparkles className="h-3.5 w-3.5 text-lime-500" />
              Curated Company Packs ({recommended.data.profile?.domain_label})
            </strong>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {recommended.data.packs.map((pack) => (
              <div
                key={pack.id}
                className="flex items-center justify-between gap-3 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2.5 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5 font-semibold text-[var(--jm-text)]">
                    <span>{pack.title}</span>
                    {pack.recommended && <Pill tone="lime">Best match</Pill>}
                  </div>
                  <p className="mt-0.5 text-[11px] text-[var(--jm-muted)]">
                    {pack.added_count}/{pack.total_count} active · {pack.boards.map((b) => b.company).join(', ')}
                  </p>
                </div>
                <ActionButton
                  size="sm"
                  variant={pack.added_count >= pack.total_count ? 'secondary' : 'primary'}
                  disabled={busy || pack.added_count >= pack.total_count}
                  onClick={() =>
                    act(async () => {
                      setStatus('');
                      const res = await request('/api/boards/apply-pack', 'POST', { pack_id: pack.id });
                      setStatus(`Added ${res.added} board(s) from ${pack.title} and queued live sync.`);
                      await Promise.all([refresh(), recommended.refresh()]);
                    })
                  }
                >
                  {pack.added_count >= pack.total_count ? 'Added' : 'Add pack'}
                </ActionButton>
              </div>
            ))}
          </div>
        </div>
      )}
      {items === null && !loadError && <p role="status">Loading job boards…</p>}
      {items?.length === 0 && (
        <EmptyState icon="sources" title="No job boards configured">
          Add a Greenhouse, Lever, or Ashby board below to start ingesting jobs.
        </EmptyState>
      )}

      {!!items?.length && (
        <ul className="record-list">
          {items.map((item) => (
            <li key={item.id} className="record-row">
              <div>
                <strong>{item.company}</strong>{' '}
                <span className="subtle">
                  ({label(item.source)}: {item.board})
                </span>
                <p className="subtle">
                  {item.active_jobs} active jobs · {item.observed_count} last observed
                  {item.last_success_at && ` · Synced ${new Date(item.last_success_at).toLocaleString()}`}
                  {item.failures > 0 && ` · ${item.failures} failures (${item.error_category || 'error'})`}
                </p>
              </div>
              <Badge value={item.enabled ? (item.failures > 0 ? 'failed' : 'applied') : 'saved'} />
              <div className="toolbar">
                <button
                  type="button"
                  className="secondary"
                  disabled={busy || !item.enabled}
                  onClick={() =>
                    act(async () => {
                      setStatus('');
                      await request(`/api/boards/${item.id}/sync`, 'POST');
                      setStatus(`Sync requested for ${item.company}.`);
                    })
                  }
                >
                  Sync
                </button>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      setStatus('');
                      await request(`/api/boards/${item.id}`, 'PATCH', { enabled: !item.enabled });
                      setStatus(`${item.company} ${item.enabled ? 'paused' : 'enabled'}.`);
                      await refresh();
                    })
                  }
                >
                  {item.enabled ? 'Pause' : 'Enable'}
                </button>
                <button
                  type="button"
                  className="quiet"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      setStatus('');
                      await request(`/api/boards/${item.id}`, 'DELETE');
                      setStatus(`Removed ${item.company}.`);
                      await refresh();
                    })
                  }
                >
                  Remove
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-4 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3">
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={probeName}
            onChange={(e) => setProbeName(e.target.value)}
            placeholder="Auto-discover company ATS board (e.g. Cloudflare, Stripe, Figma)…"
            className="flex-1 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
          />
          <ActionButton
            size="sm"
            variant="secondary"
            type="button"
            disabled={busy || probeName.trim().length < 2}
            onClick={() =>
              act(async () => {
                setStatus('');
                const res = await request('/api/boards/probe?company=' + encodeURIComponent(probeName.trim()));
                setProbed(res?.matches || []);
                if (!res?.matches?.length) {
                  setStatus(`No public Greenhouse/Lever/Ashby/Workable/Pinpoint/Rippling feed detected for "${probeName.trim()}". Enter custom slug below.`);
                }
              })
            }
          >
            Probe company ATS
          </ActionButton>
        </div>
        {!!probed.length && (
          <div className="mt-2 flex flex-wrap gap-2">
            {probed.map((m) => (
              <ActionButton
                key={`${m.source}:${m.board}`}
                size="sm"
                type="button"
                onClick={() => {
                  setSource(m.source);
                  setBoard(m.board);
                  setCompany(m.company);
                  setStatus(`Selected ${m.company} (${m.source}: ${m.board}, ${m.active_jobs} open roles). Click Add job board.`);
                }}
              >
                Use {m.source}: {m.board} ({m.active_jobs} jobs)
              </ActionButton>
            ))}
          </div>
        )}
      </div>

      <form onSubmit={addBoard}>
        <div className="form-pair">
          <label>
            Provider
            <select value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="greenhouse">Greenhouse</option>
              <option value="lever">Lever</option>
              <option value="ashby">Ashby</option>
              <option value="workable">Workable</option>
              <option value="pinpoint">Pinpoint</option>
              <option value="rippling">Rippling ATS</option>
              <option value="workday">Workday (host|tenant|site)</option>
              <option value="recruitee">Recruitee</option>
              <option value="himalayas">Himalayas Remote Feed</option>
              <option value="jobicy">Jobicy Remote Feed</option>
              <option value="weworkremotely">We Work Remotely RSS</option>
              <option value="remotive">Remotive Category</option>
              <option value="smartrecruiters">SmartRecruiters</option>
            </select>
          </label>
          <label>
            Board slug / token
            <input
              required
              pattern="[a-zA-Z0-9_.:|/-]{1,200}"
              maxLength={200}
              value={board}
              onChange={(e) => setBoard(e.target.value)}
              placeholder={
                source === 'workday'
                  ? 'company.wd5.myworkdayjobs.com|company|Careers|Chennai'
                  : source === 'weworkremotely'
                    ? 'remote-devops-sysadmin-jobs'
                    : source === 'jobicy'
                      ? 'india or devops'
                      : source === 'himalayas'
                        ? 'devops or all'
                        : source === 'remotive'
                          ? 'devops'
                          : 'e.g. cloudflare'
              }
            />
          </label>
        </div>
        <div className="form-pair">
          <label>
            Company / feed name
            <input
              required
              maxLength={200}
              value={company}
              onChange={(e) => setCompany(e.target.value)}
              placeholder="e.g. Cloudflare"
            />
          </label>
          <label>
            Fast radar interval
            <select value={pollInterval} onChange={(e) => setPollInterval(Number(e.target.value))}>
              <option value={120}>Every 2 min (First-applicant)</option>
              <option value={300}>Every 5 min</option>
              <option value={600}>Every 10 min</option>
              <option value={1800}>Every 30 min</option>
              <option value={3600}>Every 1 hour</option>
            </select>
          </label>
        </div>
        <div>
          <button type="submit" className="secondary" disabled={busy}>
            <Icon name="plus" /> Add job board
          </button>
        </div>
      </form>
    </section>
  );
}
