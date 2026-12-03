let snapshot;
let pageIssue = '';
let draft;
let updateWorkspace;
let getWorkspace;
let repaint;
let busy = false;

const esc = (value = '') => String(value).replace(/[&<>"']/g, char =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
const check = enabled => enabled ? ' checked' : '';
const option = (name, value) => '<option' + (name === value ? ' selected' : '') + '>' + name + '</option>';
const action = (kind, label, id = '') => '<button type="button" class="button outline" data-automation-action="' + kind +
  '" data-id="' + esc(id) + '">' + esc(label) + '</button>';
const format = value => value ? new Date(value).toLocaleString() : 'Pending';

export function setAutomationDraft(value) { draft = value; }

export async function recordManualApplication(jobKey) {
  if (!/^[a-z0-9:_-]{1,140}$/i.test(jobKey) || jobKey.startsWith('demo-')) return;
  accept(await api('/application/manual', { jobKey }));
}

async function api(path = '', data) {
  const response = await fetch('./api/automation' + path, data === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Could not reach the automation service.');
  return result;
}

export async function requestAutomation(path, input) {
  accept(await api(path, input));
}

function accept(data) {
  snapshot = data;
  updateWorkspace(data);
}

export async function refreshAutomation(reload = false) {
  try {
    accept(await api());
  } catch (error) { pageIssue = error.message; }
  if (['#updates', '#settings'].includes(location.hash) || location.hash === '#automation' &&
      (!document.querySelector('#automation-page [data-loaded]') || reload && !document.activeElement?.closest('[data-automation-form]'))) repaint();
}

export function bindAutomation(hooks) {
  ({ updateWorkspace, getWorkspace, repaint } = hooks);
  const oauth = new URL(location.href);
  if (oauth.searchParams.has('gmail')) {
    pageIssue = oauth.searchParams.get('gmail') === 'connected' ? 'Gmail connected. The worker is paused until you resume it.' :
      'Gmail connection was not authorized.';
    oauth.searchParams.delete('gmail');
    history.replaceState(null, '', oauth);
  }
  document.addEventListener('submit', async event => {
    const form = event.target;
    const kind = form.dataset?.automationForm;
    if (!kind) return;
    event.preventDefault();
    if (busy) return;
    const fields = Object.fromEntries(new FormData(form));
    await perform(form.querySelector('button[type="submit"]'), async () => {
      if (kind === 'settings') {
        const { profile, boards } = getWorkspace();
        accept(await api('/settings', { ...fields, paused: fields.paused === 'on', discover: fields.discover === 'on', profile, boards }));
      } else if (kind === 'edit-mail') {
        accept(await api('/edit', fields));
      } else {
        accept(await api(kind === 'mail' ? '/queue' : kind === 'campaign' ? '/campaign' : kind === 'rules' ? '/application/rules' : '/application', {
          ...fields, auto: fields.auto === 'on', consent: fields.consent === 'on', verifyFreshness: fields.verifyFreshness === 'true'
        }));
        draft = undefined;
      }
      return kind === 'settings' ? 'Automation settings saved.' : kind === 'rules' ? 'Automatic applications enabled.' : 'Added to the queue.';
    });
  });

  document.addEventListener('click', async event => {
    const button = event.target.closest('[data-automation-action]');
    if (!button || busy) return;
    const { automationAction: kind, id } = button.dataset;
    await perform(button, async () => {
      if (kind === 'refresh') {
        accept(await api());
        return 'Automation status updated.';
      }
      if (kind === 'connect') {
        const monitor = document.querySelector('#gmail-monitor')?.checked === true;
        const result = await api('/connect', { monitor });
        window.location.assign(result.url);
        return;
      }
      if (kind === 'worker') {
        accept(await api('/worker', { paused: id === 'pause' }));
        return id === 'pause' ? 'Worker paused.' : 'Worker resumed.';
      }
      if (kind === 'disconnect' && !window.confirm('Revoke Gmail access and cancel pending Gmail messages?')) return;
      accept(await api('/' + kind, { id }));
      return kind === 'run' ? 'Worker cycle finished. See the queue for outcomes.' : 'Queue updated.';
    });
  });
}

async function perform(button, operation) {
  busy = true;
  if (button) button.disabled = true;
  try { pageIssue = await operation() || ''; }
  catch (error) { pageIssue = error.message; }
  finally {
    busy = false;
    if (button) button.disabled = false;
    const status = document.querySelector('#automation-status');
    if (status && !/^(Automation settings saved|Automatic applications enabled|Added to the queue|Automation status updated|Worker cycle finished|Worker paused|Worker resumed|Queue updated)/.test(pageIssue)) {
      status.textContent = pageIssue;
    } else if (['#automation', '#settings'].includes(location.hash)) repaint();
  }
}

function settingsView(settings, boards, scannedAt, scanIssue) {
  return '<form class="panel form-panel" data-automation-form="settings"><div class="panel-head"><div><h2>Worker settings</h2>' +
    '<p>Runs every 30 seconds while MOJOMO\'S Jobmate is running. Notify queues work, Review runs items you approve, and Autopilot also runs items you authorize for automatic execution.</p></div></div>' +
    '<div class="form-grid"><label>Mode<select name="mode">' + ['Notify', 'Review', 'Autopilot'].map(mode => option(mode, settings.mode)).join('') +
    '</select></label><label>Email attempts per 24 hours<input type="number" name="budget" min="1" max="5" required value="' + esc(settings.budget) + '"></label>' +
    '<label class="toggle wide"><input name="paused" type="checkbox"' + check(settings.paused) + '>Pause background actions</label>' +
    '<label class="toggle wide"><input name="discover" type="checkbox"' + check(settings.discover) + '>Scan imported job boards every six hours</label>' +
    '<p class="meta wide">Saving copies your current job boards and search preferences into the worker. ' + boards.length +
    ' saved boards. Last scan ' + esc(format(scannedAt)) + '.' + (scanIssue ? ' ' + esc(scanIssue) : '') + '</p></div>' +
    '<div class="form-foot"><button type="submit" class="button primary">Save worker settings</button>' +
    (settings.paused ? '' : action('run', 'Run one cycle')) +
    action('refresh', 'Refresh status') + '</div></form>';
}

export function connectionSettings() {
  return '<p id="automation-status" role="status">' + esc(pageIssue) + '</p>' +
    (snapshot ? connections(snapshot) : '<section class="panel side-panel"><h2>Provider connections</h2><p>Checking connection status…</p>' +
      action('refresh', 'Retry status check') + '</section>');
}

function connections(data) {
  const gmail = data.gmail;
  return '<section class="panel side-panel"><h2>Provider connections</h2><h3>Gmail</h3>' +
    (gmail && !gmail.reconnect ? '<p>' + esc(gmail.email) + (gmail.monitor ? ' · Thread monitoring enabled' : ' · Send permission') + '</p>' +
      action('disconnect', 'Disconnect Gmail') :
      (gmail?.reconnect ? '<p>Gmail authorization expired or was revoked.</p>' : '') +
      (data.configured ? '<label class="toggle"><input id="gmail-monitor" type="checkbox">Check reply headers in MOJOMO\'S Jobmate threads</label>' +
        action('connect', gmail ? 'Reconnect Gmail' : 'Connect Gmail') :
        '<p>Configure an OAuth client and token encryption key on the server to connect Gmail.</p>')) +
    '<hr><h3>Receiving mailbox</h3><p>' + (data.inbox.enabled ?
      'Connected. New outreach uses a dedicated reply address.' : 'Set up a receiving domain to collect recruiter and employer email.') +
    '</p><a class="button outline" href="#updates">Open Updates</a><hr><h3>Job applications</h3><p>' + (data.greenhouseBoard ? 'Authorized Greenhouse board: ' + esc(data.greenhouseBoard) :
      'An employer-issued Greenhouse key is required for automatic submission.') + '</p>' +
    '<hr><h3>LinkedIn and Naukri</h3><p>Applications and messages are completed on the provider’s site.</p>' +
    '<a class="text-link" href="#queue">Open review queue</a></section>';
}

function mailForm(data) {
  const campaign = draft?.kind === 'campaign';
  const value = draft?.kind === 'mail' || campaign ? draft : {};
  if (!data.gmail || data.gmail.reconnect) {
    return '<section class="panel side-panel"><h2>Recruiter outreach</h2><p>Connect Gmail to schedule email to a recruiter or referral contact you’ve identified.</p></section>';
  }
  return '<form class="panel form-panel" data-automation-form="' + (campaign ? 'campaign' : 'mail') + '"><div class="panel-head"><div><h2>' + (campaign ? 'Post-application outreach' : 'Queue recruiter email') + '</h2>' +
    '<p>Review the named recipient and message before adding it to the queue.</p></div></div><div class="form-grid">' +
    '<input type="hidden" name="jobKey" value="' + esc(value.jobKey) + '"><label>Job or company<input name="job" maxlength="180" required value="' + esc(value.job) + '"></label>' +
    '<label>Recruiter email<input name="to" type="email" required value="' + esc(value.to) + '"></label>' +
    '<label class="wide">Subject<input name="subject" required maxlength="180" value="' + esc(value.subject) + '"></label>' +
    '<label class="wide">Email message<textarea name="body" rows="6" required maxlength="4000">' + esc(value.body) + '</textarea></label>' +
    (!campaign && data.gmail.monitor && !data.inbox.enabled && data.settings.mode === 'Autopilot' ? '<label class="wide">One-time acknowledgement <small>Optional. Autopilot can send this exact text after the contact replies. Use Gmail for replies that need a personal answer.</small><textarea name="acknowledgement" rows="3" maxlength="4000"></textarea></label>' : '') +
    ((data.gmail.monitor || data.inbox.enabled) && (campaign || data.settings.mode === 'Autopilot') ?
      '<label class="wide">' + (campaign ? 'One reminder after five weekdays' : 'One follow-up after 72 hours') +
      ' <small>Optional. Uses this exact text if the contact has not replied.</small><textarea name="reminder" rows="3" maxlength="4000"></textarea></label>' +
      (campaign ? '' : '<label class="toggle wide"><input name="fallback" type="checkbox"' + check(value.fallback) +
      '>Recommend direct apply five weekdays after an unanswered follow-up</label>') : '') +
    (data.settings.mode === 'Autopilot' ? '<label class="toggle wide"><input name="auto" type="checkbox">Authorize this email to send automatically to the recipient above</label>' : '') +
    '</div><div class="form-foot"><button type="submit" class="button primary">Queue email</button></div></form>';
}

function applicationForm(data) {
  if (draft?.kind !== 'application') return '';
  if (!data.greenhouseBoard || !draft.jobKey.startsWith('Greenhouse:' + data.greenhouseBoard + ':')) {
    return '<section class="panel side-panel"><h2>Application handoff</h2><p>This job is outside the configured employer board. Open the posting from the Review queue to apply directly.</p></section>';
  }
  return applicationFields(data, draft, false);
}

function automaticApplicationForm(data) {
  if (!data.greenhouseBoard || data.settings.mode !== 'Autopilot') return '';
  if (data.automaticApplications) {
    return '<section class="panel side-panel"><h2>Automatic applications</h2><p>Enabled for newly discovered matches on ' +
      esc(data.greenhouseBoard) + '. Existing listings establish the initial baseline.</p>' +
      action('application/stop-rules', 'Stop automatic applications') + '</section>';
  }
  const profile = getWorkspace().profile;
  const [firstName, ...surname] = profile.name.trim().split(/\s+/);
  return applicationFields(data, { firstName, lastName: surname.join(' '), resume: profile.resume }, true);
}

function applicationFields(data, value, rules) {
  return '<form class="panel form-panel" data-automation-form="' + (rules ? 'rules' : 'application') +
    '"><div class="panel-head"><div><h2>' + (rules ? 'Automatic application rules' : 'Queue application') + '</h2>' +
    '<p>' + (rules ? 'After the first scan, automatically queue newly found jobs from ' + esc(data.greenhouseBoard) +
      ' that match your role, location and work mode and score at least 85%. The worker attempts up to five applications per 24 hours.' :
      esc(value.job) + ' · Greenhouse') + '</p></div></div><div class="form-grid">' +
    (rules ? '<input type="hidden" name="board" value="' + esc(data.greenhouseBoard) + '">' :
      ['job', 'jobKey', 'url', 'verifyFreshness'].map(name => '<input type="hidden" name="' + name + '" value="' + esc(value[name]) + '">').join('')) +
    '<label>First name<input name="firstName" required maxlength="120" value="' + esc(value.firstName) + '"></label>' +
    '<label>Last name<input name="lastName" required maxlength="120" value="' + esc(value.lastName) + '"></label>' +
    '<label>Email<input name="email" type="email" required value="' + esc(data.gmail?.email) + '"></label>' +
    '<label>Phone <small>(if required by the employer)</small><input type="tel" name="phone" maxlength="40"></label>' +
    '<label class="wide">Résumé text<textarea name="resume" required maxlength="25000" rows="7">' + esc(value.resume) + '</textarea></label>' +
    '<label class="wide">Cover note<textarea name="cover" maxlength="6000" rows="4">' + esc(value.cover) + '</textarea></label>' +
    '<label class="toggle wide"><input name="consent" type="checkbox" required>' + (rules ?
      'Authorize sending these details automatically for matching jobs on this employer board' :
      'Authorize sending these details to this employer through Greenhouse') + '</label>' +
    (!rules && data.settings.mode === 'Autopilot' ? '<label class="toggle wide"><input name="auto" type="checkbox">Authorize automatic submission for this job</label>' : '') +
    '</div><div class="form-foot"><button type="submit" class="button primary">' + (rules ?
      'Enable automatic applications' : 'Queue application') + '</button></div></form>';
}

function queue(items, prefix, title, mode) {
  return '<section class="panel"><div class="panel-head"><div><h2>' + title + '</h2></div></div>' +
    (items.length ? '<ul class="queue-items">' + items.map(item => {
      const active = ['Needs approval', 'Ready'].includes(item.status);
      return '<li><div><h3>' + esc(item.subject || item.job) + '</h3><p class="meta">' +
        (item.to ? esc(item.to) + ' · ' : '') + esc(item.status) + ' · ' + esc(format(item.sentAt || item.submittedAt || item.at)) + '</p>' +
        (item.body ? '<details><summary>View message</summary><p class="mail-body">' + esc(item.body) + '</p></details>' : '') +
        (item.body && active ? '<details><summary>Edit pending draft</summary><form data-automation-form="edit-mail">' +
          '<input type="hidden" name="id" value="' + esc(item.id) + '"><label>Message<textarea name="body" rows="4" maxlength="4000" required>' +
          esc(item.body) + '</textarea></label><button class="button outline" type="submit">Save for reapproval</button></form></details>' : '') +
        (item.kind === 'Post-application' && item.reminder && !item.reminderDisabled ?
          action('campaign/stop', 'Disable reminder', item.id) : '') +
        (item.reply ? '<p class="meta">Reply seen ' + esc(format(item.reply.at)) + '</p>' : '') +
        (item.fallbackAt && !item.reply ? '<p class="meta">No reply after the follow-up. Review direct application in the Review queue.</p>' : '') +
        (item.issue ? '<p class="meta">' + esc(item.issue) + '</p>' : '') + '</div><div class="form-foot">' +
        (item.status === 'Needs approval' && mode !== 'Notify' ? action(prefix + 'approve', 'Approve', item.id) : '') +
        (active ? action(prefix + 'cancel', 'Cancel', item.id) : '') + '</div></li>';
    }).join('') + '</ul>' : '<div class="empty">No items recorded.</div>') + '</section>';
}

export function automationPage() {
  const start = '<div id="automation-page"><div class="page-heading"><h1>Autopilot</h1>' +
    '<p>Choose what Jobmate can run and review what needs your approval.</p></div><p id="automation-status" role="status">' + esc(pageIssue) + '</p>';
  if (!snapshot) return start + '<section class="panel side-panel"><p>Loading worker settings…</p>' + action('refresh', 'Refresh status') + '</section></div>';
  const data = snapshot;
  const { mode, paused } = data.settings;
  const queued = [...data.applications, ...data.mail].filter(item => ['Ready', 'Needs approval'].includes(item.status)).length;
  return start + '<div class="automation-grid" data-loaded><section class="control-strip"><div><span class="pill ' +
    (paused ? 'neutral">Paused' : 'strong">Running') + '</span><h2>' + esc(mode) + ' mode</h2><p>' +
    queued + ' waiting in the queue</p></div><div class="form-foot">' +
    action('worker', paused ? 'Resume worker' : 'Pause worker', paused ? 'resume' : 'pause') +
    '<a class="button outline" href="#settings">Manage connections</a>' +
    '<a class="text-link" href="#queue">Review queue</a></div></section>' +
    settingsView(data.settings, data.boards, data.scannedAt, data.scanIssue) +
    (data.jobs.length ? '<section class="panel side-panel"><h2>Discovered matches</h2><p>' + data.jobs.length +
      ' roles from the latest scan. Open Discover jobs to review and save them.</p><a class="button outline" href="#discover">Discover jobs</a></section>' : '') +
    applicationForm(data) + automaticApplicationForm(data) + mailForm(data) + queue(data.applications, 'application/', 'Application submissions', data.settings.mode) +
    queue(data.mail, '', 'Gmail outbox and replies', data.settings.mode) + '</div></div>';
}

