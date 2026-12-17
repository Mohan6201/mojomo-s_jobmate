'use client';

import { lazy, Suspense, useEffect, useState } from 'react';
import { Command, Eye, Link2, Radio, Sparkles } from 'lucide-react';
import LiveWatchDrawer from './components/LiveWatchDrawer';
import SummaryPanel from './features/summary/SummaryPanel';
import QuickSettings from './components/quick-settings';
import { ActionButton, DialogModal, Pill, ToastProvider, useToast } from './components/ui';
import Icon from './components/workspace-icon';
import { ThemeToggle } from './components/workspace-ui';
import { readPostingHandoff } from './lib/posting-handoff';
import { WorkspaceEventsContext, request, useAction, useWorkspaceEventsProvider } from './lib/client';

const MatchesPanel = lazy(() => import('./features/matches/MatchesPanel'));
const ApplicationsPanel = lazy(() => import('./features/applications/ApplicationsPanel'));
const DryRunsPanel = lazy(() => import('./features/dry-runs/DryRunsPanel'));
const UpdatesPanel = lazy(() => import('./features/updates/UpdatesPanel'));
const LinkedInStudioPanel = lazy(() => import('./features/linkedin/LinkedInStudioPanel'));
const InterviewCoachPanel = lazy(() => import('./features/interview/InterviewCoachPanel'));
const ResumeStudioPanel = lazy(() => import('./features/resume-studio/ResumeStudioPanel'));
const SettingsPanel = lazy(() => import('./features/settings/SettingsPanel'));
const ProfilePanel = lazy(() => import('./features/profile/ProfilePanel'));

const pages = {
  Summary: { slug: 'summary', icon: 'overview', panel: SummaryPanel },
  Matches: { slug: 'matches', icon: 'matches', panel: MatchesPanel },
  Applications: { slug: 'applications', icon: 'applications', panel: ApplicationsPanel },
  'Dry runs': { slug: 'dry-runs', icon: 'reviews', panel: DryRunsPanel },
  Updates: { slug: 'updates', icon: 'updates', panel: UpdatesPanel },
  'LinkedIn Studio': { slug: 'linkedin', icon: 'linkedin', panel: LinkedInStudioPanel },
  'Interview Coach': { slug: 'interview-coach', icon: 'coach', panel: InterviewCoachPanel },
  'Résumé Studio': { slug: 'resume-studio', icon: 'resume', panel: ResumeStudioPanel },
  Profile: { slug: 'profile', icon: 'profile', panel: ProfilePanel },
  Settings: { slug: 'settings', icon: 'settings', panel: SettingsPanel },
};

const navSections = [
  { label: 'Command & Pipeline', items: ['Summary', 'Matches', 'Applications', 'Dry runs'] },
  { label: 'Career Studios', items: ['Résumé Studio', 'LinkedIn Studio', 'Interview Coach'] },
  { label: 'Workspace', items: ['Updates', 'Profile', 'Settings'] },
];

const viewFromUrl = () => {
  const slug = new URLSearchParams(window.location.search).get('view');
  return Object.keys(pages).find((view) => pages[view].slug === slug) ?? 'Summary';
};

export default function Workspace() {
  function openWatch(runId) {
    if (runId) setWatchRunId(runId);
  }

  async function openLatestWatch() {
    try {
      const data = await request('/api/dry-runs?limit=15');
      const runs = data?.runs || [];
      const active =
        runs.find((r) => r.state === 'inspecting' || r.state === 'queued') ||
        runs.find((r) => r.state === 'needs_approval') ||
        runs[0];
      if (active?.id) {
        setWatchRunId(active.id);
      } else {
        openPanel('Matches');
        pushToast('Pick any job card and click Watch & Apply to watch the agent live.', { tone: 'info' });
      }
    } catch {
      openPanel('Dry runs');
    }
  }

  return (
    <ToastProvider>
      <WorkspaceShell />
    </ToastProvider>
  );
}

