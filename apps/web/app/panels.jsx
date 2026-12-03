import { ApplicationDetail, ApplicationForm } from "./applications";
import { useEffect, useRef, useState } from 'react';
import Icon from './workspace-icon';
import { Badge, CompanyMark, EmptyState, FieldGroup, FitScore, PanelBar, SearchField, listingLocation } from './workspace-ui';
import ApprovedAnswers from './approved-answers';
import JobReview from './job-review';
import LocationPicker from './location-picker';
import LocationPriorities from './location-priorities';
import RoleEditor from './role-editor';
import Outreach from './outreach';
import ResumeExport from './resume-export';
import Integrations from './integrations';
import { ExternalLink, label, request, useAction } from './client';

function useList(path, key, interval) {
  const [result, setResult] = useState(null);
  const [loadError, setLoadError] = useState('');
  const activePath = useRef(null);
  async function refresh() {
    const data = await request(path);
    if (activePath.current === path) {
      setResult({ path, data });
      setLoadError('');
    }
  }
  useEffect(() => {
    activePath.current = path;
    let active = true;
    let loading = false;
    async function load() {
      if (loading) return;
      loading = true;
      try {
        const data = await request(path);
        if (active) {
          setResult({ path, data });
          setLoadError('');
        }
      } catch (error) {
        if (active) setLoadError(error.message);
      } finally {
        loading = false;
      }
    }
    setLoadError('');
    load();
    const timer = interval && setInterval(() => {
      if (!document.hidden) load();
    }, interval);
    return () => { active = false; activePath.current = null; clearInterval(timer); };
  }, [path, key, interval]);
  const data = result?.path === path ? result.data : null;
  return { items: key ? data?.[key] ?? null : data, data, loadError, refresh };
}

function Feedback({ error, status }) {
  return <>{error && <p role="alert">{error}</p>}{status && <p role="status">{status}</p>}</>;
}

