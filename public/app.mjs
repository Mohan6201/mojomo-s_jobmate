import { defaultProfile, sampleProfile, demoJobs, stages, splitList, extractSkills, scoreJob, makeKit, webUrl, findDuplicate, blockers, nextStep, jobActivity, recommendRoute } from './model.mjs';
import { automationPage, connectionSettings, bindAutomation, refreshAutomation, setAutomationDraft, recordManualApplication, requestAutomation } from './automation-ui.mjs';
import { bindUpdates, storeUpdates, updatesPage } from './updates.mjs';
import { batchLinks, isFresh, outcomeTypes, calendarInvite, collectTimeline, kitFingerprint } from './workflows.mjs';

const storageKey = 'career-ops-v1';
const tabs = { overview: 'Overview', discover: 'Discover jobs', queue: 'Review queue', pipeline: 'Applications', activity: 'Results', updates: 'Updates', automation: 'Autopilot', outreach: 'Outreach', profile: 'Search profile', sources: 'Job sources', settings: 'Settings' };
const view = document.querySelector('#view');
const dialog = document.querySelector('#dialog');
const notice = document.querySelector('#notice');
let noticeTimer;
let filter = { query: '', mode: 'Any', source: 'Any' };
let activityFilter = 'All';
let liveSearch = { query: '', country: 'IN', jobs: [], page: 0, hasMore: false, pending: false, message: '' };
let current;
let automationSnapshot;
let activeDraft = 'highlights';
let localDrafts = false;
fetch('./api/config').then(response => response.ok ? response.json() : null)
  .then(config => { localDrafts = config?.localDrafts === true; }).catch(() => {});

function readState() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved && Array.isArray(saved.jobs) && Array.isArray(saved.boards)) {
      return { ...saved, showDemo: saved.demoOptIn === true && saved.showDemo === true,
        profile: { ...defaultProfile, ...saved.profile } };
    }
  } catch {}
  return { profile: { ...defaultProfile }, jobs: [], boards: [], showDemo: false };
}

let state = readState();

