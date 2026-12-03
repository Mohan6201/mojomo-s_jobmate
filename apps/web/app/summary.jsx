import { useEffect, useRef, useState } from 'react';
import { label, request } from './client';
import Icon from './workspace-icon';
import { FitScore, listingLocation } from './workspace-ui';

const dateTime = new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata',
});

export default function Summary({ openPanel }) {
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState('');
  const [live, setLive] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const refreshNow = useRef(null);

  useEffect(() => {
    let active = true;
    let loading = false;
    let refreshPending = false;
    let connected = false;
    let lastFetch = 0;
    let controller;
    async function refresh() {
      if (loading) {
        refreshPending = true;
        return;
      }
      loading = true;
      lastFetch = Date.now();
      setRefreshing(true);
      controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 12000);
      try {
        const data = await request('/api/summary', 'GET', undefined, controller.signal);
        if (active) {
          setSummary(data);
          setError('');
        }
      } catch (failure) {
        if (active) setError(failure.name === 'AbortError' ? 'The server took too long to respond.' : failure.message);
      } finally {
        clearTimeout(timeout);
        loading = false;
        if (active) setRefreshing(false);
        if (active && refreshPending) {
          refreshPending = false;
          refresh();
        }
      }
    }
    refreshNow.current = refresh;
    const stream = typeof EventSource === 'function' ? new EventSource('/api/workspace/events') : null;
    stream?.addEventListener('refresh', () => {
      if (!active) return;
      connected = true;
      setLive(true);
      if (!document.hidden) refresh();
    });
    stream?.addEventListener('error', () => {
      connected = false;
      if (active) setLive(false);
    });
    stream?.addEventListener('signed-out', () => {
      stream.close();
      window.location.replace('/');
    });
    refresh();
    const timer = setInterval(() => {
      if (!document.hidden && !loading && Date.now() - lastFetch >= (connected ? 30000 : 5000)) refresh();
    }, 5000);
    document.addEventListener('visibilitychange', refreshWhenVisible);
    window.addEventListener('online', refreshWhenVisible);
    window.addEventListener('focus', refreshWhenVisible);
    function refreshWhenVisible() {
      if (!document.hidden) refresh();
    }
    return () => {
      active = false;
      stream?.close();
      refreshNow.current = null;
      controller?.abort();
      window.removeEventListener('online', refreshWhenVisible);
      window.removeEventListener('focus', refreshWhenVisible);
      clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshWhenVisible);
    };
  }, []);

  const refreshButton = <button className="secondary" disabled={refreshing}
    onClick={() => refreshNow.current?.()}>{refreshing ? 'Refreshing…' : 'Refresh now'}</button>;
  if (!summary) return error ? <><p role="alert">{error}</p>{refreshButton}</> : <p role="status">Loading summary…</p>;

  return <>
    {error && <p role="alert">Refresh failed. {error}</p>}
    <section className="overview-hero" aria-labelledby="briefing-title">
      <div className="briefing">
        <p className="briefing-date">{new Intl.DateTimeFormat('en-IN', {
          weekday: 'long', day: 'numeric', month: 'long', timeZone: 'Asia/Kolkata',
        }).format(new Date(summary.as_of))}</p>
        <h2 id="briefing-title">Track every opening in one place</h2>
        <p className="briefing-caption">Review new matches and keep your applications moving.</p>
        <div className="toolbar">
          <button type="button" className="hero-action" onClick={() => openPanel('Matches')}>
            Browse matches <Icon name="arrow" />
          </button>
        </div>
      </div>
      <div className="briefing-queue">
        <strong>{summary.awaiting_review_count}</strong> {summary.awaiting_review_count === 1 ? 'preview' : 'previews'} awaiting review
        <div><button type="button" className="quiet" onClick={() => openPanel('Dry runs')}>Open previews <Icon name="arrow" /></button></div>
      </div>
    </section>
    <div className="summary-meta">
      <p className="sync-status"><span className={live ? 'sync-dot live' : 'sync-dot'} aria-hidden="true"></span>
        {live ? 'Live updates connected' : 'Refreshing periodically'} <span>· Updated {dateTime.format(new Date(summary.as_of))} IST</span>
      </p>
      {refreshButton}
    </div>
    <div className="summary-metrics">
      <Metric value={summary.new_listing_count} title="New listings in 24 hours" icon="matches" action="View matches"
        onClick={() => openPanel('Matches')} />
      <Metric value={summary.awaiting_review_count} title="Previews awaiting review" icon="reviews" action="View dry runs"
        onClick={() => openPanel('Dry runs')} />
      <Metric value={summary.submitted_today_count} title="Confirmed submissions today (IST)" icon="applications" action="View applications"
        onClick={() => openPanel('Applications')} />
    </div>
    <div className="summary-lists">
      <section className="card">
        <h2><Icon name="matches" /> Latest active listings</h2>
        {summary.recent_listings.length === 0 ? <p className="empty">No active listings have been ingested.</p> :
          <ul className="summary-list">{summary.recent_listings.map((job) => <li key={job.id}>
            <div><strong>{job.title}</strong><span>{job.company}</span>
              <span>{listingLocation(job)}</span>
              <time dateTime={job.first_seen_at}>{dateTime.format(new Date(job.first_seen_at))}</time>
            </div>
            <FitScore value={job.score} compact />
          </li>)}</ul>}
      </section>
      <section className="card">
        <h2><Icon name="activity" /> Application activity</h2>
        {summary.application_activity.length === 0 ? <p className="empty">No application updates in the last 24 hours.</p> :
          <ul className="summary-list">{summary.application_activity.map((event) => <li key={event.event_id}>
            <div><strong>{event.title}</strong><span>{event.company} · <span className="state" data-state={event.state}>{label(event.state)}</span></span></div>
            <time dateTime={event.occurred_at}>{dateTime.format(new Date(event.occurred_at))}</time>
          </li>)}</ul>}
      </section>
    </div>
  </>;
}

function Metric({ value, title, icon, action, onClick }) {
  return <section className="card summary-metric">
    <div className="metric-heading"><span className="metric-icon"><Icon name={icon} /></span><h2>{title}</h2></div>
    <p>{value}</p>
    <button type="button" className="quiet metric-link" onClick={onClick}>{action} <Icon name="arrow" /></button>
  </section>;
}