export function Matches() {
  const pageSize = 25;
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [scope, setScope] = useState('preferred');
  const [roles, setRoles] = useState([]);
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();
  const filters = new URLSearchParams({ limit: pageSize, offset });
  if (scope === 'preferred') filters.set('preferred', 'true');
  if (scope.startsWith('role:')) filters.set('role', scope.slice(5));
  if (search) filters.set('q', search);
  const list = useList('/api/matches?' + filters, 'matches', 20000);
  const targetRoles = list.data?.target_roles;
  useEffect(() => {
    if (!targetRoles) return;
    setRoles([...new Set(targetRoles)]);
    if (scope.startsWith('role:') && !targetRoles.includes(scope.slice(5))) {
      setScope('preferred');
      setOffset(0);
    }
  }, [targetRoles, scope]);
  useEffect(() => {
    if (query.trim() === search) return;
    const timer = setTimeout(() => { setOffset(0); setSearch(query.trim()); }, 250);
    return () => clearTimeout(timer);
  }, [query, search]);

  async function mutate(callback, message) {
    setStatus('');
    await callback();
    await list.refresh();
    setStatus(message);
  }
  function changeScope(value) {
    setOffset(0);
    setScope(value);
  }
  const visible = list.items;
  const narrowed = Boolean(search || scope !== 'all' && roles.length);
  return <>
    <PanelBar title="Ranked opportunities"
      description={targetRoles?.length === 0 ? 'Add target roles in Settings to filter these listings.' : undefined}>
      {!!roles.length && <div className="match-role-filter">
        <label htmlFor="match-role">Target role</label>
        <select id="match-role" value={scope} onChange={(event) => changeScope(event.target.value)} disabled={busy}>
          <option value="preferred">My preferred roles</option>
          {roles.map((role) => <option key={role} value={'role:' + role}>{role}</option>)}
          <option value="all">All scored jobs</option>
        </select>
      </div>}
      <SearchField label="Search role, company, or location" value={query}
        onChange={(value) => setQuery(value.slice(0, 160))} />
      <button disabled={busy} onClick={() => act(() => mutate(
      async () => {
        let cursor = 0;
        do {
          const result = await request('/api/matches/rebuild?after_id=' + cursor, 'POST');
          cursor = result.next_after_id;
        } while (cursor !== null);
      }, 'Match refresh finished.'
    ))}><Icon name="refresh" /> Rebuild matches</button></PanelBar>
    <Feedback error={error || list.loadError} status={status} />
    {list.items === null && !list.loadError && <p role="status">Loading matches…</p>}
    {visible?.length === 0 && <EmptyState icon="matches" title={narrowed ? 'No jobs match these filters' : 'No matches yet'}>
      {narrowed ? 'Try another role, clear your search, or rebuild matches after changing your preferences.'
        : 'Approve your profile and rebuild matches to score ingested jobs.'}
    </EmptyState>}
    <div className="cards match-grid">{visible?.map((job) => <article className="card match-card" key={job.job_id}>
      <header className="match-header">
        <div className="role-heading"><CompanyMark company={job.company} /><div><p className="company">{job.company}</p><h3>{job.title}</h3></div></div>
        <FitScore value={job.score} />
      </header>
      <p className="match-meta">{listingLocation(job)}</p>
      {!!job.matched_roles?.length && <ul className="selection-chips" aria-label="Matching target roles">
        {job.matched_roles.map((role) => <li key={role}>{role}</li>)}
      </ul>}
      {job.route && <div className="route-note"><Badge value={job.route.strategy} /><p>{job.route.reason}</p></div>}
      <details className="breakdown"><summary>Match breakdown</summary>
        <p>{job.coverage}% evidence coverage</p>
        {job.components?.location?.evidence && <p className="subtle">
          Location {job.components.location.evidence.geography_matched === true ? 'matches' :
            job.components.location.evidence.geography_matched === false ? 'conflicts' : 'unverified or unspecified'}
          {' · '}Work mode {job.components.location.evidence.mode_matched === true ? 'matches' :
            job.components.location.evidence.mode_matched === false ? 'conflicts' : 'unverified or unspecified'}
        </p>}
        <dl>{Object.entries(job.components || {}).map(([key, component]) =>
          <div key={key}><dt>{label(key)}</dt><dd>{component.value == null ? 'Unknown' : Math.round(component.value * 100) + '%'}</dd></div>
        )}</dl>
        {(job.blockers || []).map((item) => <p key={item}>{label(item)}</p>)}
      </details>
      <details className="breakdown"><summary>Job review and next steps</summary>
        <JobReview jobId={job.job_id} />
        <ResumeExport job={job} />
      </details>
      <div className="toolbar">
        <ExternalLink url={job.apply_url}>Open on employer site</ExternalLink>
        <button className="secondary" disabled={busy} onClick={() => act(() => mutate(
          () => request('/api/applications', 'POST', { job_id: job.job_id }), 'Saved to Applications.'
        ))}>Save</button>
        {job.route?.strategy === 'DIRECT_ATS' && <button disabled={busy} onClick={() => act(() => mutate(
          () => request('/api/dry-runs?job_id=' + job.job_id, 'POST'), 'Preview queued. Check Dry runs for progress.'
        ))}>Queue preview</button>}
      </div>
    </article>)}</div>
    <div className="toolbar pagination">
      <button className="secondary" disabled={!offset || busy} onClick={() => setOffset(offset - pageSize)}>Previous</button>
      <button className="secondary" disabled={!list.data?.has_more || offset >= 10000 || busy}
        onClick={() => setOffset(offset + pageSize)}>Next</button>
    </div>
  </>;
}

