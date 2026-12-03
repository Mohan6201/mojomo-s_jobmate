let data;
let selected = '';
let view = 'People';
let days = 30;
let query = '';
let workspaceJobs = [];

const esc = (value = '') => String(value).replace(/[&<>"']/g, char =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);

function button(action, label, value = '', pressed) {
  return '<button type="button" class="button outline" data-update="' + action + '" data-value="' + esc(value) + '"' +
    (pressed === undefined ? '' : ' aria-pressed="' + pressed + '"') + '>' + esc(label) + '</button>';
}

export function storeUpdates(snapshot) { data = snapshot; }

function itemList() {
  const cutoff = Date.now() - days * 86400000;
  const results = view === 'People' ? data.inbox.items : [
    ...data.mail.map(item => ({ ...item, at: item.sentAt || item.at, sender: item.to, body: item.body,
      subject: item.kind + ' · ' + item.status + ' · ' + item.subject })),
    ...data.applications.map(item => ({ ...item, at: item.submittedAt || item.at, subject: item.status, body: item.issue }))
  ];
  return results.filter(item => Date.parse(item.at) >= cutoff &&
    [item.job, item.sender, item.subject].join(' ').toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) => b.at.localeCompare(a.at));
}

function list(items, heading) {
  if (!items.length) return '';
  return '<section class="update-group"><h3>' + esc(heading) + '</h3>' + items.map(item =>
    '<button type="button" class="update-item" data-update="select" data-value="' + esc(item.id) + '" aria-pressed="' +
    (selected === item.id) + '"><strong>' + esc(item.subject || item.kind) + '</strong><span>' +
    esc(item.job) + (view === 'People' && !item.read ? ' · Unread' : '') + '</span></button>').join('') + '</section>';
}

function history(items) {
  const grouped = Map.groupBy ? Map.groupBy(items, item => new Date(item.at).toLocaleDateString()) :
    items.reduce((groups, item) => {
      const date = new Date(item.at).toLocaleDateString();
      if (!groups.has(date)) groups.set(date, []);
      groups.get(date).push(item);
      return groups;
    }, new Map());
  return [...grouped].map(([date, entries]) => list(entries, date)).join('');
}

function detail(item) {
  if (!item) return '<section class="panel side-panel"><h2>Message details</h2><p>Select an update to see the related job and message.</p></section>';
  const isPeople = view === 'People';
  const queued = data.mail.find(mail => mail.updateId === item.id && mail.status !== 'Cancelled');
  return '<section class="panel side-panel update-detail"><h2>' + esc(item.subject || item.kind) + '</h2><p>' +
    [item.sender, item.job, new Date(item.at).toLocaleString()].filter(Boolean).map(esc).join(' · ') + '</p>' +
    (item.body ? '<p class="mail-body">' + esc(item.body) + '</p>' : '') +
    (isPeople && item.suggestedOutcome ? '<p class="meta">Possible ' + esc(item.suggestedOutcome.toLowerCase()) +
      ' · confirm after reading the message.</p>' : '') +
    '<div class="form-foot">' + (item.jobKey && workspaceJobs.some(job => job.id === item.jobKey) ?
      '<button type="button" class="button outline" data-action="job" data-id="' + esc(item.jobKey) + '">Open related job</button>' : '') +
    (isPeople && item.suggestedOutcome && workspaceJobs.some(job => job.id === item.jobKey) ?
      '<button type="button" class="button outline" data-action="outcome" data-id="' + esc(item.jobKey) +
      '" data-outcome="' + esc(item.suggestedOutcome) + '">Record outcome</button>' : '') +
    (isPeople && !item.read ? button('read', 'Mark read', item.id) : '') +
    (isPeople && item.needsReply ? button('resolve', 'Mark handled', item.id) : '') + '</div>' +
    (isPeople && queued ? '<p>Gmail reply: ' + esc(queued.status) + ' · <a class="text-link" href="#automation">Open outbox</a></p>' : '') +
    (isPeople && item.canDraft && !queued && data.gmail && !data.gmail.reconnect ?
      '<form data-update-form="reply"><input type="hidden" name="id" value="' + esc(item.id) + '">' +
      '<label>Reply draft<textarea name="body" rows="5" maxlength="4000" required></textarea></label>' +
      '<div class="form-foot"><button class="button primary" type="submit">Queue for approval</button>' +
      button('suggest', 'Suggest with local AI', item.id) + '</div></form>' : '') + '</section>';
}

function results() {
  const items = itemList();
  const current = items.find(item => item.id === selected);
  return '<div class="panel side-panel">' + (items.length ? view === 'People' ?
    list(items.filter(item => item.needsReply), 'Needs your reply') +
    list(items.filter(item => !item.needsReply), 'Other updates') : history(items) :
    '<p>No updates match these filters.</p>') + '</div>' + detail(current);
}

export function updatesPage(jobs) {
  workspaceJobs = jobs;
  if (!data?.inbox) return '<div class="page-heading"><h1>Updates</h1><p>Loading inbox…</p></div>';
  const inbox = data.inbox;
  const addresses = inbox.addresses;
  const openJobs = jobs.filter(job => job.stage && job.source !== 'Demo' && !addresses.some(item => item.jobKey === job.id));
  const unread = inbox.items.filter(item => !item.read).length;
  return '<div class="page-heading"><h1>Updates</h1><p>Employer messages, recruiter replies, and automation activity.</p></div>' +
    '<div class="panel side-panel update-controls"><div class="form-foot" aria-label="Update type">' +
    button('view', 'People' + (unread ? ' (' + unread + ' unread)' : ''), 'People', view === 'People') +
    button('view', 'Automation history', 'History', view === 'History') + '</div><div class="form-foot" aria-label="Time window">' +
    [7, 30, 90].map(value => button('days', value + ' days', value, days === value)).join('') +
    (inbox.enabled ? button('sync', 'Check mailbox') : '') +
    (view === 'People' && unread ? button('read-all', 'Mark all as read') : '') + '</div>' +
    '<label>Search by company or person<input id="update-query" type="search" value="' + esc(query) + '"></label>' +
    '<p id="update-status" role="status">' + esc(inbox.issue) + '</p></div>' +
    '<div class="columns update-columns" id="update-results">' + results() + '</div>' +
    '<section class="panel side-panel"><h2>Application addresses</h2>' +
    (!inbox.enabled ? '<p>Configure a receiving domain and API key to collect employer messages.</p>' :
      '<p>Use a job’s address in its employer form so incoming messages are linked to that job.</p>' +
      (openJobs.length ? '<form class="form-foot" data-update-form="address"><label>Saved application<select name="jobKey" required>' +
        openJobs.map(job => '<option value="' + esc(job.id) + '">' + esc(job.title + ' · ' + job.company) + '</option>').join('') +
        '</select></label><button class="button primary" type="submit">Create address</button></form>' : '') +
      (addresses.length ? '<dl>' + addresses.map(item => '<dt>' + esc(item.job) + '</dt><dd>' + esc(item.address) + '</dd>').join('') + '</dl>' : '')) +
    '</section>';
}

export function bindUpdates({ request, repaint, getJobs }) {
  let pending = false;

  async function run(path, input) {
    if (pending) return;
    pending = true;
    try { await request(path, input); repaint(); }
    catch (error) {
      const status = document.querySelector('#update-status');
      if (status) status.textContent = error.message;
    } finally { pending = false; }
  }

  document.addEventListener('click', async event => {
    const target = event.target.closest('[data-update]');
    if (!target) return;
    const { update, value } = target.dataset;
    switch (update) {
      case 'view': view = value; selected = ''; break;
      case 'days': days = Number(value); break;
      case 'select': selected = value; break;
      case 'sync': return run('/inbox/sync', {});
      case 'suggest': {
        const item = data.inbox.items.find(entry => entry.id === value);
        const form = document.querySelector('[data-update-form="reply"]');
        const output = form?.elements.body;
        if (!item || !output) return;
        const previous = output.value;
        target.disabled = true;
        try {
          const response = await fetch('./api/draft', { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ kind: 'reply', context: JSON.stringify({
              subject: item.subject, message: item.body, job: item.job, candidateDraft: previous
            }) }) });
          const result = await response.json();
          if (!response.ok) throw new Error(result.error);
          if (output.isConnected && previous === output.value) output.value = result.draft.slice(0, 4000);
        } catch (error) {
          const status = document.querySelector('#update-status');
          if (status) status.textContent = error.message;
        } finally { target.disabled = false; }
        return;
      }
      case 'read-all': return run('/inbox/read', { ids: data.inbox.items.filter(item => !item.read).map(item => item.id) });
      case 'read': case 'resolve': return run('/inbox/read', { ids: [value], resolve: update === 'resolve' });
    }
    repaint();
    document.querySelectorAll('[data-update="' + update + '"]').forEach(button => {
      if (button.dataset.value === value) button.focus();
    });
  });

  document.addEventListener('input', event => {
    if (event.target.id !== 'update-query') return;
    query = event.target.value;
    document.querySelector('#update-results').innerHTML = results();
  });

  document.addEventListener('submit', async event => {
    const form = event.target;
    if (!form.dataset?.updateForm) return;
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(form));
    if (form.dataset.updateForm === 'reply') return run('/inbox/reply', fields);
    const job = getJobs().find(item => item.id === fields.jobKey);
    if (job) return run('/inbox/address', { jobKey: job.id, job: job.title + ' · ' + job.company });
  });
}
