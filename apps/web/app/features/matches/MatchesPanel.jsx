import { useEffect, useState } from 'react';
import { ExternalLink, label, request, useAction, useLiveResource } from '../../lib/client';
import Icon from '../../components/workspace-icon';
import {
  Badge,
  CompanyMark,
  EmptyState,
  Feedback,
  FitScore,
  PanelBar,
  SearchField,
  listingLocation,
} from '../../components/workspace-ui';
import { Bot, Eye, SlidersHorizontal, Sparkles, ThumbsDown, ThumbsUp } from 'lucide-react';
import { GlassCard, Pill } from '../../components/ui';
import AgentCopilotDrawer from './AgentCopilotDrawer';
import JobReview from './JobReview';
import ResumeTailor from './ResumeTailor';
import RouteEvidence from './RouteEvidence';

export default function MatchesPanel({ initialMatchFilter, clearMatchFilter, openPanel, openWatch }) {
  const pageSize = 25;
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState(initialMatchFilter?.query ?? '');
  const [search, setSearch] = useState(initialMatchFilter?.query ?? '');
  const [scope, setScope] = useState(initialMatchFilter?.scope ?? 'preferred');
  const [skillFilter, setSkillFilter] = useState(initialMatchFilter?.skill ?? '');
  const [categoryFilter, setCategoryFilter] = useState(initialMatchFilter?.category ?? 'all');
  const [seniorityFilter, setSeniorityFilter] = useState(initialMatchFilter?.seniority ?? 'all');
  const [intentOpen, setIntentOpen] = useState(false);
  const [intentSeniorities, setIntentSeniorities] = useState([]);
  const [intentCategories, setIntentCategories] = useState([]);
  const [intentMustSkills, setIntentMustSkills] = useState('');
  const [intentAvoidKw, setIntentAvoidKw] = useState('');
  const [intentBlockedCos, setIntentBlockedCos] = useState('');
  const [dismissMenuJobId, setDismissMenuJobId] = useState(null);
  const [locationFit, setLocationFit] = useState(initialMatchFilter?.locationFit ?? 'all');
  const [strategyFilter, setStrategyFilter] = useState(initialMatchFilter?.strategy ?? 'all');
  const [minScore, setMinScore] = useState(initialMatchFilter?.minScore ?? '');
  const [sort, setSort] = useState(initialMatchFilter?.sort ?? 'fit');
  const [roles, setRoles] = useState([]);
  const [status, setStatus] = useState('');
  const [copilotJob, setCopilotJob] = useState(null);
  const { busy, error, act } = useAction();

  useEffect(() => {
    if (!initialMatchFilter) return;
    setOffset(0);
    setQuery(initialMatchFilter.query ?? '');
    setSearch(initialMatchFilter.query ?? '');
    if (initialMatchFilter.scope !== undefined) setScope(initialMatchFilter.scope);
    if (initialMatchFilter.skill !== undefined) setSkillFilter(initialMatchFilter.skill);
    if (initialMatchFilter.locationFit !== undefined) setLocationFit(initialMatchFilter.locationFit);
    if (initialMatchFilter.strategy !== undefined) setStrategyFilter(initialMatchFilter.strategy);
    if (initialMatchFilter.minScore !== undefined) setMinScore(initialMatchFilter.minScore);
    if (initialMatchFilter.sort !== undefined) setSort(initialMatchFilter.sort);
    clearMatchFilter?.();
  }, [initialMatchFilter, clearMatchFilter]);

  const filters = new URLSearchParams({ limit: pageSize, offset, sort });
  if (scope === 'preferred') filters.set('preferred', 'true');
  if (scope.startsWith('role:')) filters.set('role', scope.slice(5));
  if (skillFilter) filters.set('skill', skillFilter);
  if (categoryFilter && categoryFilter !== 'all') filters.set('category', categoryFilter);
  if (seniorityFilter && seniorityFilter !== 'all') filters.set('seniority', seniorityFilter);
  if (locationFit && locationFit !== 'all') filters.set('location_fit', locationFit);
  if (strategyFilter && strategyFilter !== 'all') filters.set('strategy', strategyFilter);
  if (minScore !== '') filters.set('min_score', minScore);
  if (search) filters.set('q', search);

  const list = useLiveResource('/api/matches?' + filters, {
    key: 'matches',
    scopes: [
      'job_matches',
      'job_routes',
      'job_route_evidence',
      'jobs',
      'preferences',
      'profile_revisions',
      'tracked_applications',
    ],
    fallbackInterval: 20000,
  });

  const targetRoles = list.data?.target_roles;
  const facets = list.data?.facets;
  const counts = facets?.counts;
  const threshold = facets?.min_match_score ?? 75;

  useEffect(() => {
    const intent = facets?.intent;
    if (!intent) return;
    setIntentSeniorities(intent.target_seniorities || []);
    setIntentCategories(intent.target_categories || []);
    setIntentMustSkills((intent.must_have_skills || []).join(', '));
    setIntentAvoidKw((intent.avoid_keywords || []).join(', '));
    setIntentBlockedCos((intent.blocked_employers || []).join(', '));
  }, [facets?.intent]);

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
    const timer = setTimeout(() => {
      setOffset(0);
      setSearch(query.trim());
    }, 250);
    return () => clearTimeout(timer);
  }, [query, search]);

  async function mutate(callback, message) {
    setStatus('');
    await callback();
    await list.refresh();
    setStatus(message);
  }

  function resetAllFilters() {
    setOffset(0);
    setQuery('');
    setSearch('');
    setScope(roles.length ? 'preferred' : 'all');
    setSkillFilter('');
    setCategoryFilter('all');
    setSeniorityFilter('all');
    setLocationFit('all');
    setStrategyFilter('all');
    setMinScore('');
    setSort('fit');
  }

  const visible = list.items;
  const hasActiveFilters = Boolean(
    search ||
      skillFilter ||
      categoryFilter !== 'all' ||
      seniorityFilter !== 'all' ||
      locationFit !== 'all' ||
      strategyFilter !== 'all' ||
      minScore !== '' ||
      (scope !== 'all' && roles.length)
  );

  return (
    <>
      <PanelBar
        title="Ranked opportunities"
        description={
          targetRoles?.length === 0
            ? 'Add target roles in Settings or sync from Profile to prioritize matching jobs.'
            : counts
              ? `${counts.preferred} preferred-role · ${counts.skill_matches} résumé-skill · ${counts.no_blockers} unblocked · ${counts.actionable} actionable`
              : undefined
        }
      >
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            act(() =>
              mutate(async () => {
                let cursor = 0;
                do {
                  const result = await request('/api/matches/rebuild?after_id=' + cursor, 'POST');
                  cursor = result.next_after_id;
                } while (cursor !== null);
              }, 'Match refresh finished.')
            )
          }
        >
          <Icon name="refresh" /> Rebuild matches
        </button>
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() =>
            act(() =>
              mutate(async () => {
                let cursor = 0;
                do {
                  const result = await request('/api/routes/rebuild?after_id=' + cursor, 'POST');
                  cursor = result.next_after_id;
                } while (cursor !== null);
              }, 'Application routes refreshed.')
            )
          }
        >
          Refresh routes
        </button>
        <button
          type="button"
          className="secondary"
          onClick={() => setIntentOpen((o) => !o)}
        >
          <SlidersHorizontal className="inline h-3.5 w-3.5 mr-1" />
          {intentOpen ? 'Hide Intent Brain' : 'Tune My Intent'}
        </button>
      </PanelBar>

      {intentOpen && (
        <GlassCard className="mb-4 p-4 space-y-3 border-emerald-500/35 bg-emerald-500/5" aria-label="User intent profile editor">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="flex items-center gap-1.5 text-sm font-bold text-[var(--jm-text)]">
                <Sparkles className="h-4 w-4 text-emerald-400" />
                User-First Intent Profile (Categories, Seniority, Must-Haves &amp; Dealbreakers)
              </h3>
              <p className="text-xs text-[var(--jm-muted)]">
                Teach Jobmate what you actually want and reject — just like LinkedIn &amp; Naukri&apos;s personalized intent ranker.
              </p>
            </div>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <span className="mb-1.5 block text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                Target Seniority Levels (leave empty for all)
              </span>
              <div className="flex flex-wrap gap-1.5">
                {[
                  ['entry', 'Entry / Intern'],
                  ['mid', 'Mid Level'],
                  ['senior', 'Senior'],
                  ['staff', 'Staff / Principal / Architect'],
                  ['management', 'Lead / Engineering Mgr'],
                ].map(([val, lbl]) => {
                  const active = intentSeniorities.includes(val);
                  return (
                    <button
                      key={val}
                      type="button"
                      className="skill-chip-filter"
                      aria-pressed={active}
                      onClick={() =>
                        setIntentSeniorities((prev) =>
                          prev.includes(val) ? prev.filter((x) => x !== val) : [...prev, val]
                        )
                      }
                    >
                      {lbl}
                    </button>
                  );
                })}
              </div>
            </div>
            <div>
              <span className="mb-1.5 block text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                Target Standardized Categories
              </span>
              <div className="flex flex-wrap gap-1.5">
                {[
                  'Cloud / DevOps / SRE',
                  'Backend / Platform',
                  'Cybersecurity / AppSec',
                  'Data / AI / ML',
                  'Frontend / Design',
                  'Product / Leadership',
                ].map((cat) => {
                  const active = intentCategories.includes(cat);
                  return (
                    <button
                      key={cat}
                      type="button"
                      className="skill-chip-filter"
                      aria-pressed={active}
                      onClick={() =>
                        setIntentCategories((prev) =>
                          prev.includes(cat) ? prev.filter((x) => x !== cat) : [...prev, cat]
                        )
                      }
                    >
                      {cat}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <label className="text-xs font-medium text-[var(--jm-text)]">
              Must-Have Core Stack (comma separated)
              <input
                type="text"
                value={intentMustSkills}
                onChange={(e) => setIntentMustSkills(e.target.value)}
                placeholder="e.g. AWS, Kubernetes, Terraform"
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
              />
            </label>
            <label className="text-xs font-medium text-[var(--jm-text)]">
              Dealbreaker / Avoid Keywords
              <input
                type="text"
                value={intentAvoidKw}
                onChange={(e) => setIntentAvoidKw(e.target.value)}
                placeholder="e.g. SAP, Mainframe, Support L1, Cobol"
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
              />
            </label>
            <label className="text-xs font-medium text-[var(--jm-text)]">
              Excluded Companies
              <input
                type="text"
                value={intentBlockedCos}
                onChange={(e) => setIntentBlockedCos(e.target.value)}
                placeholder="Comma separated companies to exclude"
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
              />
            </label>
          </div>
          <div className="flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                act(() =>
                  mutate(async () => {
                    const parseCsv = (s) =>
                      s
                        .split(',')
                        .map((x) => x.trim())
                        .filter(Boolean);
                    await request('/api/preferences/intent', 'POST', {
                      target_seniorities: intentSeniorities,
                      target_categories: intentCategories,
                      must_have_skills: parseCsv(intentMustSkills).slice(0, 15),
                      avoid_keywords: parseCsv(intentAvoidKw).slice(0, 25),
                      blocked_employers: parseCsv(intentBlockedCos).slice(0, 100),
                    });
                    let cursor = 0;
                    do {
                      const page = await request('/api/matches/rebuild?after_id=' + cursor, 'POST');
                      cursor = page.next_after_id;
                    } while (cursor !== null);
                    setIntentOpen(false);
                  }, 'Intent profile saved & all opportunities re-ranked.')
                )
              }
            >
              Save Intent &amp; Re-rank Matches
            </button>
          </div>
        </GlassCard>
      )}

      <section className="filter-surface profile-filter-panel" aria-label="Profile-based filters">
        <div className="filter-bar matches-controls">
          {!!roles.length && (
            <div className="match-role-filter">
              <label htmlFor="match-role">Profile role</label>
              <select
                id="match-role"
                value={scope}
                onChange={(e) => {
                  setOffset(0);
                  setScope(e.target.value);
                }}
                disabled={busy}
              >
                <option value="preferred">My preferred roles ({counts?.preferred ?? '…'})</option>
                {roles.map((role) => (
                  <option key={role} value={'role:' + role}>
                    {role}
                  </option>
                ))}
                <option value="all">All scored jobs ({counts?.total ?? '…'})</option>
              </select>
            </div>
          )}

          <div className="match-role-filter">
            <label htmlFor="match-location-fit">Profile eligibility</label>
            <select
              id="match-location-fit"
              value={locationFit}
              onChange={(e) => {
                setOffset(0);
                setLocationFit(e.target.value);
              }}
              disabled={busy}
            >
              <option value="all">All eligibility states</option>
              <option value="resume_skills">Has résumé skill match ({counts?.skill_matches ?? '…'})</option>
              <option value="matched">Matches my location ({counts?.location_matched ?? '…'})</option>
              <option value="no_blockers">No profile blockers ({counts?.no_blockers ?? '…'})</option>
            </select>
          </div>

          <div className="match-role-filter">
            <label htmlFor="match-strategy">Route strategy</label>
            <select
              id="match-strategy"
              value={strategyFilter}
              onChange={(e) => {
                setOffset(0);
                setStrategyFilter(e.target.value);
              }}
              disabled={busy}
            >
              <option value="all">All routes</option>
              <option value="actionable">Actionable ({counts?.actionable ?? '…'})</option>
              <option value="DIRECT_ATS">Direct ATS</option>
              <option value="REFERRAL_FIRST">Referral first</option>
              <option value="EMAIL_RECRUITER">Email recruiter</option>
              <option value="PORTAL_APPLY">Portal apply</option>
              <option value="SKIP">Skip</option>
            </select>
          </div>

          <div className="match-role-filter">
            <label htmlFor="match-min-score">Min score</label>
            <select
              id="match-min-score"
              value={minScore}
              onChange={(e) => {
                setOffset(0);
                setMinScore(e.target.value);
              }}
              disabled={busy}
            >
              <option value="">Any score</option>
              <option value="25">25%+</option>
              <option value="40">40%+</option>
              <option value="60">60%+</option>
              <option value={String(threshold)}>My threshold ({threshold}%+)</option>
            </select>
          </div>

          <div className="match-role-filter">
            <label htmlFor="match-seniority">Seniority level</label>
            <select
              id="match-seniority"
              value={seniorityFilter}
              onChange={(e) => {
                setOffset(0);
                setSeniorityFilter(e.target.value);
              }}
              disabled={busy}
            >
              <option value="all">All seniority tiers</option>
              <option value="entry">Entry / Intern</option>
              <option value="mid">Mid Level</option>
              <option value="senior">Senior</option>
              <option value="staff">Staff / Principal</option>
              <option value="management">Manager / Lead</option>
            </select>
          </div>

          <div className="match-role-filter">
            <label htmlFor="match-sort">Sort by</label>
            <select
              id="match-sort"
              value={sort}
              onChange={(e) => {
                setOffset(0);
                setSort(e.target.value);
              }}
              disabled={busy}
            >
              <option value="fit">Best profile fit</option>
              <option value="skills">Most résumé skill overlap</option>
              <option value="recent">Newest ingested</option>
            </select>
          </div>

          <SearchField
            label="Search role, company, or location"
            value={query}
            onChange={(value) => setQuery(value.slice(0, 160))}
          />

          {hasActiveFilters && (
            <button type="button" className="quiet" onClick={resetAllFilters}>
              Clear filters
            </button>
          )}
        </div>

        {!!facets?.categories?.length && (
          <div className="skill-filter-bar" role="group" aria-label="Filter by standardized job category">
            <span className="subtle">Categories:</span>
            <button
              type="button"
              className="skill-chip-filter"
              aria-pressed={categoryFilter === 'all'}
              onClick={() => {
                setOffset(0);
                setCategoryFilter('all');
              }}
            >
              All Categories
            </button>
            {facets.categories.map((item) => (
              <button
                key={item.category}
                type="button"
                className="skill-chip-filter"
                aria-pressed={categoryFilter === item.category}
                onClick={() => {
                  setOffset(0);
                  setCategoryFilter(categoryFilter === item.category ? 'all' : item.category);
                }}
              >
                {item.category} ({item.count})
              </button>
            ))}
          </div>
        )}

        {!!facets?.skills?.length && (
          <div className="skill-filter-bar" role="group" aria-label="Filter by résumé skill">
            <span className="subtle">Profile skills:</span>
            <button
              type="button"
              className="skill-chip-filter"
              aria-pressed={!skillFilter}
              onClick={() => {
                setOffset(0);
                setSkillFilter('');
              }}
            >
              All skills
            </button>
            {facets.skills.map((item) => (
              <button
                key={item.skill}
                type="button"
                className="skill-chip-filter"
                aria-pressed={skillFilter === item.skill}
                onClick={() => {
                  setOffset(0);
                  setSkillFilter(skillFilter === item.skill ? '' : item.skill);
                }}
              >
                {item.skill} ({item.count})
              </button>
            ))}
          </div>
        )}
      </section>

      <Feedback error={error || list.loadError} status={status} />
      {list.items === null && !list.loadError && <p role="status">Loading matches…</p>}
      {visible?.length === 0 && (
        <EmptyState icon="matches" title={hasActiveFilters ? 'No jobs match these profile filters' : 'No matches yet'}>
          {hasActiveFilters
            ? 'Try widening your location, score, or skill filters, or switch to All scored jobs.'
            : 'Approve your profile and rebuild matches to score ingested jobs.'}
        </EmptyState>
      )}

      <div className="cards match-grid">
        {visible?.map((job) => (
          <article className="card match-card" key={job.job_id}>
            <header className="match-header">
              <div className="role-heading">
                <CompanyMark company={job.company} />
                <div>
                  <p className="company">{job.company}</p>
                  <h3>{job.title}</h3>
                </div>
              </div>
              <FitScore value={job.score} />
            </header>
            <p className="match-meta">
              {listingLocation(job)}
              {job.category && (
                <>
                  {' · '}
                  <Pill tone="sky">{job.category}</Pill>
                </>
              )}
              {job.seniority && (
                <>
                  {' '}
                  <Pill tone="neutral">{label(job.seniority)}</Pill>
                </>
              )}
              {job.ats_type && (
                <>
                  {' · '}
                  <span className="mini-chip">{label(job.ats_type)}</span>
                </>
              )}
              {job.first_seen_at && Date.now() - new Date(job.first_seen_at).getTime() < 86_400_000 && (
                <>
                  {' '}
                  <span className="mini-chip chip-positive">New &lt;24h</span>
                </>
              )}
              {job.quality?.location_tier && (
                <>
                  {' '}
                  <span className="mini-chip chip-positive">{job.quality.location_tier}</span>
                </>
              )}
              {job.quality?.source_label && (
                <>
                  {' '}
                  <span className={`mini-chip ${job.quality.is_agency ? 'chip-gap' : 'chip-positive'}`}>
                    {job.quality.source_label}
                  </span>
                </>
              )}
              {job.quality?.freshness_label && (
                <>
                  {' '}
                  <span className={`mini-chip ${job.quality.freshness === 'stale' ? 'chip-gap' : ''}`}>
                    {job.quality.freshness_label}
                  </span>
                </>
              )}
              {job.quality?.referrer_count > 0 && (
                <>
                  {' '}
                  <span className="mini-chip chip-positive">Referrer Linked</span>
                </>
              )}
            </p>

            {!!job.matched_roles?.length && (
              <ul className="selection-chips" aria-label="Matching target roles">
                {job.matched_roles.map((role) => (
                  <li key={role}>{role}</li>
                ))}
              </ul>
            )}

            {!!job.matched_skills?.length && (
              <ul className="selection-chips" aria-label="Matched résumé skills">
                {job.matched_skills.slice(0, 6).map((s) => (
                  <li key={s} className="chip-positive">
                    {s}
                  </li>
                ))}
                {job.missing_skills?.length > 0 && (
                  <li className="chip-gap">+{job.missing_skills.length} gap skills</li>
                )}
              </ul>
            )}

            {job.route && (
              <div className="route-note">
                <Badge value={job.route.strategy} />
                <p>{job.route.reason}</p>
              </div>
            )}

            <details className="breakdown">
              <summary>Match breakdown</summary>
              <p>{job.coverage}% evidence coverage</p>
              {job.components?.location?.evidence && (
                <p className="subtle">
                  Location{' '}
                  {job.components.location.evidence.geography_matched === true
                    ? 'matches'
                    : job.components.location.evidence.geography_matched === false
                      ? 'conflicts'
                      : 'unverified or unspecified'}
                  {' · '}Work mode{' '}
                  {job.components.location.evidence.mode_matched === true
                    ? 'matches'
                    : job.components.location.evidence.mode_matched === false
                      ? 'conflicts'
                      : 'unverified or unspecified'}
                </p>
              )}
              <dl>
                {Object.entries(job.components || {}).map(([key, component]) => (
                  <div key={key}>
                    <dt>{label(key)}</dt>
                    <dd>{component.value == null ? 'Unknown' : Math.round(component.value * 100) + '%'}</dd>
                  </div>
                ))}
              </dl>
              {(job.blockers || []).map((item) => (
                <p key={item}>{label(item)}</p>
              ))}
            </details>

            <details className="breakdown">
              <summary>Tailored résumé, job review &amp; contacts</summary>
              <ResumeTailor job={job} />
              <JobReview jobId={job.job_id} />
              <RouteEvidence jobId={job.job_id} onUpdated={list.refresh} />
            </details>

            <div className="toolbar">
              <button
                type="button"
                className="inline-flex items-center gap-1.5 rounded-xl bg-[var(--jm-accent)] px-3 py-1.5 text-xs font-semibold text-[var(--jm-accent-ink)] hover:brightness-105"
                onClick={() =>
                  setCopilotJob({
                    id: job.job_id,
                    title: job.title,
                    company: job.company,
                    score: job.score,
                    ats_type: job.ats_type,
                  })
                }
              >
                <Bot className="h-3.5 w-3.5" /> AI Copilot
              </button>
              <ExternalLink url={job.apply_url}>Open on employer site</ExternalLink>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() =>
                  act(() =>
                    mutate(
                      () => request('/api/applications', 'POST', { job_id: job.job_id }),
                      'Saved to Applications.'
                    )
                  )
                }
              >
                Save
              </button>
              {job.route?.strategy === 'DIRECT_ATS' && (
                <>
                  {openWatch && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        act(async () => {
                          const res = await request('/api/dry-runs/watch-run', 'POST', { job_id: job.job_id });
                          if (res?.id) openWatch(res.id);
                        })
                      }
                    >
                      <Eye className="inline h-3.5 w-3.5 mr-1" /> Watch &amp; Apply
                    </button>
                  )}
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() =>
                      act(() =>
                        mutate(
                          () => request('/api/dry-runs?job_id=' + job.job_id, 'POST'),
                          'Preview queued. Check Dry runs for progress.'
                        )
                      )
                    }
                  >
                    Queue preview
                  </button>
                </>
              )}
              {openPanel && (
                <button
                  type="button"
                  className="secondary"
                  onClick={() => {
                    try {
                      window.sessionStorage.setItem('jm_coach_job_id', String(job.job_id));
                    } catch {
                      // ignore storage restriction
                    }
                    openPanel('Interview Coach');
                  }}
                >
                  Prep Interview
                </button>
              )}
              <button
                type="button"
                className="secondary"
                disabled={busy}
                aria-pressed={job.feedback_signal === 'interested'}
                onClick={() =>
                  act(() =>
                    mutate(
                      () =>
                        request(`/api/matches/${job.job_id}/feedback`, 'POST', {
                          signal: 'interested',
                          reason: '',
                        }),
                      'Marked Interested — similar roles & stacks boosted.'
                    )
                  )
                }
              >
                <ThumbsUp className="inline h-3.5 w-3.5 mr-1" />
                {job.feedback_signal === 'interested' ? 'Boosted' : 'More like this'}
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => setDismissMenuJobId(dismissMenuJobId === job.job_id ? null : job.job_id)}
              >
                <ThumbsDown className="inline h-3.5 w-3.5 mr-1" /> Not relevant
              </button>
            </div>
            {dismissMenuJobId === job.job_id && (
              <div className="mt-2 flex flex-wrap items-center gap-1.5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-2 text-xs">
                <span className="font-semibold text-[var(--jm-muted)] mr-1">Teach Jobmate why:</span>
                {[
                  ['too_senior', 'Too senior'],
                  ['wrong_role', 'Wrong role'],
                  ['wrong_location', 'Wrong location'],
                  ['avoid_company', `Avoid ${job.company}`],
                  ['wrong_stack', 'Wrong tech stack'],
                ].map(([reasonKey, reasonLabel]) => (
                  <button
                    key={reasonKey}
                    type="button"
                    className="skill-chip-filter"
                    disabled={busy}
                    onClick={() =>
                      act(async () => {
                        setDismissMenuJobId(null);
                        const res = await request(`/api/matches/${job.job_id}/feedback`, 'POST', {
                          signal: 'not_relevant',
                          reason: reasonKey,
                        });
                        await list.refresh();
                        setStatus(
                          res.learned_rule
                            ? `Hidden from feed & learned: ${res.learned_rule}.`
                            : 'Hidden from matches to sharpen recommendations.'
                        );
                      })
                    }
                  >
                    {reasonLabel}
                  </button>
                ))}
              </div>
            )}
          </article>
        ))}
      </div>

      <div className="toolbar pagination">
        <button
          type="button"
          className="secondary"
          disabled={!offset || busy}
          onClick={() => setOffset(offset - pageSize)}
        >
          Previous
        </button>
        <button
          type="button"
          className="secondary"
          disabled={!list.data?.has_more || offset >= 10000 || busy}
          onClick={() => setOffset(offset + pageSize)}
        >
          Next
        </button>
      </div>
      <AgentCopilotDrawer job={copilotJob} open={Boolean(copilotJob)} onClose={() => setCopilotJob(null)} />
    </>
  );
}