export function DryRuns() {
  const list = useList('/api/dry-runs?limit=100', 'runs', 5000);
  const { busy, error, act } = useAction();
  const [selected, select] = useState(null);
  const [reviewOnly, setReviewOnly] = useState(false);
  const [run, setRun] = useState(null);
  const base = selected ? '/api/dry-runs/' + selected.id : null;
  const activeState = list.items?.find((item) => item.id === selected?.id)?.state;
  useEffect(() => {
    if (!base) return;
    let active = true;
    request(base).then((data) => { if (active) setRun(data); })
      .catch((failure) => { if (active) setRun({ error: failure.message }); });
    return () => { active = false; };
  }, [base, activeState]);
  async function review(event) {
    event.preventDefault();
    const approved = event.nativeEvent.submitter?.value === 'approve';
    const answers = approved ? Object.fromEntries(new FormData(event.currentTarget)) : {};
    await act(async () => {
      await request(base + '/review', 'POST', { version: run.review_version, approved, answers });
      setRun(await request(base));
      await list.refresh();
    });
  }
  if (selected) return <>
    <div className="toolbar"><button className="secondary" onClick={() => { select(null); setRun(null); }}>All dry runs</button>
      <button className="secondary" disabled={busy} onClick={() => act(async () => setRun(await request(base)))}>Refresh</button></div>
    <Feedback error={error || run?.error} />
    {!run && <p role="status">Loading preview…</p>}
    {run && !run.error && <article className="card review-detail">
      <PanelBar title={selected.title} description={selected.company}><Badge value={run.state} /></PanelBar>
      {run.reason && <p>{label(run.reason)}</p>}
      <ExternalLink url={run.destination}>Open on employer site</ExternalLink>
      {run.state === 'approved' && <ApprovedAnswers key={run.id} runId={run.id} />}
      <div className="review-layout">
        <div className="review-evidence">{run.artifacts?.map((kind) => <details key={kind}>
          <summary>{kind === 'fields' ? 'Form screenshot' : 'Preview screenshot'}</summary>
          <img loading="lazy" src={base + '/artifacts/' + kind} alt={kind + ' screenshot'} />
        </details>)}</div>
        {run.state === 'needs_approval' && <form className="review-editor" onSubmit={review}>
          <h3>Proposed answers</h3>
          <p className="subtle">Review and edit the answers before approval.</p>
          {run.fields.map((field) => <label key={field.id}>{field.label}{field.required && ' (required)'}
            {['file', 'password', 'hidden'].includes(field.type) ? <span>Complete on the employer site.</span> :
              <textarea name={field.id} maxLength={2000} defaultValue={run.answers[field.id] ?? ''} />}
          </label>)}
          <div className="toolbar"><button disabled={busy} value="approve">Approve preview</button>
            <button className="secondary" disabled={busy} value="reject">Reject preview</button></div>
        </form>}
      </div>
      <details><summary>Activity</summary><ol>{run.audit?.map((entry, index) =>
        <li key={index}>{label(entry.event)} · {new Date(entry.at).toLocaleString()}</li>
      )}</ol></details>
    </article>}
  </>;
  const visible = list.items?.filter((item) => !reviewOnly || item.state === 'needs_approval');
  return <>
    <PanelBar title="Application previews" description="Review draft answers and employer form screenshots.">
      <button className="secondary" disabled={busy} onClick={() => act(list.refresh)}><Icon name="refresh" /> Refresh</button>
    </PanelBar>
    <div className="segmented" role="group" aria-label="Preview filter">
      <button type="button" aria-pressed={!reviewOnly} onClick={() => setReviewOnly(false)}>All previews</button>
      <button type="button" aria-pressed={reviewOnly} onClick={() => setReviewOnly(true)}>Needs review</button>
    </div>
    <Feedback error={error || list.loadError} />
    {list.items === null && !list.loadError && <p role="status">Loading dry runs…</p>}
    {visible?.length === 0 && <EmptyState icon="reviews" title={reviewOnly ? 'Nothing awaiting review' : 'No previews yet'}>
      {!reviewOnly && 'Queue a preview from an eligible match.'}
    </EmptyState>}
    {!!visible?.length && <ul className="record-list">{visible.map((item) => <li className="record-row" key={item.id}>
      <div className="role-heading"><CompanyMark company={item.company} /><div><p className="company">{item.company}</p><h3>{item.title}</h3></div></div>
      <Badge value={item.state} />
      <button className="secondary" onClick={() => select(item)}>Review <Icon name="arrow" /></button>
    </li>)}</ul>}
  </>;
}

