'use client';

import { lazy, Suspense, useEffect, useState } from 'react';
import Summary from './summary';
import QuickSettings from './quick-settings';
import Icon from './workspace-icon';
import { readPostingHandoff } from './posting-handoff';
import { request, useAction } from './client';

const Matches = lazy(() => import('./panels').then(({ Matches }) => ({ default: Matches })));
const Applications = lazy(() => import('./panels').then(({ Applications }) => ({ default: Applications })));
const DryRuns = lazy(() => import('./panels').then(({ DryRuns }) => ({ default: DryRuns })));
const Settings = lazy(() => import('./panels').then(({ Settings }) => ({ default: Settings })));
const Profile = lazy(() => import('./profile'));

const pages = {
  Summary: { slug: 'summary', icon: 'overview', panel: Summary },
  Matches: { slug: 'matches', icon: 'matches', panel: Matches },
  Applications: { slug: 'applications', icon: 'applications', panel: Applications },
  'Dry runs': { slug: 'dry-runs', icon: 'reviews', panel: DryRuns },
  Profile: { slug: 'profile', icon: 'profile', panel: Profile },
  Settings: { slug: 'settings', icon: 'settings', panel: Settings },
};

const viewFromUrl = () => {
  const slug = new URLSearchParams(window.location.search).get('view');
  return Object.keys(pages).find((view) => pages[view].slug === slug) ?? 'Summary';
};

export default function Workspace() {
  const [collapsed, setCollapsed] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [view, setView] = useState('Summary');
  const [owner, setOwner] = useState(null);
  const [postingDraft, setPostingDraft] = useState(null);
  const { busy, error, act } = useAction();
  const Panel = pages[view].panel;

  useEffect(() => {
    const draft = readPostingHandoff(window.location.hash);
    if (draft) {
      setPostingDraft(draft);
      const url = new URL(window.location.href);
      url.searchParams.set('view', 'applications');
      url.hash = '';
      window.history.replaceState(window.history.state, '', url);
    }
    try { setCollapsed(localStorage.getItem('jobmate-sidebar') === 'collapsed'); } catch {}
    function syncView() { setView(viewFromUrl()); }
    syncView();
    window.addEventListener('popstate', syncView);

    let active = true;
    request('/api/auth/status').then(({ owner }) => {
      if (!active) return;
      if (owner) setOwner(owner);
      else window.location.replace('/');
    }).catch((failure) => { if (active) setOwner({ error: failure.message }); });
    return () => { active = false; window.removeEventListener('popstate', syncView); };
  }, []);

  function openPanel(next) {
    setMenuOpen(false);
    if (next === view) {
      if (menuOpen) document.getElementById('workspace-main')?.focus();
      return;
    }
    const url = new URL(window.location.href);
    url.searchParams.set('view', pages[next].slug);
    window.history.pushState(window.history.state, '', url);
    setView(next);
    document.getElementById('workspace-main')?.focus();
  }

  return (
    <div className="shell" data-collapsed={collapsed}>
      <a className="skip-link" href="#workspace-main">Skip to content</a>
      <aside className="sidebar">
        <div className="sidebar-head">
          <a className="brand" href="/workspace/"><span className="brand-mark" aria-hidden="true"><Icon name="brand" /></span><span className="brand-text">Jobmate</span></a>
          <button type="button" className="collapse-toggle" aria-controls="workspace-navigation"
            aria-expanded={!collapsed} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => {
              setCollapsed(!collapsed);
              try { localStorage.setItem('jobmate-sidebar', collapsed ? 'expanded' : 'collapsed'); } catch {}
            }}><Icon name={collapsed ? 'expand' : 'collapse'} /></button>
          <button type="button" className="menu-toggle" aria-controls="workspace-navigation"
            aria-label="Menu" aria-expanded={menuOpen} onClick={() => setMenuOpen(!menuOpen)}>
            <Icon name={menuOpen ? 'close' : 'menu'} />
          </button>
        </div>
        <nav id="workspace-navigation" aria-label="Workspace" data-open={menuOpen}>
          {Object.entries(pages).map(([item, page]) => (
            <button key={item} type="button" aria-current={view === item ? 'page' : undefined}
              title={item} onClick={() => openPanel(item)}><Icon name={page.icon} /><span>{item}</span></button>
          ))}
        </nav>
        <div className="account">
          {owner?.email && <div className="account-identity"><span aria-hidden="true">{owner.email.charAt(0).toUpperCase()}</span><span className="account-email">{owner.email}</span></div>}
          <div className="account-actions">
            <a href="/" title="Account"><Icon name="profile" /><span>Account</span></a>
            {owner?.email && <button type="button" className="quiet" disabled={busy} onClick={() => act(async () => {
              await request('/api/session', 'DELETE');
              window.location.replace('/?session=signed-out');
            })} title="Sign out"><Icon name="logout" /><span>Sign out</span></button>}
          </div>
        </div>
      </aside>
      <main id="workspace-main" tabIndex={-1}>
        <header className="page-header">
          <h1>{view}</h1>
          {owner?.email && <QuickSettings openPanel={openPanel} view={view} />}
        </header>
        {(owner?.error || error) && <p role="alert">{owner?.error || error}</p>}
        {owner?.email ? <div className="panel-enter" key={view}>
          <Suspense fallback={<p className="panel-loading" role="status">Loading {view.toLowerCase()}…</p>}>
            <Panel openPanel={openPanel} postingDraft={postingDraft} clearPostingDraft={() => setPostingDraft(null)} />
          </Suspense>
        </div> : !owner?.error && <p role="status">Loading workspace…</p>}
      </main>
    </div>
  );
}