function WorkspaceShell() {
  const { push: pushToast } = useToast();
  const [collapsed, setCollapsed] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [view, setView] = useState('Summary');
  const [owner, setOwner] = useState(null);
  const [postingDraft, setPostingDraft] = useState(null);
  const [matchFilter, setMatchFilter] = useState(null);
  const [dryRunFilter, setDryRunFilter] = useState(null);
  const [captureOpen, setCaptureOpen] = useState(false);
  const [captureUrl, setCaptureUrl] = useState('');
  const [captureCompany, setCaptureCompany] = useState('');
  const [captureTitle, setCaptureTitle] = useState('');
  const [captureDesc, setCaptureDesc] = useState('');
  const [captureNotice, setCaptureNotice] = useState('');
  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState('');
  const [watchRunId, setWatchRunId] = useState(null);
  const [watchRefreshKey, setWatchRefreshKey] = useState(0);
  const { busy, error, act } = useAction();
  const events = useWorkspaceEventsProvider(Boolean(owner?.email));
  const Panel = pages[view].panel;

  useEffect(() => {
    if (!events.lastEvent) return;
    const scope = events.lastEvent.scope;
    if (scope === 'agent_runs' || scope === 'notification_deliveries' || scope === 'job_observations') {
      pushToast('Live workspace update', {
        detail:
          scope === 'agent_runs'
            ? 'Multi-agent evaluation completed.'
            : scope === 'notification_deliveries'
              ? 'Outbound alert delivered.'
              : 'New job observations synced.',
        tone: 'success',
      });
    }
  }, [events.lastEvent, pushToast]);

  useEffect(() => {
    const draft = readPostingHandoff(window.location.hash);
    if (draft) {
      setPostingDraft(draft);
      const url = new URL(window.location.href);
      url.searchParams.set('view', 'applications');
      url.hash = '';
      window.history.replaceState(window.history.state, '', url);
    }
    try {
      setCollapsed(localStorage.getItem('jobmate-sidebar') === 'collapsed');
    } catch {}
    function syncView() {
      setView(viewFromUrl());
    }
    syncView();
    window.addEventListener('popstate', syncView);
    const onShortcut = (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 'k') {
        ev.preventDefault();
        setCmdOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', onShortcut);

    let active = true;
    request('/api/auth/status')
      .then(({ owner: account }) => {
        if (!active) return;
        if (account) setOwner(account);
        else window.location.replace('/');
      })
      .catch((failure) => {
        if (active) setOwner({ error: failure.message });
      });
    function openWatch(runId) {
    if (runId) setWatchRunId(runId);
  }

  async function openLatestWatch() {
    try {
      const data = await request('/api/dry-runs?limit=15');
      const runs = data?.runs || [];
      const active =
        runs.find((r) => r.state === 'inspecting' || r.state === 'queued') ||
        runs.find((r) => r.state === 'needs_approval') ||
        runs[0];
      if (active?.id) {
        setWatchRunId(active.id);
      } else {
        openPanel('Matches');
        pushToast('Pick any job card and click Watch & Apply to watch the agent live.', { tone: 'info' });
      }
    } catch {
      openPanel('Dry runs');
    }
  }

  return () => {
      active = false;
      window.removeEventListener('popstate', syncView);
      window.removeEventListener('keydown', onShortcut);
    };
  }, []);

  function openPanel(next, options = null) {
    setMenuOpen(false);
    if (next === 'Matches' && options) {
      setMatchFilter(options);
    }
    if (next === 'Dry runs' && options) {
      setDryRunFilter(options);
    }
    if (next === view && !options) {
      if (menuOpen) document.getElementById('workspace-main')?.focus();
      return;
    }
    const url = new URL(window.location.href);
    url.searchParams.set('view', pages[next].slug);
    window.history.pushState(window.history.state, '', url);
    setView(next);
    document.getElementById('workspace-main')?.focus();
  }

  function openWatch(runId) {
    if (runId) setWatchRunId(runId);
  }

  async function openLatestWatch() {
    try {
      const data = await request('/api/dry-runs?limit=15');
      const runs = data?.runs || [];
      const active =
        runs.find((r) => r.state === 'inspecting' || r.state === 'queued') ||
        runs.find((r) => r.state === 'needs_approval') ||
        runs[0];
      if (active?.id) {
        setWatchRunId(active.id);
      } else {
        openPanel('Matches');
        pushToast('Pick any job card and click Watch & Apply to watch the agent live.', { tone: 'info' });
      }
    } catch {
      openPanel('Dry runs');
    }
  }

  return (
    <WorkspaceEventsContext.Provider value={events}>
      <div className="shell" data-collapsed={collapsed}>
        <a className="skip-link" href="#workspace-main">
          Skip to content
        </a>
        <aside className="sidebar">
          <div className="sidebar-head">
            <a className="brand" href="/workspace/">
              <span className="brand-mark" aria-hidden="true">
                <Icon name="brand" />
              </span>
              <span className="brand-text">Jobmate</span>
            </a>
            <button
              type="button"
              className="collapse-toggle"
              aria-controls="workspace-navigation"
              aria-expanded={!collapsed}
              title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              onClick={() => {
                setCollapsed(!collapsed);
                try {
                  localStorage.setItem('jobmate-sidebar', collapsed ? 'expanded' : 'collapsed');
                } catch {}
              }}
            >
              <Icon name={collapsed ? 'expand' : 'collapse'} />
            </button>
            <button
              type="button"
              className="menu-toggle"
              aria-controls="workspace-navigation"
              aria-label="Menu"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen(!menuOpen)}
            >
              <Icon name={menuOpen ? 'close' : 'menu'} />
            </button>
          </div>
          <nav id="workspace-navigation" aria-label="Workspace" data-open={menuOpen}>
            {navSections.map((sec) => (
              <div key={sec.label} className="contents sm:block">
                <div className="nav-section-label">{sec.label}</div>
                {sec.items.map((item) => {
                  const page = pages[item];
                  return (
                    <button
                      key={item}
                      type="button"
                      aria-current={view === item ? 'page' : undefined}
                      title={item}
                      onClick={() => openPanel(item)}
                    >
                      <Icon name={page.icon} />
                      <span>{item}</span>
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
          <div className="account">
            {owner?.email && (
              <div className="account-identity" title={`${owner.email} (${owner.role || 'member'})`}>
                <span aria-hidden="true">{owner.email.charAt(0).toUpperCase()}</span>
                <span className="account-email">{owner.email}</span>
                <Pill tone={owner.role === 'admin' ? 'lime' : 'neutral'}>{owner.role || 'member'}</Pill>
              </div>
            )}
            <div className="account-actions">
              <a href="/?account=1" title="Account & Sessions">
                <Icon name="profile" />
                <span>Account</span>
              </a>
              {owner?.email && (
                <button
                  type="button"
                  className="quiet"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      await request('/api/session', 'DELETE');
                      window.location.replace('/?session=signed-out');
                    })
                  }
                  title="Sign out"
                >
                  <Icon name="logout" />
                  <span>Sign out</span>
                </button>
              )}
            </div>
          </div>
        </aside>
        <main id="workspace-main" tabIndex={-1}>
          <header className="page-header">
            <div className="flex flex-wrap items-center gap-3">
              <h1>{view}</h1>
              {owner?.email && (
                <Pill tone={events.live ? 'emerald' : 'amber'}>
                  <Radio className="h-3 w-3" />
                  {events.live
                    ? events.transport === 'websocket'
                      ? 'WS Live'
                      : 'SSE Live'
                    : 'Reconnecting'}
                </Pill>
              )}
            </div>
            <div className="header-actions">
              {owner?.email && (
                <>
                  <ActionButton size="sm" variant="secondary" type="button" onClick={openLatestWatch} className="whitespace-nowrap">
                    <Eye className="h-3.5 w-3.5 text-[var(--jm-accent)]" />
                    <span>Watch Live</span>
                  </ActionButton>
                  <ActionButton size="sm" variant="secondary" type="button" onClick={() => setCmdOpen(true)} className="whitespace-nowrap">
                    <Command className="h-3.5 w-3.5 shrink-0" />
                    <span>Search / Actions</span>
                    <kbd className="rounded border border-[var(--jm-border)] bg-[var(--jm-surface)] px-1.5 py-0.5 font-sans text-[10px] leading-none text-[var(--jm-muted)]">
                      Ctrl+K
                    </kbd>
                  </ActionButton>
                  <ActionButton
                    size="sm"
                    type="button"
                    onClick={() => {
                      setCaptureNotice('');
                      setCaptureOpen(true);
                    }}
                  >
                    <Link2 className="h-3.5 w-3.5" /> Capture URL
                  </ActionButton>
                </>
              )}
              <ThemeToggle />
              {owner?.email && <QuickSettings openPanel={openPanel} view={view} />}
            </div>
          </header>
          {(owner?.error || error) && <p role="alert">{owner?.error || error}</p>}
          {owner?.email ? (
            <div className="panel-enter" key={view}>
              <Suspense fallback={<p className="panel-loading" role="status">Loading {view.toLowerCase()}…</p>}>
                <Panel
                  openPanel={openPanel}
                  openWatch={openWatch}
                  watchRefreshKey={watchRefreshKey}
                  postingDraft={postingDraft}
                  clearPostingDraft={() => setPostingDraft(null)}
                  initialMatchFilter={matchFilter}
                  clearMatchFilter={() => setMatchFilter(null)}
                  initialDryRunFilter={dryRunFilter}
                  clearDryRunFilter={() => setDryRunFilter(null)}
                />
              </Suspense>
            </div>
          ) : (
            !owner?.error && <p role="status">Loading workspace…</p>
          )}
        </main>
      </div>

      <DialogModal
        open={captureOpen}
        onClose={() => setCaptureOpen(false)}
        title="Capture Live Posting (LinkedIn, Naukri, Workday, ATS)"
        description="Paste any direct posting link to score fit, check blockers, and generate tailored assets immediately."
      >
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            act(async () => {
              setCaptureNotice('');
              const res = await request('/api/jobs/capture', 'POST', {
                apply_url: captureUrl.trim(),
                company: captureCompany.trim(),
                title: captureTitle.trim(),
                description: captureDesc.trim(),
                run_agents: true,
              });
              setCaptureUrl('');
              setCaptureCompany('');
              setCaptureTitle('');
              setCaptureDesc('');
              setCaptureNotice(res.agent_run?.summary || `Captured ${res.job?.title}`);
              openPanel('Matches', { scope: 'all', sort: 'recent' });
            });
          }}
        >
          <input
            required
            type="url"
            value={captureUrl}
            onChange={(e) => setCaptureUrl(e.target.value)}
            placeholder="https://www.linkedin.com/jobs/view/... or Naukri / ATS link"
            className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
          />
          <div className="grid grid-cols-2 gap-2">
            <input
              required
              value={captureCompany}
              onChange={(e) => setCaptureCompany(e.target.value)}
              placeholder="Company (e.g. Cloudflare)"
              className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
            />
            <input
              required
              value={captureTitle}
              onChange={(e) => setCaptureTitle(e.target.value)}
              placeholder="Role Title (e.g. Senior DevOps Engineer)"
              className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
            />
          </div>
          <textarea
            rows={4}
            value={captureDesc}
            onChange={(e) => setCaptureDesc(e.target.value)}
            placeholder="Optional: paste key requirements or full JD for exact ATS keyword scoring…"
            className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
          />
          {captureNotice && <p className="text-xs text-emerald-400">{captureNotice}</p>}
          <div className="flex justify-end gap-2">
            <ActionButton variant="ghost" type="button" onClick={() => setCaptureOpen(false)}>
              Cancel
            </ActionButton>
            <ActionButton type="submit" loading={busy}>
              <Sparkles className="h-3.5 w-3.5" /> Capture &amp; Run AI Copilot
            </ActionButton>
          </div>
        </form>
      </DialogModal>

      <DialogModal
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        title="Command Palette (⌘K)"
        description="Jump to any section or launch an immediate workflow."
        disableAnimation
      >
        <div className="space-y-3">
          <input
            autoFocus
            value={cmdQuery}
            onChange={(e) => setCmdQuery(e.target.value)}
            placeholder="Type a view or action (matches, updates, linkedin, coach, capture)…"
            className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
          />
          <div className="space-y-1.5">
            {[
              ...Object.keys(pages).map((name) => ({
                label: `Go to ${name}`,
                hint: 'Navigation',
                run: () => openPanel(name),
              })),
              {
                label: 'Open Updates Inbox & 7:00 AM Digest',
                hint: 'Updates Hub',
                run: () => openPanel('Updates'),
              },
              {
                label: 'Optimize LinkedIn Profile (4-Part Diff)',
                hint: 'LinkedIn Studio',
                run: () => openPanel('LinkedIn Studio'),
              },
              {
                label: 'Start AI Mock Interview (5-Question Kit)',
                hint: 'Interview Coach',
                run: () => openPanel('Interview Coach'),
              },
              {
                label: 'Open ATS Résumé Designer & Scorer',
                hint: 'Résumé Studio',
                run: () => openPanel('Résumé Studio'),
              },
              {
                label: 'Capture Live Job URL (LinkedIn / Naukri / ATS)',
                hint: 'First-Applicant Intake',
                run: () => {
                  setCaptureNotice('');
                  setCaptureOpen(true);
                },
              },
            ]
              .filter((item) => item.label.toLowerCase().includes(cmdQuery.trim().toLowerCase()))
              .map((item) => (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => {
                    setCmdOpen(false);
                    setCmdQuery('');
                    item.run();
                  }}
                  className="flex w-full items-center justify-between rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-left text-xs hover:border-[var(--jm-accent)]"
                >
                  <span className="font-semibold text-[var(--jm-text)]">{item.label}</span>
                  <span className="text-[11px] text-[var(--jm-muted)]">{item.hint}</span>
                </button>
              ))}
          </div>
        </div>
      </DialogModal>
      <LiveWatchDrawer
        runId={watchRunId}
        onClose={() => setWatchRunId(null)}
        openPanel={openPanel}
        onResolved={() => setWatchRefreshKey((k) => k + 1)}
      />
    </WorkspaceEventsContext.Provider>
  );
}