const esc = (value = '') => String(value).replace(/[&<>"']/g, char =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
const time = () => new Date().toISOString();
const day = value => value ? new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(new Date(value)) : '';
const options = (values, selected) => values.map(value => '<option' + (value === selected ? ' selected' : '') + '>' + esc(value) + '</option>').join('');
const tab = () => Object.hasOwn(tabs, location.hash.slice(1)) ? location.hash.slice(1) : 'overview';
const btn = (action, label, style = 'outline', id = '') => '<button type="button" class="button ' + style + '" data-action="' + action + '" data-id="' + esc(id) + '">' + label + '</button>';
const tracked = () => state.jobs.filter(job => job.stage && (state.showDemo || job.source !== 'Demo'));
const blockedCompany = company => (state.excludedCompanies || []).includes(company.trim().toLowerCase());
const catalog = () => [...state.jobs, ...(state.showDemo ? demoJobs.filter(job => !state.jobs.some(item => item.id === job.id)) : [])]
  .filter(job => (state.showDemo || job.source !== 'Demo') && !job.skipped && !blockedCompany(job.company) &&
    (!job.expiresAt || job.expiresAt > Date.now()));
const getJob = id => state.jobs.find(job => job.id === id) || liveSearch.jobs.find(job => job.id === id) ||
  (state.showDemo ? demoJobs.find(job => job.id === id) : undefined);
const matchFor = job => scoreJob(job.source === 'Demo' && !state.profile.skills && !state.profile.resume ? sampleProfile : state.profile, job);
const stageBadge = stage => '<span class="pill stage-' + esc(stage.toLowerCase()) + '">' + esc(stage) + '</span>';
const initials = name => name.split(/\s+/).slice(0, 2).map(part => part[0]).join('').toUpperCase();
const scoreBadge = match => match.score === null ? '<span class="pill neutral">Unscored</span>' :
  '<span class="pill ' + (match.score >= 75 ? 'strong' : 'neutral') + '">' + match.score + '% match</span>';

function save() {
  try { localStorage.setItem(storageKey, JSON.stringify(state)); }
  catch { notify('Browser storage is unavailable or full. Recent changes may be lost after reload.'); }
}

function notify(message) {
  clearTimeout(noticeTimer);
  if (dialog.open) {
    const status = dialog.querySelector('.dialog-status');
    if (status) status.textContent = message;
    return;
  }
  notice.textContent = message;
  notice.classList.add('visible');
  noticeTimer = setTimeout(() => notice.classList.remove('visible'), 4200);
}

function title(label, heading, copy) {
  return '<div class="page-heading"><span class="eyebrow">' + label + '</span><h1>' + heading + '</h1><p>' + copy + '</p></div>';
}

function empty(message, action = '') {
  return '<div class="empty"><span aria-hidden="true">◇</span><p>' + message + '</p>' + action + '</div>';
}

function rows(jobs) {
  if (!jobs.length) return empty('No jobs match this view.');
  return '<div class="job-list">' + jobs.map(job => {
    const match = matchFor(job);
    const id = esc(job.id);
    return '<article class="job"><span class="company-mark tone-' + (job.company.charCodeAt(0) % 4 || 0) + '" aria-hidden="true">' + esc(initials(job.company)) + '</span>' +
      '<div class="job-copy"><button class="job-title" data-action="job" data-id="' + id + '">' + esc(job.title) + '</button>' +
      '<div class="meta">' + esc(job.company) + ' · ' + esc(job.location) + ' · ' + esc(job.mode) + (['Demo', 'Himalayas'].includes(job.source) ? ' · ' + job.source : '') + '</div>' +
      (job.skills.length ? '<div class="tags">' + job.skills.slice(0, 4).map(skill => '<span>' + esc(skill) + '</span>').join('') + '</div>' : '') + '</div>' +
      '<div class="job-side">' + scoreBadge(match) + (job.stage ? stageBadge(job.stage) : btn('save-job', 'Save job', 'text-button', job.id)) + '</div></article>';
  }).join('') + '</div>';
}

function ranked(jobs) {
  return jobs.slice().sort((a, b) => (matchFor(b).score ?? -1) - (matchFor(a).score ?? -1));
}

function workspaceStatus() {
  const settings = automationSnapshot?.settings;
  return '<section class="control-strip"><div><h2>Autopilot</h2><p>' +
    (settings ? esc(settings.mode) + ' mode · ' + (settings.paused ? 'Paused' : 'Running') : 'Checking worker status…') +
    '</p></div><a class="button outline" href="#automation">Open Autopilot</a></section>';
}

function overview() {
  const items = tracked();
  const realJobs = state.jobs.filter(job => job.source !== 'Demo');
  const awaiting = items.filter(nextStep);
  const recent = items.flatMap(jobActivity).sort((a, b) => b.at.localeCompare(a.at)).slice(0, 4);
  const applied = items.filter(job => job.appliedAt);
  const interviews = items.filter(job => job.stage === 'Interview' || job.stage === 'Offer');
  const recommendation = ranked(catalog().filter(job => !job.stage)).slice(0, 4);
  return '<section class="hero"><div class="hero-copy"><span class="hero-label"><span></span> YOUR JOB SEARCH</span>' +
    '<h1>' + (state.profile.name ? 'Your next move, ' + esc(state.profile.name.split(' ')[0]) + '.' : 'Make your next move.') + '</h1>' +
    '<p>Discover roles that fit, prepare each application, and keep track of every next step.</p><div class="hero-actions">' +
    '<a class="button lime" href="#discover">Explore jobs</a><a class="button ghost" href="#profile">Set up search profile</a></div></div>' +
    '<div class="hero-art" aria-hidden="true"><div class="orbit orbit-one"></div><div class="orbit orbit-two"></div><div class="orbit orbit-three"></div><div class="orbit-core"><span>✳</span></div><i class="star one"></i><i class="star two"></i><i class="star three"></i></div></section>' +
    workspaceStatus() + '<section class="stats" aria-label="Application metrics">' +
    metric('⌕', 'Jobs discovered', realJobs.length, 'Imported or added manually', 'discover') +
    metric('◷', 'Needs attention', awaiting.length, 'Drafts and application handoffs', 'queue') +
    metric('✓', 'Applications sent', applied.length, 'Confirmed by you', 'activity') +
    metric('◈', 'Interviews & offers', interviews.length, 'Active opportunities', 'pipeline') + '</section>' +
    '<div class="columns"><section class="panel"><div class="panel-head"><div><h2>Recommended roles</h2><p>' +
    (recommendation.some(job => job.source === 'Demo') ? 'Includes sample jobs. Demo scores use an example profile until you add your own.' : 'Ranked by résumé and preference match.') +
    '</p></div><a class="text-link" href="#discover">Discover jobs</a></div>' +
    (recommendation.length ? rows(recommendation) : empty('Search live listings or import a company job board.',
      '<a class="button outline" href="#discover">Search live jobs</a>')) + '</section>' +
    '<aside class="side-stack"><section class="panel side-panel"><div class="mini-icon">◎</div><h2>Search preferences</h2>' +
    '<dl><dt>Target roles</dt><dd>' + esc(state.profile.roles || 'Any role') + '</dd><dt>Locations</dt><dd>' + esc(state.profile.locations || 'Any location') +
    '</dd><dt>Work mode</dt><dd>' + esc(state.profile.mode) + '</dd></dl><a class="button outline" href="#profile">Edit preferences</a></section>' +
    '<section class="panel side-panel"><div class="mini-icon">◷</div><h2>Recent activity</h2>' +
    (recent.length ? '<ul class="activity">' + recent.map(event => '<li><strong>' + esc(event.label) + '</strong> ' + esc(event.job.title) +
      '<small>' + day(event.at) + '</small></li>').join('') + '</ul><a class="text-link" href="#activity">View activity</a>' :
      '<p>Saved jobs and application updates will appear here.</p>') + '</section></aside></div>';
}

function metric(icon, label, value, detail, href) {
  return '<a class="metric" href="#' + href + '"><span class="mini-icon" aria-hidden="true">' + icon + '</span><span class="metric-label">' + label + '</span><strong>' + value + '</strong><small>' + detail + '</small></a>';
}

function discover() {
  const query = liveSearch.query || splitList(state.profile.roles)[0] || '';
  const jobs = ranked(liveSearch.jobs.filter(job => !blockedCompany(job.company) &&
    (!job.expiresAt || job.expiresAt > Date.now())).map(job => findDuplicate(state.jobs, job) || job).filter(job => !job.skipped));
  return title('DISCOVERY', 'Discover jobs', 'Search remote openings or browse roles you imported.') +
    '<section class="panel form-panel"><div class="panel-head"><div><h2>Search live remote jobs</h2>' +
    '<p>Listings from <a class="text-link" href="https://himalayas.app" target="_blank" rel="noopener noreferrer">Himalayas</a>. ' +
    'For hybrid and onsite roles, <a class="text-link" href="#sources">import a company job board</a>.</p></div></div>' +
    '<form id="live-search-form"><div class="form-grid"><label>Job title<input name="query" required maxlength="100" value="' +
    esc(query) + '" placeholder="DevOps Engineer"></label><label>Country code<input name="country" required maxlength="2" pattern="[A-Za-z]{2}" value="' +
    esc(liveSearch.country) + '" placeholder="IN"></label></div><div class="form-foot"><button class="button primary"' +
    (liveSearch.pending ? ' disabled' : '') + '>Search live jobs</button>' +
    '<a class="text-link" href="https://himalayas.app/jobs/countries/india" target="_blank" rel="noopener noreferrer">Browse India jobs on Himalayas</a>' +
    '<p class="inline-status" role="status">' + esc(liveSearch.message) + '</p></div></form>' +
    (jobs.length ? rows(jobs) : '') + (liveSearch.hasMore ? '<div class="form-foot">' +
    '<button type="button" class="button outline" data-action="live-next"' + (liveSearch.pending ? ' disabled' : '') + '>Load more</button></div>' : '') +
    '</section><section class="panel"><div class="panel-head"><h2>Workspace jobs</h2></div><div class="filters"><label class="search-label">Search jobs<input id="query" type="search" value="' + esc(filter.query) + '" placeholder="Search title, company or skill"></label>' +
    '<label>Work mode<select id="mode-filter">' + options(['Any', 'Remote', 'Hybrid', 'Onsite', 'Unspecified'], filter.mode) + '</select></label>' +
    '<label>Source<select id="source-filter">' + options(['Any', 'Greenhouse', 'Lever', 'Ashby', 'Himalayas', 'Manual', ...(state.showDemo ? ['Demo'] : [])], filter.source) + '</select></label>' +
    '<a class="button outline" href="#sources">Manage sources</a></div><div id="results"></div></section>';
}

function updateResults() {
  const results = document.querySelector('#results');
  if (!results) return;
  const search = filter.query.trim().toLowerCase();
  const jobs = ranked(catalog().filter(job => (filter.mode === 'Any' || job.mode === filter.mode) &&
    (filter.source === 'Any' || job.source === filter.source) &&
    [job.title, job.company, job.location, ...job.skills, job.description].join(' ').toLowerCase().includes(search)));
  results.innerHTML = '<p class="result-count" aria-live="polite">' + jobs.length + ' ' + (jobs.length === 1 ? 'role' : 'roles') + '</p>' + rows(jobs);
}

function queue() {
  const items = tracked().filter(job => !job.skipped && !blockedCompany(job.company)).map(job => ({ job, step: nextStep(job) }))
    .filter(item => item.step).sort((a, b) => a.step.priority - b.step.priority);
  return title('APPLICATIONS', 'Review queue', 'See the next action for every saved role you’re preparing to apply for.') +
    '<section class="panel"><div class="panel-head"><div><h2>Needs attention</h2><p>' + items.length +
    (items.length === 1 ? ' role' : ' roles') + '</p></div><a class="button outline" href="#pipeline">Application tracker</a></div>' +
    (items.length ? '<ul class="queue-items">' + items.map(({ job, step }) =>
      '<li><div><h3>' + esc(step.label) + '</h3><p>' + esc(job.title) + ' · ' + esc(job.company) +
      (job.source === 'Demo' ? ' · Demo' : '') + '</p><p class="meta">' + esc(step.detail) + '</p></div>' +
      btn('job', 'Review', 'outline', job.id) + '</li>').join('') + '</ul>' :
      empty('You’re caught up. Save a role to add it to your review queue.', '<a class="button outline" href="#discover">Find jobs</a>')) + '</section>';
}

function activity() {
  const events = tracked().filter(job => job.source !== 'Demo').flatMap(jobActivity)
    .filter(event => activityFilter === 'All' || event.kind === activityFilter)
    .sort((a, b) => b.at.localeCompare(a.at));
  return title('PROGRESS', 'Results', 'See the application submissions, referrals, and stage changes you recorded.') +
    '<section class="panel"><div class="activity-filter"><label>Activity type<select id="activity-filter">' +
    options(['All', 'Applications', 'Referrals', 'Stage'], activityFilter) + '</select></label></div>' +
    (events.length ? '<ul class="event-list">' + events.map(({ job, label, at }) =>
      '<li><div><h3>' + esc(label) + '</h3><p><button class="job-title" data-action="job" data-id="' + esc(job.id) + '">' +
      esc(job.title) + '</button> <span class="meta">· ' + esc(job.company) + '</span></p></div>' +
      '<time datetime="' + esc(at) + '">' + day(at) + '</time></li>').join('') + '</ul>' :
      empty('There’s no recorded activity for this filter.')) + '</section>';
}

function pipeline() {
  const items = tracked();
  return title('PIPELINE', 'Applications', 'Move roles through review, submission, interviews, and offers.') +
    '<section class="panel"><div class="panel-head"><div><h2>Application tracker</h2><p>' + items.length + ' tracked ' + (items.length === 1 ? 'role' : 'roles') + '</p></div><a class="button outline" href="#discover">Find jobs</a></div>' +
    (items.length ? '<div class="tracker">' + stages.map(stage => {
      const jobs = items.filter(job => job.stage === stage);
      return jobs.length ? '<div class="stage-group"><h3>' + stage + ' <span>' + jobs.length + '</span></h3>' + rows(jobs) + '</div>' : '';
    }).join('') + '</div>' : empty('Save a role from Discover to start tracking it.')) + '</section>';
}

function outreach() {
  const items = tracked().filter(job => job.kit);
  return title('REFERRALS', 'Outreach', 'Prepare referral messages and keep track of the people you’ve contacted.') +
    '<section class="panel"><div class="panel-head"><div><h2>Referral drafts</h2><p>Open a draft to edit the contact, copy the message, or record when you sent it.</p></div></div>' +
    (items.length ? '<div class="job-list">' + items.map(job =>
      '<article class="job"><span class="company-mark tone-0" aria-hidden="true">✉</span><div class="job-copy"><button class="job-title" data-action="referral" data-id="' + esc(job.id) + '">' + esc(job.title) + '</button><div class="meta">' +
      esc(job.company) + ' · ' + esc(job.contact || 'No contact yet') + '</div></div><div class="job-side">' +
      (job.outreachAt ? '<span class="pill strong">Sent ' + day(job.outreachAt) + '</span>' : '<span class="pill neutral">Draft</span>') +
      btn('referral', 'Open draft', 'text-button', job.id) + '</div></article>').join('') + '</div>' :
      empty('Prepare an application kit from any saved role to create a referral draft.', '<a class="button outline" href="#pipeline">Open applications</a>')) + '</section>';
}

function profile() {
  const p = state.profile;
  return title('PREFERENCES', 'Search profile', 'Add your experience and preferences to get a match score and application drafts grounded in your background.') +
    '<form class="panel form-panel" id="profile-form"><div class="panel-head"><div><h2>Candidate details</h2><p>Your profile is saved in this browser.</p></div>' + btn('sample-profile', 'Load example') +
    '</div><div class="form-grid"><label>Name<input name="name" maxlength="120" value="' + esc(p.name) + '"></label>' +
    '<label>Portfolio URL<input name="portfolio" type="url" value="' + esc(p.portfolio) + '" placeholder="https://"></label>' +
    '<label>Target roles<input name="roles" value="' + esc(p.roles) + '"></label><label>Preferred locations<input name="locations" value="' + esc(p.locations) + '"></label>' +
    '<label>Preferred work mode<select name="mode">' + options(['Any', 'Remote', 'Hybrid', 'Onsite'], p.mode) + '</select></label>' +
    '<label>Employment preference<select name="employment">' + options(['Any', 'Full-time', 'Part-time', 'Contract', 'Internship'], p.employment) + '</select></label>' +
    '<label>Outreach tone<select name="outreachTone">' + options(['Direct', 'Formal'], p.outreachTone) + '</select></label>' +
    '<label>Current compensation <small>Manual reference</small><input name="currentPay" maxlength="100" value="' + esc(p.currentPay) + '"></label>' +
    '<label>Expected compensation <small>Manual reference</small><input name="expectedPay" maxlength="100" value="' + esc(p.expectedPay) + '"></label>' +
    '<label>Notice period<input name="noticePeriod" maxlength="100" value="' + esc(p.noticePeriod) + '"></label>' +
    '<label>Work authorization <small>Manual reference</small><input name="workAuthorization" maxlength="250" value="' + esc(p.workAuthorization) + '"></label>' +
    '<label>Skills, comma-separated<input name="skills" value="' + esc(p.skills) + '" placeholder="AWS, Terraform, Kubernetes"></label>' +
    '<label class="wide">Résumé text<textarea name="resume" rows="9" maxlength="25000" placeholder="Paste the text from your résumé">' + esc(p.resume) + '</textarea></label>' +
    '<label class="wide file-label">Load a plain-text résumé<input id="resume-file" type="file" accept=".txt,.md,text/plain,text/markdown"></label>' +
    '</div><div class="form-foot"><button class="button primary">Save profile</button></div></form>' +
    '<section class="panel side-panel"><h2>Excluded employers</h2>' + ((state.excludedCompanies || []).length ?
      '<ul>' + state.excludedCompanies.map(company => '<li>' + esc(company) + ' ' + btn('include-company', 'Include again', 'text-button', company) +
      '</li>').join('') + '</ul>' : '<p>No employers excluded.</p>') + '</section>';
}

function sources() {
  return title('DISCOVERY', 'Job sources', 'Import published jobs from a company’s Greenhouse, Lever, or Ashby board, or add a job from any website.') +
    '<div class="columns source-columns"><form class="panel form-panel" id="source-form"><div class="panel-head"><div><h2>Connect a public job board</h2><p>Use the board name from its careers URL.</p></div></div>' +
    '<div class="form-grid"><label>Provider<select name="provider">' + options(['Greenhouse', 'Lever', 'Ashby'], 'Greenhouse') + '</select></label>' +
    '<label>Board name<input name="board" required pattern="[A-Za-z0-9_\-]+" maxlength="80" placeholder="company-name"></label>' +
    '<label>Company name <small>(optional)</small><input name="company" maxlength="100" placeholder="Display name"></label></div>' +
    '<div class="form-foot"><button class="button primary">Import jobs</button><p class="inline-status" id="import-status" role="status"></p></div></form>' +
    '<section class="panel side-panel"><div class="mini-icon">≋</div><h2>Connected boards</h2>' +
    (state.boards.length ? '<ul class="board-list">' + state.boards.map(board => '<li><div><strong>' + esc(board.company || board.board) + '</strong><small>' +
    esc(board.provider) + ' · ' + board.count + ' roles fetched · ' + day(board.at) + '</small></div>' +
    btn('refresh', 'Refresh', 'text-button', board.provider + '/' + board.board) + '</li>').join('') + '</ul>' : '<p>Imported boards will appear here.</p>') +
    '<hr><label class="toggle"><input id="demo-toggle" type="checkbox"' + (state.showDemo ? ' checked' : '') + '><span>Show demonstration jobs</span></label></section></div>';
}

function settingsPage() {
  return title('WORKSPACE', 'Settings', 'Manage your local account, job sources, and provider connections.') +
    '<div class="columns"><div class="side-stack"><section class="panel side-panel"><h2>Workspace preferences</h2>' +
    '<p>Update your résumé, target roles, and saved application facts.</p><div class="form-foot">' +
    '<a class="button outline" href="#profile">Profile and résumé</a><a class="button outline" href="#sources">Job sources</a>' +
    '</div></section><section class="panel side-panel"><h2>Account</h2><p>Signed in to this local workspace. ' +
    'The worker follows its own pause setting after you sign out.</p>' + btn('signout', 'Sign out') +
    '</section></div><div>' + connectionSettings() + '</div></div>';
}

const pages = { overview, discover, queue, pipeline, activity, updates: () => updatesPage(state.jobs), automation: automationPage, outreach, profile, sources, settings: settingsPage };

function render() {
  const page = tab();
  document.querySelector('#section-name').textContent = tabs[page];
  document.querySelector('#avatar').textContent = initials(state.profile.name) || 'MJ';
  document.querySelectorAll('[data-tab]').forEach(link => {
    if (link.dataset.tab === page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  view.innerHTML = pages[page]();
  updateResults();
}

function open(content, titleText) {
  dialog.innerHTML = '<div class="dialog-inner"><div class="dialog-head"><h2 id="dialog-title">' + titleText +
    '</h2><form method="dialog"><button class="icon-button" aria-label="Close dialog">×</button></form></div>' + content + '<p class="dialog-status" role="status"></p></div>';
  if (!dialog.open) dialog.showModal();
  else dialog.querySelector('.icon-button').focus();
}

function addJob() {
  current = null;
  open('<div class="form-foot">' + btn('batch', 'Import job links') + '</div><form id="job-form"><div class="form-grid"><label>Job title<input name="title" required maxlength="160"></label>' +
    '<label>Company<input name="company" required maxlength="120"></label><label>Location<input name="location" maxlength="160" placeholder="Chennai, India"></label>' +
    '<label>Work mode<select name="mode">' + options(['Unspecified', 'Remote', 'Hybrid', 'Onsite'], 'Unspecified') + '</select></label>' +
    '<label class="wide">Posting URL<input name="url" type="url" placeholder="https://"></label>' +
    '<label class="wide">Relevant skills<input name="skills" maxlength="1000" placeholder="Comma-separated"></label>' +
    '<label class="wide">Job description<textarea name="description" rows="5" maxlength="25000" placeholder="Paste the job requirements for match scoring"></textarea></label></div>' +
    '<div class="form-foot"><button class="button primary">Add job</button></div></form>', 'Add a job');
}

function batchDialog() {
  current = null;
  open('<form id="batch-lookup"><label>Job links<textarea name="links" rows="6" maxlength="10500" required placeholder="One job link per line, up to five"></textarea></label>' +
    '<p class="meta">Greenhouse, Lever, and Ashby links can be resolved. Add missing details for other postings.</p>' +
    '<div class="form-foot"><button class="button primary">Review links</button>' + btn('add', 'Add one job manually') + '</div></form>',
    'Import job links');
}

let batchResults = [];
async function lookupBatch(fields, form) {
  const links = batchLinks(fields.links);
  const button = form.querySelector('button');
  button.disabled = true;
  try {
    batchResults = await Promise.all(links.map(async url => {
      try {
        const response = await fetch('./api/job-link?' + new URLSearchParams({ url }));
        const data = await response.json();
        if (response.ok && data.job) return { ...data.job, url, batchIntake: true };
      } catch {}
      return { url, source: 'Manual', title: '', company: '', location: '', description: '', mode: 'Unspecified', batchIntake: true };
    }));
    if (!form.isConnected || !dialog.open) return;
    const labels = { title: 'Job title', company: 'Company', location: 'Location' };
    open('<form id="batch-save">' + batchResults.map((job, index) =>
      '<fieldset class="batch-card"><legend>Posting ' + (index + 1) + '</legend><p class="meta">' + esc(job.url) + '</p>' +
      '<p class="meta">' + (isFresh(job.verifiedPostedAt) ? 'Posting date verified' : 'Save for manual review. Automatic submission requires a verified recent date.') + '</p>' +
      '<div class="form-grid">' + Object.entries(labels).map(([key, label]) =>
        '<label>' + label + '<input name="' + key + index + '" ' + (key === 'location' ? '' : 'required ') +
        'maxlength="160" value="' + esc(job[key]) + '"></label>').join('') +
      '<label class="wide">Job description<textarea name="description' + index + '" rows="3" maxlength="18000">' +
      esc(job.description) + '</textarea></label></div></fieldset>').join('') +
      '<div class="form-foot"><button class="button primary">Save reviewed roles</button></div></form>', 'Review imported jobs');
  } finally { button.disabled = false; }
}

function saveBatch(fields) {
  let added = 0;
  let duplicates = 0;
  for (let index = 0; index < batchResults.length; index++) {
    if (!fields['title' + index] || !fields['company' + index]) throw new Error('Enter a title and company for each posting.');
  }
  for (const [index, entry] of batchResults.entries()) {
    const job = { ...entry, id: entry.id || crypto.randomUUID(),
      title: fields['title' + index], company: fields['company' + index],
      location: fields['location' + index] || 'Unspecified', description: fields['description' + index] };
    job.skills = extractSkills(job.description);
    const duplicate = findDuplicate(state.jobs, job);
    if (duplicate) {
      if (!duplicate.stage) setStage(duplicate, 'Saved');
      duplicates++;
      continue;
    }
    setStage(job, 'Saved');
    state.jobs.push(job);
    added++;
  }
  save();
  batchResults = [];
  dialog.close();
  if (tab() !== 'pipeline') location.hash = 'pipeline';
  else render();
  notify(added + ' saved · ' + duplicates + ' previously in your workspace.');
}

function timelinePanel(job) {
  return '<details class="description" data-timeline-job="' + esc(job.id) + '"><summary>Job timeline</summary>' +
    '<div class="job-timeline">' + timelineEvents(job, automationSnapshot) + '</div></details>';
}

function timelineEvents(job, data) {
  const timeline = collectTimeline(job, data);
  return
    (timeline.length ? '<ol class="audit-timeline">' + timeline.map(event =>
      '<li><strong>' + esc(event.label) + '</strong> · <time datetime="' + esc(event.at) + '">' +
      esc(new Date(event.at).toLocaleString()) + '</time>' +
      (event.detail ? '<div class="meta">' + esc(event.detail) + '</div>' : '') + '</li>').join('') + '</ol>' :
      '<p>No events recorded.</p>');
}

function outcomeDialog(job, kind = 'Interview') {
  current = job.id;
  open('<form id="outcome-form"><div class="form-grid"><label>Outcome<select name="kind">' + options(outcomeTypes, kind) +
    '</select></label><label>Start <small>Optional, local time</small><input name="start" type="datetime-local"></label>' +
    '<label>End <small>For calendar export</small><input name="end" type="datetime-local"></label>' +
    '<label class="wide">Notes<textarea name="note" maxlength="2000" rows="4"></textarea></label></div>' +
    '<div class="form-foot"><button class="button primary">Record outcome</button></div></form>' +
    '<p class="meta">For an interview, use the employer’s invite if one is available.</p>' +
    '<details class="description"><summary>Interview preparation</summary><ul>' +
    (job.skills || []).slice(0, 5).map(skill => '<li>Prepare one example of using ' + esc(skill) +
      '. Explain your decision, the trade-offs, and the result.</li>').join('') +
    '<li>Prepare questions about the role, the team, and how it measures success.</li></ul></details>' +
    '<ul>' + (job.outcomes || []).slice().reverse().map(item => '<li>' + esc(item.kind) + ' · ' + day(item.at) + (item.start ? ' · ' + esc(new Date(item.start).toLocaleString()) : '') +
      (item.start && item.end ? ' ' + btn('calendar', 'Download calendar file', 'text-button', item.id) : '') +
      '</li>').join('') + '</ul>', 'Application outcomes');
}

function assessment(job) {
  const match = matchFor(job);
  return '<section class="assessment"><div class="assessment-head"><h3>Application fit</h3>' + scoreBadge(match) + '</div>' +
    '<p><strong>' + match.recommendation + '</strong>' + (job.source === 'Demo' && !state.profile.skills && !state.profile.resume ? ' · Example profile' : '') + '</p>' +
    '<div class="score-breakdown"><span>Keyword coverage <strong>' + (match.keywordFit === null ? 'Unscored' : match.keywordFit + '%') +
    '</strong></span><span>Preference fit <strong>' + match.preferenceFit + '%</strong></span></div>' +
    '<dl><dt>Matching skills</dt><dd>' + esc(match.strengths.join(', ') || 'None found in profile') + '</dd>' +
    '<dt>Skills to verify</dt><dd>' + esc(match.gaps.join(', ') || 'None identified') + '</dd></dl>' +
    '<p class="meta">Skill overlap, role, location, and work mode inform this estimate. Check the posting for eligibility and requirements.</p></section>';
}

function jobDetail(job) {
  current = job.id;
  const url = webUrl(job.url);
  const contactUrl = webUrl(job.contactUrl);
  const step = nextStep(job);
  const reusable = [...new Map(state.jobs.filter(item => item.id !== job.id && item.company.toLowerCase() === job.company.toLowerCase() &&
    item.contactEmail).map(item => [item.contactEmail.toLowerCase(), item])).values()];
  const strategy = recommendRoute(job, matchFor(job));
  open('<p class="detail-meta">' + esc(job.company) + ' · ' + esc(job.location) + ' · ' + esc(job.mode) + ' · ' + esc(job.source) + '</p>' +
    (step ? '<section class="handoff"><h3>' + esc(step.label) + '</h3><p>' + esc(step.detail) + '</p>' +
      (job.stage === 'Ready' || step.priority === 0 ? '<div class="external-actions">' +
        (url ? '<a class="button outline" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">Open employer posting</a>' : '') +
        (job.stage === 'Ready' ? btn('record-applied', 'Record submission', 'primary', job.id) : '') + '</div>' : '') + '</section>' : '') +
    assessment(job) + (job.stage ? timelinePanel(job) +
      '<div class="form-foot">' + btn('outcome', 'Record outcome', 'outline', job.id) +
      (job.appliedAt ? btn('campaign', 'Post-application outreach', 'outline', job.id) :
        strategy.route === 'Referral first' && job.contactEmail && job.source !== 'Demo' ?
          btn('start-referral', 'Start suggested referral', 'outline', job.id) : '') + '</div>' : '') +
    (job.batchIntake ? '<p class="meta">' + (isFresh(job.verifiedPostedAt) ? 'Verified posting date: ' + day(job.verifiedPostedAt) :
      'Posting date is unverified or older than 30 days. Apply using the employer site.') + '</p>' : '') +
    (job.description ? '<details class="description"><summary>Job description</summary><p>' + esc(job.description) + '</p></details>' : '') +
    (job.stage ? '<form id="track-form"><div class="form-grid"><label>Stage<select name="stage">' + options(stages, job.stage) + '</select></label>' +
      '<label>Suggested application route<input value="' + esc(strategy.route) + '" readonly><small>' + esc(strategy.reason) + '</small></label>' +
      (step ? '<label class="wide">Waiting for<select name="blocker">' + options(blockers, job.blocker || 'None') + '</select></label>' : '') +
      (reusable.length ? '<label class="wide">Reuse a contact from this employer<select id="reuse-contact"><option value="">Choose a contact</option>' +
        reusable.map(item => '<option value="' + esc(item.id) + '">' + esc([item.contact, item.contactEmail].filter(Boolean).join(' · ')) +
        '</option>').join('') + '</select></label>' : '') +
      '<label>Referral contact<input name="contact" maxlength="120" value="' + esc(job.contact || '') + '"></label>' +
      '<label>Contact profile URL<input type="url" name="contactUrl" value="' + esc(job.contactUrl || '') + '"></label>' +
      '<label>Recruiter or contact email<input type="email" name="contactEmail" maxlength="254" value="' + esc(job.contactEmail || '') + '"></label>' +
      '<label>Posting date<input type="date" name="postedAt" value="' + esc(job.postedAt?.slice(0, 10)) + '"></label>' +
      '<label class="wide">Notes<textarea name="notes" rows="3" maxlength="5000">' + esc(job.notes || '') + '</textarea></label></div>' +
      '<div class="form-foot"><button class="button primary">Save changes</button>' +
      (job.kit ? btn('kit', 'Open application kit', 'outline', job.id) : btn('prepare', 'Prepare application kit', 'outline', job.id)) +
      (job.stage === 'Ready' && job.source === 'Greenhouse' && !job.appliedAt && (!job.batchIntake || isFresh(job.verifiedPostedAt)) ? btn('automation-application', 'Queue submission', 'outline', job.id) : '') +
      '</div></form>' : '<div class="form-foot">' + btn('save-job', 'Save to applications', 'primary', job.id) + '</div>') +
    '<div class="external-actions">' + (url && job.stage !== 'Ready' && step?.priority !== 0 ? '<a class="text-link" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">Open employer posting</a>' : '') +
    (job.stage && job.source !== 'Demo' ? btn('copy-job-link', 'Copy job link', 'text-button', job.id) +
      btn(job.skipped ? 'restore-job' : 'skip-job', job.skipped ? 'Restore job' : 'Skip job', 'text-button', job.id) +
      (!blockedCompany(job.company) ? btn('exclude-company', 'Exclude employer', 'text-button', job.id) : '') : '') +
    (contactUrl ? '<a class="text-link" href="' + esc(contactUrl) + '" target="_blank" rel="noopener noreferrer">Open contact profile</a>' : '') + '</div>', esc(job.title));
}

const draftLabels = { highlights: 'Résumé highlights', cover: 'Cover note', referral: 'Referral message' };

async function showKit(job, key = 'highlights') {
  current = job.id;
  activeDraft = key;
  const posting = webUrl(job.url);
  const contact = webUrl(job.contactUrl);
  open('<p class="detail-meta">' + esc(job.title) + ' · ' + esc(job.company) + '</p><p class="kit-guidance">Review this draft and replace any placeholders before using it.</p>' +
    '<div class="draft-tabs" aria-label="Draft type">' + Object.entries(draftLabels).map(([id, label]) =>
      '<button class="button ' + (id === key ? 'selected' : 'outline') + '" data-action="draft" data-id="' + id + '" aria-pressed="' + (id === key) + '">' + label + '</button>').join('') +
    '</div><p id="kit-version-status" class="meta"></p><form id="kit-form"><label>' + draftLabels[key] + '<textarea id="draft-text" name="draft" rows="10" maxlength="40000">' + esc(job.kit[key]) +
    '</textarea></label><div class="form-foot"><button class="button primary">Save draft</button>' +
    btn('copy', 'Copy text') + btn('download', 'Download text') +
    (localDrafts ? btn('ai-draft', 'Suggest with local AI') : '') + '</div></form><div id="ai-result"></div>' +
    '<div class="external-actions">' + (['Saved', 'Review'].includes(job.stage) ? btn('ready', 'Mark ready', 'outline', job.id) : '') +
    (key === 'referral' && !job.outreachAt ? btn('sent', 'Mark referral sent', 'outline', job.id) +
      (job.source !== 'Demo' ? btn('automation-mail', 'Queue through Gmail', 'outline', job.id) : '') : '') +
    (key === 'referral' && job.outreachAt ? '<span class="pill strong">Sent ' + day(job.outreachAt) + '</span>' : '') +
    (key === 'referral' && contact ? '<a class="text-link" href="' + esc(contact) + '" target="_blank" rel="noopener noreferrer">Open contact profile</a>' : '') +
    (key === 'cover' && posting ? '<a class="text-link" href="' + esc(posting) + '" target="_blank" rel="noopener noreferrer">Open employer posting</a>' : '') +
    btn('job', 'Role details', 'text-button', job.id) + '</div>' +
    '<details class="description"><summary>Saved versions</summary>' +
    (job.kitVersions?.[key] || []).map((version, index) => btn('restore-draft',
      'Restore version · ' + esc(new Date(version.at).toLocaleString()), 'text-button', String(index))).join('') + '</details>',
    'Application kit');
  const status = document.querySelector('#kit-version-status');
  const fingerprint = await kitFingerprint(state.profile, job);
  if (status?.isConnected && job.kitFingerprint && job.kitFingerprint !== fingerprint) {
    status.textContent = 'The résumé or posting changed after this kit was prepared. Review the draft before using it.';
  }
}

async function suggestDraft(button) {
  const job = getJob(current);
  const field = document.querySelector('#draft-text');
  const target = document.querySelector('#ai-result');
  const kind = activeDraft;
  const { name, skills, resume } = state.profile;
  if (!skills.trim() && !resume.trim()) return notify('Add skills or résumé text to your search profile first.');
  button.disabled = true;
  target.textContent = 'Generating a suggestion with your local model…';
  try {
    const context = JSON.stringify({
      candidate: { name, skills: skills.slice(0, 1200), resume: resume.slice(0, 9000) },
      job: { title: job.title, company: job.company, description: job.description.slice(0, 7000), contact: job.contact },
      currentDraft: field.value.slice(0, 2500)
    });
    const response = await fetch('./api/draft', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, context })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    if (!target.isConnected || !dialog.open) return;
    target.innerHTML = '<label>AI suggestion<textarea id="suggestion" rows="7" readonly></textarea></label>' +
      '<div class="form-foot">' + btn('use-suggestion', 'Use suggestion', 'outline') + '</div>';
    target.querySelector('textarea').value = result.draft;
  } catch (error) {
    target.textContent = error.message || 'Could not generate a suggestion.';
  } finally {
    button.disabled = false;
  }
}

function storeDraft() {
  const draft = document.querySelector('#draft-text');
  const job = getJob(current);
  if (draft && job?.kit && job.kit[activeDraft] !== draft.value) {
    job.kitVersions ||= {};
    const versions = job.kitVersions[activeDraft] || [];
    job.kitVersions[activeDraft] = [{ at: time(), text: job.kit[activeDraft] }, ...versions].slice(0, 6);
    job.kit[activeDraft] = draft.value;
    save();
  }
}

function confirmSubmission(job) {
  return job.appliedAt || job.stage === 'Applied' || job.source === 'Demo' ||
    confirm('Have you submitted this application on the employer’s site?');
}

async function noteProviderSubmission(job) {
  try {
    await recordManualApplication(job.id);
    return '';
  } catch {
    return 'Application saved locally. Check Automation for any queued submission before it runs.';
  }
}

function setStage(job, stage) {
  if (job.stage === stage) return;
  const at = time();
  job.stage = stage;
  job.history = [...(job.history || []), { stage, at }];
  if (stage === 'Applied' && job.source !== 'Demo' && !job.appliedAt) job.appliedAt = at;
}

function saveJob(job) {
  if (!job || job.stage) return;
  const existing = findDuplicate(state.jobs, job);
  if (existing?.stage) return;
  if (existing) job = existing;
  else {
    job = { ...job };
    state.jobs.push(job);
  }
  setStage(job, 'Saved');
  save();
  render();
  if (dialog.open) jobDetail(job);
  else [...view.querySelectorAll('[data-action="job"]')].find(button => button.dataset.id === job.id)?.focus();
  notify('Job saved to Applications.');
}

async function runLiveSearch(query, country, next = false) {
  if (liveSearch.pending) return;
  const page = next ? liveSearch.page + 1 : 1;
  liveSearch = { query, country, page: next ? liveSearch.page : 0, jobs: next ? liveSearch.jobs : [],
    hasMore: next && liveSearch.hasMore, pending: true, message: 'Searching Himalayas…' };
  render();
  try {
    const response = await fetch('./api/jobs/search?' + new URLSearchParams({ q: query, country, page }));
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Could not search Himalayas.');
    for (const job of result.jobs) {
      if (!findDuplicate(liveSearch.jobs, job)) liveSearch.jobs.push(job);
    }
    liveSearch.page = page;
    liveSearch.hasMore = result.hasMore;
    const count = liveSearch.jobs.filter(job => !blockedCompany(job.company)).length;
    liveSearch.message = count ? 'Showing ' + count + ' matching ' + (count === 1 ? 'listing.' : 'listings.') :
      'No listings in the results so far. Try a different title or country.';
  } catch (error) {
    liveSearch.message = error instanceof TypeError ? 'Could not reach the local Jobmate server.' : error.message;
  } finally {
    liveSearch.pending = false;
    if (tab() === 'discover' && !dialog.open) render();
  }
}

async function importBoard(board) {
  const status = document.querySelector('#import-status');
  try {
    const response = await fetch('./api/jobs?' + new URLSearchParams(board));
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Could not import this board.');
    let added = 0;
    for (const job of result.jobs) {
      const existing = findDuplicate(state.jobs, job);
      if (!existing) {
        state.jobs.push(job);
        added++;
      } else if (existing.id === job.id) {
        Object.assign(existing, job);
      }
    }
    const key = item => item.provider + '/' + item.board;
    state.boards = [...state.boards.filter(item => key(item) !== key(board)), { ...board, count: result.jobs.length, at: time() }];
    save();
    render();
    notify('Fetched ' + result.jobs.length + ' jobs. Added ' + added + ' new roles.');
  } catch (error) {
    const message = error instanceof SyntaxError ? 'Start MOJOMO\'S Jobmate with npm start to use live job sources.' : error.message;
    if (status?.isConnected) status.textContent = message;
    notify(message);
  }
}

document.addEventListener('click', async event => {
  const button = event.target.closest('[data-action]');
  if (!button) return;
  const { action, id } = button.dataset;
  const job = getJob(id);
  if (['job', 'draft', 'ready', 'sent'].includes(action)) storeDraft();
  switch (action) {
    case 'signout': {
      button.disabled = true;
      try {
        const response = await fetch('/api/session/signout', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
        if (!response.ok) throw new Error('Could not sign out. Try again.');
        location.replace('/signin');
      } catch (error) {
        notify(error.message);
        button.disabled = false;
      }
      break;
    }
    case 'add': addJob(); break;
    case 'batch': batchDialog(); break;
    case 'copy-job-link':
      if (!webUrl(job.url)) return notify('This job has no posting link.');
      try { await navigator.clipboard.writeText(job.url); notify('Job link copied.'); }
      catch { notify('Could not copy the link. Open the employer posting to copy it.'); }
      break;
    case 'skip-job':
    case 'restore-job':
      job.skipped = action === 'skip-job';
      save();
      render();
      jobDetail(job);
      break;
    case 'exclude-company':
    case 'include-company': {
      const name = action === 'exclude-company' ? job.company.trim().toLowerCase() : id;
      const excluded = state.excludedCompanies || [];
      const next = action === 'exclude-company' ? [...new Set([...excluded, name])] : excluded.filter(value => value !== name);
      try {
        await requestAutomation('/exclude', { companies: next });
        state.excludedCompanies = next;
        save();
        render();
        if (job && dialog.open) jobDetail(job);
        notify(action === 'exclude-company' ? 'Employer excluded from discovery and automatic applications.' : 'Employer included again.');
      } catch (error) { notify(error.message); }
      break;
    }
    case 'outcome': outcomeDialog(job, button.dataset.outcome); break;
    case 'calendar': {
      const role = getJob(current);
      const event = role?.outcomes?.find(item => item.id === id);
      if (!event) break;
      const url = URL.createObjectURL(new Blob([calendarInvite(role, event)], { type: 'text/calendar;charset=utf-8' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'mojomos-jobmate-interview.ics';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      break;
    }
    case 'restore-draft': {
      const role = getJob(current);
      const version = role?.kitVersions?.[activeDraft]?.[Number(id)];
      const field = document.querySelector('#draft-text');
      if (version && field) { field.value = version.text; storeDraft(); showKit(role, activeDraft); }
      break;
    }
    case 'start-referral':
      setAutomationDraft({ kind: 'mail', jobKey: job.id, job: job.title + ' at ' + job.company,
        to: job.contactEmail, subject: 'Referral inquiry: ' + job.title, fallback: true,
        body: job.kit?.referral || makeKit(state.profile, job).referral });
      dialog.close();
      if (tab() === 'automation') render();
      else location.hash = 'automation';
      break;
    case 'campaign':
      if (job.receiptSource !== 'provider') {
        const warning = await noteProviderSubmission(job);
        if (warning) return notify(warning);
      }
      setAutomationDraft({ kind: 'campaign', jobKey: job.id, job: job.title + ' at ' + job.company,
        to: job.contactEmail, subject: 'Following up on my ' + job.title + ' application',
        body: 'Hello' + (job.contact ? ' ' + job.contact : '') + ',\n\nI applied for the ' + job.title +
          ' role at ' + job.company + ' and am writing to express my interest. Please let me know if I can provide any additional information.\n\nThank you,\n' + (state.profile.name || '[Your name]') });
      dialog.close();
      if (tab() === 'automation') render();
      else location.hash = 'automation';
      break;
    case 'job': if (job) jobDetail(job); break;
    case 'save-job': saveJob(job); break;
    case 'sample-profile': {
      const form = document.querySelector('#profile-form');
      for (const [key, value] of Object.entries(sampleProfile)) form.elements[key].value = value;
      notify('Example loaded. Save your profile to use it.');
      break;
    }
    case 'prepare': {
      job.kitFingerprint = await kitFingerprint(state.profile, job);
      job.kit = makeKit(state.profile, job);
      if (job.stage === 'Saved') setStage(job, 'Review');
      save();
      render();
      showKit(job);
      break;
    }
    case 'kit': showKit(job); break;
    case 'referral': showKit(job, 'referral'); break;
    case 'draft': showKit(getJob(current), id); break;
    case 'automation-application': {
      const [firstName, ...surname] = state.profile.name.trim().split(/\s+/);
      setAutomationDraft({ kind: 'application', jobKey: job.id, job: job.title + ' at ' + job.company,
        url: job.url, verifyFreshness: Boolean(job.batchIntake), firstName, lastName: surname.join(' '), resume: state.profile.resume, cover: job.kit?.cover || '' });
      dialog.close();
      if (tab() === 'automation') render();
      else location.hash = 'automation';
      break;
    }
    case 'automation-mail':
      storeDraft();
      setAutomationDraft({ kind: 'mail', jobKey: job.id, job: job.title + ' at ' + job.company,
        to: job.contactEmail, subject: 'Referral inquiry: ' + job.title, body: job.kit.referral });
      dialog.close();
      if (tab() === 'automation') render();
      else location.hash = 'automation';
      break;
    case 'record-applied': {
      if (!confirmSubmission(job)) break;
      const warning = await noteProviderSubmission(job);
      setStage(job, 'Applied');
      job.blocker = 'None';
      save();
      render();
      jobDetail(job);
      notify(warning || (job.source === 'Demo' ? 'Demo stage updated.' : 'Submission recorded.'));
      break;
    }
    case 'ready':
      setStage(job, 'Ready');
      save();
      render();
      showKit(job, activeDraft);
      notify('Application kit marked ready.');
      break;
    case 'sent':
      job.outreachAt = time();
      save();
      render();
      showKit(job, 'referral');
      notify('Referral marked sent.');
      break;
    case 'ai-draft': await suggestDraft(button); break;
    case 'use-suggestion': {
      const draft = document.querySelector('#draft-text');
      draft.value = document.querySelector('#suggestion').value;
      storeDraft();
      draft.focus();
      document.querySelector('#ai-result').replaceChildren();
      notify('Suggestion saved. Review the wording against your résumé.');
      break;
    }
    case 'copy': {
      const field = document.querySelector('#draft-text');
      try {
        await navigator.clipboard.writeText(field.value);
        notify('Draft copied.');
      } catch {
        field.select();
        notify('Draft selected. Use Ctrl+C or your browser’s copy command.');
      }
      break;
    }
    case 'download': {
      const link = document.createElement('a');
      const url = URL.createObjectURL(new Blob([document.querySelector('#draft-text').value], { type: 'text/plain;charset=utf-8' }));
      link.href = url;
      link.download = 'mojomos-jobmate-' + activeDraft + '.txt';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      break;
    }
    case 'live-next':
      await runLiveSearch(liveSearch.query, liveSearch.country, true);
      break;
    case 'refresh': {
      const board = state.boards.find(item => item.provider + '/' + item.board === id);
      if (!board) break;
      button.disabled = true;
      await importBoard({ provider: board.provider, board: board.board, company: board.company });
      button.disabled = false;
      break;
    }
  }
});

document.addEventListener('submit', async event => {
  const form = event.target;
  if (!form.id) return;
  event.preventDefault();
  const fields = Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, value.trim()]));
  switch (form.id) {
    case 'batch-lookup':
      try { await lookupBatch(fields, form); } catch (error) { notify(error.message); }
      break;
    case 'batch-save':
      try { saveBatch(fields); } catch (error) { notify(error.message); }
      break;
    case 'outcome-form': {
      const job = getJob(current);
      if (!job || !outcomeTypes.includes(fields.kind)) return;
      const event = { id: crypto.randomUUID(), kind: fields.kind, note: fields.note, at: time() };
      if (fields.start || fields.end) {
        if (!fields.start || !fields.end || !(Date.parse(fields.end) > Date.parse(fields.start))) return notify('Enter both times with the end after the start.');
        event.start = new Date(fields.start).toISOString();
        event.end = new Date(fields.end).toISOString();
      }
      job.outcomes = [...(job.outcomes || []), event];
      if (fields.kind === 'Interview' && ['Saved', 'Review', 'Ready', 'Applied'].includes(job.stage)) setStage(job, 'Interview');
      if (fields.kind === 'Offer' && job.stage !== 'Closed') setStage(job, 'Offer');
      if (fields.kind === 'Rejected') setStage(job, 'Closed');
      save();
      render();
      outcomeDialog(job);
      notify('Outcome recorded.');
      break;
    }
    case 'profile-form':
      if (fields.portfolio && !webUrl(fields.portfolio)) return notify('Enter an HTTP or HTTPS portfolio URL.');
      state.profile = fields;
      save();
      render();
      notify('Search profile saved.');
      break;
    case 'job-form': {
      if (!fields.title || !fields.company) return notify('Enter a job title and company.');
      if (fields.url && !webUrl(fields.url)) return notify('Enter an HTTP or HTTPS posting URL.');
      const skills = splitList(fields.skills);
      const job = { ...fields, id: crypto.randomUUID(), source: 'Manual', location: fields.location || 'Unspecified',
        skills: skills.length ? [...new Set(skills)] : extractSkills(fields.description) };
      const duplicate = findDuplicate(state.jobs, job);
      if (duplicate) {
        notify('This role is already in your workspace.');
        jobDetail(duplicate);
        return;
      }
      state.jobs.push(job);
      setStage(job, 'Saved');
      save();
      render();
      jobDetail(job);
      notify('Job added to Applications.');
      break;
    }
    case 'track-form': {
      if (fields.contactUrl && !webUrl(fields.contactUrl)) return notify('Enter an HTTP or HTTPS contact URL.');
      const job = getJob(current);
      const contactChanged = fields.contact !== (job.contact || '');
      if (fields.stage === 'Applied' && !confirmSubmission(job)) return;
      const warning = fields.stage === 'Applied' ? await noteProviderSubmission(job) : '';
      setStage(job, fields.stage);
      job.blocker = nextStep(job) && blockers.includes(fields.blocker) ? fields.blocker : 'None';
      job.notes = fields.notes;
      job.contact = fields.contact;
      job.contactUrl = fields.contactUrl;
      job.contactEmail = fields.contactEmail;
      if (fields.postedAt !== (job.postedAt || '').slice(0, 10)) job.postedAt = fields.postedAt;
      if (contactChanged && job.kit) {
        const greeting = 'Hi ' + (job.contact || '[Contact name]') + ',';
        job.kit.referral = job.kit.referral.replace(/^(?:Hi|Dear) [^\r\n]+,/, () => greeting);
      }
      save();
      render();
      jobDetail(job);
      notify(warning || 'Application updated.');
      break;
    }
    case 'kit-form':
      storeDraft();
      notify('Draft saved.');
      break;
    case 'live-search-form':
      await runLiveSearch(fields.query, fields.country.toUpperCase());
      break;
    case 'source-form':
      form.querySelector('button').disabled = true;
      document.querySelector('#import-status').textContent = 'Fetching published jobs…';
      await importBoard({ ...fields, board: fields.board.toLowerCase() });
      form.querySelector('button').disabled = false;
      break;
  }
});

document.addEventListener('toggle', async event => {
  const section = event.target;
  const job = getJob(section.dataset?.timelineJob);
  if (!section.open || !job || job.source === 'Demo') return;
  try {
    const response = await fetch('./api/automation/timeline?' + new URLSearchParams({ jobKey: job.id }));
    if (!response.ok) return;
    const data = await response.json();
    if (section.isConnected) section.querySelector('.job-timeline').innerHTML = timelineEvents(job, data);
  } catch {}
}, true);

document.addEventListener('input', event => {
  if (event.target.id === 'query') {
    filter.query = event.target.value;
    updateResults();
  }
});

document.addEventListener('change', async event => {
  const field = event.target;
  if (field.id === 'reuse-contact' && field.value) {
    const previous = getJob(field.value);
    if (previous) {
      field.form.elements.contact.value = previous.contact || '';
      field.form.elements.contactEmail.value = previous.contactEmail || '';
      field.form.elements.contactUrl.value = previous.contactUrl || '';
    }
  }
  if (field.id === 'activity-filter') {
    activityFilter = field.value;
    render();
    document.querySelector('#activity-filter').focus();
  }
  if (field.id === 'mode-filter' || field.id === 'source-filter') {
    filter[field.id === 'mode-filter' ? 'mode' : 'source'] = field.value;
    updateResults();
  }
  if (field.id === 'demo-toggle') {
    state.showDemo = field.checked;
    state.demoOptIn = field.checked;
    if (!field.checked && filter.source === 'Demo') filter.source = 'Any';
    save();
  }
  if (field.id === 'resume-file' && field.files[0]) {
    const file = field.files[0];
    if (!/\.(txt|md)$/i.test(file.name) || file.size > 100000) {
      field.value = '';
      return notify('Select a TXT or Markdown résumé under 100 KB.');
    }
    try {
      const value = await file.text();
      if (value.length > 25000) return notify('The résumé must be under 25,000 characters.');
      field.form.elements.resume.value = value;
      notify('Résumé loaded. Save your profile to use it.');
    } catch { notify('Could not open the résumé file.'); }
    finally { field.value = ''; }
  }
});

dialog.addEventListener('close', () => {
  storeDraft();
  current = null;
});
window.addEventListener('hashchange', () => {
  if (location.hash === '#main') {
    document.querySelector('#main').focus();
    return;
  }
  render();
  if (['automation', 'discover', 'pipeline', 'queue', 'updates', 'settings'].includes(tab())) refreshAutomation(true);
  window.scrollTo(0, 0);
});

function syncAutomation(data) {
  const oldWorker = automationSnapshot?.settings;
  automationSnapshot = data;
  if (tab() === 'overview' && !dialog.open && (oldWorker?.mode !== data.settings.mode || oldWorker?.paused !== data.settings.paused)) {
    render();
  }
  storeUpdates(data);
  let changed = false;
  if (Array.isArray(data.excludedCompanies) && JSON.stringify(data.excludedCompanies) !== JSON.stringify(state.excludedCompanies || [])) {
    state.excludedCompanies = data.excludedCompanies;
    changed = true;
  }
  for (const job of data.jobs) {
    if (!findDuplicate(state.jobs, job)) {
      state.jobs.push(job);
      changed = true;
    }
  }
  for (const entry of data.applications) {
    const job = state.jobs.find(item => item.id === entry.jobKey);
    if (!job || !entry.submittedAt || job.appliedAt) continue;
    job.appliedAt = entry.submittedAt;
    job.receiptSource = 'provider';
    if (['Saved', 'Review', 'Ready'].includes(job.stage)) job.stage = 'Applied';
    job.history = [...(job.history || []), { stage: 'Applied', at: entry.submittedAt }];
    changed = true;
  }
  for (const job of state.jobs) {
    const outreach = data.mail.find(item => item.jobKey === job.id && item.kind === 'Outreach' && item.fallback);
    if (!outreach) continue;
    const fallbackAt = outreach.reply ? '' : outreach.fallbackAt || '';
    if ((job.referralFallbackAt || '') !== fallbackAt) {
      job.referralFallbackAt = fallbackAt;
      changed = true;
    }
  }
  for (const entry of data.mail) {
    const job = state.jobs.find(item => item.id === entry.jobKey);
    if (!job || entry.kind !== 'Outreach' || !entry.sentAt || job.outreachAt) continue;
    job.outreachAt = entry.sentAt;
    changed = true;
  }
  if (changed) {
    save();
    if (tab() !== 'automation' && !dialog.open) render();
  }
}

async function checkSession() {
  try {
    const response = await fetch('/api/session');
    if (response.ok && !(await response.json()).signedIn) location.replace('/signin' + location.hash);
  } catch {}
}
window.addEventListener('focus', checkSession);
window.addEventListener('pageshow', event => { if (event.persisted) checkSession(); });
setInterval(checkSession, 60_000);

bindUpdates({ request: requestAutomation, repaint: render, getJobs: () => state.jobs });
bindAutomation({ updateWorkspace: syncAutomation, getWorkspace: () => state, repaint: render });
render();
refreshAutomation();