export function Applications({ postingDraft, clearPostingDraft }) {
  const [selected, select] = useState(null);
  const [query, setQuery] = useState('');
  const [state, setState] = useState('');
  const list = useList('/api/applications?limit=100', 'applications');
  const { busy, error, act } = useAction();
  if (selected) return <>
    <div className="toolbar"><button className="secondary" onClick={() => select(null)}>All applications</button></div>
    <ApplicationDetail key={selected} id={selected} onChanged={list.refresh} />
  </>;
  const states = [...new Set((list.items || []).map((item) => item.state))].sort();
  const visible = list.items?.filter((item) => (!state || item.state === state) &&
    [item.title, item.company, item.receipt_ref].join(' ').toLowerCase().includes(query.trim().toLowerCase()));
  return <>
    <PanelBar title="Application tracker" description="Find saved roles, receipts, and status updates.">
      <button className="secondary" disabled={busy} onClick={() => act(list.refresh)}><Icon name="refresh" /> Refresh</button>
    </PanelBar>
    <ApplicationForm onSaved={list.refresh} draft={postingDraft} clearDraft={clearPostingDraft} />
    <div className="filter-bar filter-surface">
      <SearchField label="Search applications" value={query} onChange={setQuery} />
      <label className="state-filter"><span className="sr-only">Application status</span><select value={state} onChange={(event) => setState(event.target.value)}>
        <option value="">All statuses</option>{states.map((value) => <option key={value} value={value}>{label(value)}</option>)}
      </select></label>
    </div>
    <Feedback error={error || list.loadError} />
    {list.items === null && !list.loadError && <p role="status">Loading applications…</p>}
    {visible?.length === 0 && <EmptyState icon="applications" title={list.items.length ? 'No matching applications' : 'No applications recorded yet'}>
      {list.items.length ? 'Try a different search or status.' : 'Save a posting or record an employer receipt to start tracking it.'}
    </EmptyState>}
    {!!visible?.length && <ul className="record-list">{visible.map((item) => <li key={item.id} className="record-row">
      <div className="role-heading"><CompanyMark company={item.company} /><div><p className="company">{item.company}</p><h3>{item.title}</h3>
        {(item.applied_on || item.receipt_ref) && <p className="subtle">{[item.applied_on, item.receipt_ref].filter(Boolean).join(' · ')}</p>}
      </div></div>
      <Badge value={item.state} /><button className="secondary" onClick={() => select(item.id)}>Details <Icon name="arrow" /></button>
    </li>)}</ul>}
  </>;
}

export function Settings({ compact = false }) {
  const [prefs, setPrefs] = useState(null);
  const [locations, setLocations] = useState([]);
  const [priorities, setPriorities] = useState([]);
  const [loadError, setLoadError] = useState('');
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();
  useEffect(() => {
    let active = true;
    request('/api/preferences').then((data) => {
      if (active) { setPrefs(data); setLocations(data.locations); setPriorities(data.location_priorities || []); }
    })
      .catch((failure) => { if (active) setLoadError(failure.message); });
    return () => { active = false; };
  }, []);

  function save(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const lines = (key) => fields.get(key).split('\n').map((line) => line.trim()).filter(Boolean);
    act(async () => {
      setStatus('');
      const channels = { ...prefs.channels, employer_ats: {
        ...prefs.channels.employer_ats, enabled: fields.has('employer_ats'),
      }};
      setPrefs(await request('/api/preferences', 'PUT', {
        ...prefs, channels, outreach_tone: fields.get('outreach_tone'),
        tailor_resume: fields.has('tailor_resume'), reuse_answers: fields.has('reuse_answers'),
        discovery_answer: fields.get('discovery_answer').trim(), career_goal_answer: fields.get('career_goal_answer').trim(),
        target_roles: lines('target_roles'), locations, location_priorities: priorities,
        work_modes: fields.getAll('mode'), min_match_score: Number(fields.get('min_match_score')),
        min_route_coverage: Number(fields.get('min_route_coverage')),
        blocked_employers: lines('blocked_employers'),
        notice_days: fields.get('notice_days') === '' ? null : Number(fields.get('notice_days')),
        minimum_salary: fields.get('annual_amount') === '' ? null : {
          annual_amount: Number(fields.get('annual_amount')), currency: fields.get('currency'),
        },
        work_authorization: [
          ...prefs.work_authorization.filter(({ country }) => !['IN', 'US'].includes(country)),
          ...['IN', 'US'].flatMap((country) => fields.get(country) ? [{ country, status: fields.get(country) }] : []),
        ],
      }));
      setStatus('Settings saved. Updating matches…');
      try {
        let cursor = 0;
        do {
          const page = await request('/api/matches/rebuild?after_id=' + cursor, 'POST');
          cursor = page.next_after_id;
        } while (cursor != null);
        setStatus('Settings saved and matches updated.');
      } catch (failure) {
        setStatus('Settings saved. Match refresh requires attention. ' + failure.message);
      }
    });
  }

  return <>
    <Feedback error={error || loadError} status={status} />
    {!prefs && !loadError && <p role="status">Loading preferences…</p>}
    {prefs && <form className="settings-form" onSubmit={save}>
      <FieldGroup title="Search preferences">
        <RoleEditor initial={prefs.target_roles} />
        <LocationPicker values={locations} onChange={setLocations} />
        <div className="work-modes" role="group" aria-label="Work modes">{['remote', 'hybrid', 'onsite'].map((mode) =>
          <label className="check" key={mode}><input type="checkbox" name="mode" value={mode}
            defaultChecked={prefs.work_modes.includes(mode)} /> {mode === 'onsite' ? 'On-site' : mode[0].toUpperCase() + mode.slice(1)}</label>
        )}</div>
        <LocationPriorities values={priorities} places={locations} onChange={setPriorities} />
      </FieldGroup>
      <details className="preference-section"><summary>Application answers and résumé tailoring</summary>
      <FieldGroup title="Application answers">
        <label className="check"><input type="checkbox" name="tailor_resume" defaultChecked={prefs.tailor_resume ?? true} />Prioritize matching skills in résumé previews</label>
        <label className="check"><input type="checkbox" name="reuse_answers" defaultChecked={prefs.reuse_answers} />Reuse these answers for matching questions</label>
        <label>How did you hear about this position?<textarea name="discovery_answer" maxLength={600} defaultValue={prefs.discovery_answer || ''} /></label>
        <label>What are your career goals?<textarea name="career_goal_answer" maxLength={600} defaultValue={prefs.career_goal_answer || ''} /></label>
      </FieldGroup>
      </details><details className="preference-section"><summary>Match and preview rules</summary>
      <FieldGroup title="Match thresholds">
        <div className="form-pair">
          <label>Minimum match score (%) <input type="number" name="min_match_score"
            min="0" max="100" required defaultValue={prefs.min_match_score} /></label>
          <label>Minimum evidence coverage (%) <input type="number" name="min_route_coverage"
            min="0" max="100" required defaultValue={prefs.min_route_coverage} /></label>
        </div>
        <label>Excluded employers <textarea name="blocked_employers" defaultValue={prefs.blocked_employers.join('\n')} /></label>
        <p className="subtle">Enter one employer name per line. Matching uses exact company names.</p>
        <label className="check"><input type="checkbox" name="employer_ats"
          defaultChecked={prefs.channels.employer_ats?.enabled} /> Enable employer ATS previews</label>
      </FieldGroup>
      </details><details className="preference-section"><summary>Compensation and eligibility</summary>
      <FieldGroup title="Compensation and availability">
        <div className="form-pair">
          <label>Minimum annual salary <input type="number" min="1" max="100000000" name="annual_amount" defaultValue={prefs.minimum_salary?.annual_amount ?? ''} /></label>
          <label>Currency <select name="currency" defaultValue={prefs.minimum_salary?.currency ?? 'INR'}>
            {['INR', 'USD', 'EUR', 'GBP', 'CAD', 'AUD', 'SGD'].map((currency) => <option key={currency}>{currency}</option>)}
          </select></label>
        </div>
        <label>Notice period in days <input type="number" min="0" max="365" name="notice_days" defaultValue={prefs.notice_days ?? ''} /></label>
        <p className="subtle">Use 0 for immediate availability.</p>
      </FieldGroup>
      <FieldGroup title="Work authorization">
        {[['IN', 'India'], ['US', 'United States']].map(([code, country]) => <label key={code}>{country}
          <select name={code} defaultValue={prefs.work_authorization.find((entry) => entry.country === code)?.status ?? ''}>
            <option value="">Unspecified</option><option value="authorized">Authorized</option>
            <option value="requires_sponsorship">Requires sponsorship</option><option value="unknown">Unknown</option>
          </select>
        </label>)}
      </FieldGroup>
      </details><details className="preference-section"><summary>Outreach style and message preview</summary>
      <Outreach initial={prefs.outreach_tone} />
      </details><div className="settings-actions"><button disabled={busy}>Save preferences</button></div>
    </form>}
    {!compact && <Integrations />}
  </>;
}
