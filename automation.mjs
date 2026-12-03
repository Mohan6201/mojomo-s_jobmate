import { mkdir, readFile, rename, rm, writeFile } from 'node:fs/promises';
import { dirname } from 'node:path';
import { randomUUID, randomBytes, timingSafeEqual } from 'node:crypto';
import { createGmail, mailbox, canAcknowledge, messageHeader } from './gmail.mjs';
import { createApplications } from './applications.mjs';
import { createInbox } from './inbox.mjs';
import { fiveWeekdays, isFresh } from './public/workflows.mjs';
import { extractSkills, findDuplicate, scoreJob, webUrl } from './public/model.mjs';

const hour = 3600000;
const isInitialMail = item => ['Outreach', 'Post-application'].includes(item.kind);
const followUpDue = item => item.kind === 'Post-application'
  ? fiveWeekdays(item.sentAt) : Date.parse(item.sentAt) + 72 * hour;
const modes = ['Notify', 'Review', 'Autopilot'];
const initial = {
  settings: { mode: 'Notify', paused: true, budget: 3, discover: false },
  grant: null, mail: [], applications: [], manualApplications: [], boards: [], jobs: [], scannedAt: '', scanIssue: '',
  profile: { roles: '', locations: '', mode: 'Any', skills: '', resume: '' }
};
const text = (value, limit = 4000) => typeof value === 'string' ? value.trim().slice(0, limit) : '';
const statusError = (message, status = 400) => Object.assign(new Error(message), { status });
const same = (left, right) => {
  const a = Buffer.from(left || '');
  const b = Buffer.from(right || '');
  return a.length === b.length && timingSafeEqual(a, b);
};
const body = (value, required = false) => {
  const result = text(value);
  if ((required && !result) || /\[[^\]\r\n]{2,100}\]/.test(result)) {
    throw statusError('Complete the message and replace any template placeholders.');
  }
  return result;
};

function validBoards(values) {
  if (!Array.isArray(values)) return [];
  return values.slice(0, 12)
    .filter(board => board && ['Lever', 'Greenhouse', 'Ashby'].includes(board.provider) && /^[A-Za-z0-9_-]{1,80}$/.test(board.board))
    .map(({ provider, board, company }) => ({ provider, board: board.toLowerCase(), company: text(company, 100) }));
}

async function readJson(req) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 50000) throw statusError('Request is too large.', 413);
    chunks.push(chunk);
  }
  try {
    const data = JSON.parse(Buffer.concat(chunks));
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error();
    return data;
  } catch { throw statusError('Invalid request.'); }
}

export function createAutomation({ file, config, fetcher, getBoard, clock = Date.now }) {
  const google = createGmail(config, fetcher);
  const inbox = createInbox(config, fetcher);
  const applications = createApplications(config, fetcher);
  let store;
  let serial = Promise.resolve();
  let pendingOAuth;
  let timer;
  let tickQueued = false;
  const now = () => new Date(clock()).toISOString();

  async function persist(next) {
    await mkdir(dirname(file), { recursive: true, mode: 0o700 });
    const temp = file + '.' + randomUUID() + '.tmp';
    try {
      await writeFile(temp, JSON.stringify(next, null, 2), { flag: 'wx', mode: 0o600 });
      await rename(temp, file);
      store = next;
    } finally { await rm(temp, { force: true }); }
  }

  function work(fn) {
    const task = serial.then(async () => {
      if (!store) {
        let data;
        try { data = JSON.parse(await readFile(file, 'utf8')); }
        catch (error) {
          if (error.code !== 'ENOENT') throw error;
          data = structuredClone(initial);
        }
        data.applications ||= [];
        data.inbox ||= { routes: [], items: [], seen: [], checkedAt: '', issue: '' };
        data.manualApplications ||= [];
        data.excludedCompanies ||= [];
        let recovered = false;
        for (const item of data.applications) {
          if (item.status === 'Submitting') {
            item.status = 'Check employer';
            item.issue = 'Submission result interrupted. Verify with the employer before applying again.';
            delete item.payload;
            recovered = true;
          }
        }
        for (const item of data.mail) {
          if (item.status === 'Sending') {
            item.status = 'Check Gmail';
            item.issue = 'Send result interrupted. Check Gmail Sent before trying again.';
            recovered = true;
          }
        }
        if (recovered) await persist(data);
        else store = data;
      }
      return fn(store);
    });
    serial = task.catch(() => {});
    return task;
  }

  function view(data) {
    const { grant, settings, boards, scannedAt, scanIssue, jobs, mail } = data;
    return {
      configured: google.enabled, settings, boards, scannedAt, scanIssue, jobs, excludedCompanies: data.excludedCompanies, mail: mail.slice(-120).reverse(),
      greenhouseBoard: applications.board, automaticApplications: data.applyRules?.board === applications.board && Boolean(data.applyRules),
      applications: data.applications.map(({ payload, ...item }) => item).reverse(),
      gmail: grant ? { email: grant.email, monitor: grant.monitor, reconnect: Boolean(grant.reconnect) } : null,
      inbox: { enabled: inbox.enabled, issue: data.inbox.issue, checkedAt: data.inbox.checkedAt,
        items: data.inbox.items.map(({ parent, replyTo, matchedContact, ...item }) => ({ ...item, canDraft: Boolean(parent && replyTo) })),
        addresses: data.inbox.routes.filter(item => item.kind === 'Employer email') }
    };
  }

  async function excludeCompanies(data, input) {
    if (!Array.isArray(input.companies)) throw statusError('Provide a list of company names.');
    const next = structuredClone(data);
    next.excludedCompanies = [...new Set(input.companies.map(value => text(value, 160).toLowerCase()).filter(Boolean))].slice(0, 100);
    for (const item of next.applications) {
      if (!item.discovered || !['Ready', 'Needs approval'].includes(item.status)) continue;
      if (!next.excludedCompanies.some(company => item.job.toLowerCase().endsWith(' at ' + company))) continue;
      item.status = 'Cancelled';
      item.issue = 'Employer excluded from automatic applications.';
      delete item.payload;
    }
    await persist(next);
    return view(store);
  }

  async function saveSettings(data, input) {
    if (!modes.includes(input.mode)) throw statusError('Choose an automation mode.');
    const budget = Number(input.budget);
    if (!Number.isInteger(budget) || budget < 1 || budget > 5) throw statusError('Choose 1–5 sends per 24 hours.');
    const profile = input.profile || {};
    const next = structuredClone(data);
    next.settings = { mode: input.mode, budget, paused: input.paused !== false, discover: input.discover === true };
    next.boards = validBoards(input.boards);
    next.profile = {
      roles: text(profile.roles, 500), locations: text(profile.locations, 500), employment: text(profile.employment, 30),
      mode: ['Remote', 'Hybrid', 'Onsite'].includes(profile.mode) ? profile.mode : 'Any',
      skills: [...new Set([...text(profile.skills, 2500).split(',').map(value => value.trim()),
        ...extractSkills(text(profile.resume, 25000))])].filter(Boolean).join(', '), resume: ''
    };
    await persist(next);
    return view(store);
  }

  async function enqueue(data, input, kind = 'Outreach') {
    const to = mailbox(text(input.to, 254));
    const subject = text(input.subject, 180);
    const job = text(input.job, 180);
    const jobKey = text(input.jobKey, 300) || job.toLowerCase();
    if (!data.grant || data.grant.reconnect) throw statusError('Connect Gmail before queuing email.');
    if (kind === 'Post-application' && !data.manualApplications.includes(jobKey) &&
        !data.applications.some(item => item.jobKey === jobKey && item.submittedAt)) {
      throw statusError('Record or confirm the application before starting post-application outreach.');
    }
    if (!to || to === data.grant.email || !subject || /[\r\n]/.test(subject) || !job) {
      throw statusError('Enter a job, a subject, and one recruiter email address.');
    }
    if (data.mail.some(item => item.grantId === data.grant.id && item.to === to && item.jobKey === jobKey &&
        item.kind === kind && item.status !== 'Cancelled')) {
      throw statusError('An outreach message for this role and contact already exists.', 409);
    }
    const acknowledgement = body(input.acknowledgement);
    if (acknowledgement && inbox.enabled) throw statusError('Replies from the connected inbox go through individual approval.');
    if (acknowledgement && (!data.grant.monitor || !data.grant.token)) {
      throw statusError('Connect Gmail with thread monitoring before adding an automatic acknowledgement.');
    }
    const reminder = body(input.reminder);
    if ((acknowledgement || reminder && kind === 'Outreach') && data.settings.mode !== 'Autopilot') {
      throw statusError('Enable Autopilot to schedule template follow-ups or acknowledgements.');
    }
    if (reminder && !data.grant.monitor && !inbox.enabled) throw statusError('Connect Gmail with thread monitoring before adding a follow-up.');
    const auto = input.auto === true && data.settings.mode === 'Autopilot';
    if (data.mail.filter(item => ['Ready', 'Needs approval', 'Sending'].includes(item.status)).length >= 100) {
      throw statusError('The queue has 100 active items. Complete or cancel an item before adding more.', 409);
    }
    const next = structuredClone(data);
    const id = randomUUID();
    const replyAddress = inbox.address('reply');
    if (replyAddress) next.inbox.routes.push({
      id, address: replyAddress, job, jobKey, contact: to, at: now(), kind: 'Recruiter reply'
    });
    next.mail.push({
      id, grantId: data.grant.id, job, jobKey, to, subject, replyAddress, body: body(input.body, true),
      acknowledgement, reminder, fallback: kind === 'Outreach' && input.fallback === 'on' && Boolean(reminder), status: auto ? 'Ready' : 'Needs approval', auto, kind, at: now()
    });
    await persist(next);
    return view(store);
  }

  async function updateItem(data, input, action) {
    const next = structuredClone(data);
    const item = next.mail.find(mail => mail.id === input.id);
    if (!item || !['Needs approval', 'Ready'].includes(item.status)) throw statusError('This item cannot be changed.', 409);
    if (action === 'approve') {
      if (data.settings.mode === 'Notify') throw statusError('Switch to Review or Autopilot to approve sending.');
      if (item.grantId !== data.grant?.id || data.grant.reconnect) throw statusError('This item belongs to a disconnected Gmail grant.');
      item.status = 'Ready';
      item.auto = false;
    } else if (action === 'edit') {
      item.body = body(input.body, true);
      item.status = 'Needs approval';
      item.auto = false;
    } else item.status = 'Cancelled';
    await persist(next);
    return view(store);
  }

  async function stopCampaign(data, input) {
    const next = structuredClone(data);
    const campaign = next.mail.find(item => item.id === input.id && item.kind === 'Post-application');
    if (!campaign) throw statusError('Post-application campaign not found.', 404);
    campaign.reminder = '';
    campaign.reminderDisabled = true;
    if (input.cancel === true && ['Needs approval', 'Ready'].includes(campaign.status)) campaign.status = 'Cancelled';
    for (const item of next.mail) {
      if (item.originalId === campaign.id && ['Needs approval', 'Ready'].includes(item.status)) item.status = 'Cancelled';
    }
    await persist(next);
    return view(store);
  }

  async function saveApplyRules(data, input) {
    if (!applications.board || data.settings.mode !== 'Autopilot') throw statusError('Enable Autopilot and configure an employer connector first.');
    if (input.board !== applications.board) throw statusError('The authorized employer board changed.');
    if (!data.settings.discover || !data.boards.some(board => board.provider === 'Greenhouse' && board.board === applications.board)) {
      throw statusError('Import this employer board and enable its scheduled scan first.');
    }
    const next = structuredClone(data);
    next.applyRules = { board: applications.board, secret: applications.protect(applications.board, 'rules', input) };
    await persist(next);
    return view(store);
  }

  async function clearApplyRules(data) {
    const next = structuredClone(data);
    delete next.applyRules;
    for (const item of next.applications) {
      if (item.discovered && item.status === 'Ready') {
        item.status = 'Cancelled';
        delete item.payload;
      }
    }
    await persist(next);
    return view(store);
  }

  async function enqueueApplication(data, input) {
    const jobKey = text(input.jobKey, 140);
    const title = text(input.job, 180);
    if (!applications.accepts(jobKey) || !title) throw statusError('This job has no employer-authorized application connector.');
    if (data.manualApplications.includes(jobKey) || data.applications.some(item => item.jobKey === jobKey && item.status !== 'Cancelled')) {
      throw statusError('This role already has an application attempt in the queue.', 409);
    }
    if (data.applications.filter(item => item.payload).length >= 50) throw statusError('The application queue is full.', 409);
    const next = structuredClone(data);
    const id = randomUUID();
    const auto = input.auto === true && data.settings.mode === 'Autopilot';
    next.applications.push({
      id, jobKey, job: title, url: webUrl(input.url), at: now(), auto, verifyFreshness: input.verifyFreshness === true,
      payload: applications.protect(jobKey, id, input), status: auto ? 'Ready' : 'Needs approval'
    });
    await persist(next);
    return view(store);
  }

  async function recordManual(data, input) {
    const jobKey = text(input.jobKey, 140);
    if (!/^[a-z0-9:_-]{1,140}$/i.test(jobKey)) throw statusError('Invalid job identifier.');
    if (data.manualApplications.includes(jobKey)) return view(data);
    const next = structuredClone(data);
    next.manualApplications.push(jobKey);
    for (const item of next.applications) {
      if (item.jobKey === jobKey && ['Needs approval', 'Ready'].includes(item.status)) {
        item.status = 'Cancelled';
        item.issue = 'You recorded a manual application for this role.';
        delete item.payload;
      }
    }
    await persist(next);
    return view(store);
  }

  async function updateApplication(data, input, action) {
    const next = structuredClone(data);
    const item = next.applications.find(job => job.id === input.id);
    if (!item || !['Needs approval', 'Ready'].includes(item.status)) throw statusError('This application cannot be changed.', 409);
    if (action === 'approve') {
      if (data.settings.mode === 'Notify') throw statusError('Switch to Review or Autopilot to approve submission.');
      item.status = 'Ready';
      item.auto = false;
    } else {
      item.status = 'Cancelled';
      delete item.payload;
    }
    await persist(next);
    return view(store);
  }

  async function processApplication(data) {
    const count = data.applications.filter(item => item.attemptedAt && clock() - Date.parse(item.attemptedAt) < 24 * hour).length;
    const ready = data.applications.find(item => item.status === 'Ready' && applications.accepts(item.jobKey) &&
      (data.settings.mode === 'Autopilot' || data.settings.mode === 'Review' && !item.auto));
    if (count >= 5 || !ready) return;
    let prepared;
    const next = structuredClone(data);
    const item = next.applications.find(job => job.id === ready.id);
    try { prepared = await applications.prepare(item); }
    catch (error) {
      item.status = 'Needs you';
      item.issue = /^(The employer form|The original posting date)/.test(error.message) ? error.message : 'Could not verify the employer form. Open the posting to review it.';
      delete item.payload;
      await persist(next);
      return;
    }
    item.status = 'Submitting';
    item.attemptedAt = now();
    await persist(next);
    const result = structuredClone(store);
    const completed = result.applications.find(job => job.id === item.id);
    try {
      completed.receipt = await applications.submit(prepared);
      completed.status = 'Submitted';
      completed.submittedAt = now();
    } catch (error) {
      completed.status = error.status >= 400 && error.status < 500 ? 'Needs you' : 'Check employer';
      completed.issue = completed.status === 'Needs you' ? 'Employer did not accept the submission. Review the posting.' :
        'Employer confirmation was unavailable. Verify the outcome before trying again.';
    }
    delete completed.payload;
    await persist(result);
  }

  async function scan(data) {
    const next = structuredClone(data);
    const issues = [];
    const discovered = [];
    const results = await Promise.allSettled(data.boards.map(board => getBoard(board.provider, board.board, board.company)));
    for (const [index, result] of results.entries()) {
      if (result.status === 'fulfilled' && result.value.status === 200) discovered.push(...result.value.jobs.filter(job => !data.excludedCompanies.includes(job.company.trim().toLowerCase())));
      else issues.push(data.boards[index].provider + '/' + data.boards[index].board);
    }
    const eligiblePosts = discovered.filter(job => applications.accepts(job.id));
    if (data.settings.mode === 'Autopilot' && data.applyRules?.board === applications.board &&
        results.some((result, index) => data.boards[index].provider === 'Greenhouse' && data.boards[index].board === applications.board &&
          result.status === 'fulfilled' && result.value.status === 200)) {
      const alreadySeen = new Set(data.applyRules.seen || eligiblePosts.map(job => job.id));
      if (data.applyRules.seen) {
        const input = applications.readRules(data.applyRules.secret);
        const capacity = Math.max(0, 50 - next.applications.filter(item => item.payload).length);
        const candidates = eligiblePosts.filter(job => {
          const match = scoreJob(data.profile, job);
          return !alreadySeen.has(job.id) && (match.score ?? 0) >= 85 && match.employmentMatch &&
            match.roleMatch && match.modeMatch && match.locationMatch &&
            !next.manualApplications.includes(job.id) && !next.applications.some(item => item.jobKey === job.id);
        }).slice(0, Math.min(10, capacity));
        for (const job of candidates) {
          let originalDate = job.verifiedPostedAt;
          if (!originalDate) {
            try { originalDate = await applications.postingDate(job.id); } catch { continue; }
          }
          alreadySeen.add(job.id);
          if (!isFresh(originalDate, clock())) continue;
          const id = randomUUID();
          next.applications.push({
            id, jobKey: job.id, job: job.title + ' at ' + job.company, url: webUrl(job.url),
            at: now(), auto: true, discovered: true, verifyFreshness: true, payload: applications.protect(job.id, id, input), status: 'Ready'
          });
        }
      }
      next.applyRules.seen = [...alreadySeen].slice(-10000);
    }
    const ordered = discovered
      .map(job => ({ job, fit: scoreJob(data.profile, job) }))
      .filter(({ fit }) => !data.profile.roles || fit.roleMatch)
      .filter(({ fit }) => fit.locationMatch && fit.modeMatch && fit.employmentMatch)
      .sort((a, b) => (b.fit.score ?? 0) - (a.fit.score ?? 0))
      .map(({ job }) => job);
    const unique = [];
    for (const job of ordered) {
      if (!findDuplicate(unique, job)) unique.push(job);
      if (unique.length >= 50) break;
    }
    next.jobs = unique.length || !issues.length ? unique : data.jobs;
    next.scannedAt = now();
    next.scanIssue = issues.length ? 'Could not fetch: ' + issues.join(', ') : '';
    await persist(next);
  }

  function eligible(data, item) {
    return item.status === 'Ready' && item.grantId === data.grant?.id &&
      (data.settings.mode === 'Autopilot' || data.settings.mode === 'Review' && !item.auto);
  }

  async function send(data, item) {
    if (item.kind === 'Follow-up' && item.replyAddress) {
      if (!inbox.enabled || !await pollInbox(data)) return;
      data = store;
      if (data.mail.find(mail => mail.id === item.id)?.status !== 'Ready') return;
    }
    if (item.kind === 'Follow-up' && !item.replyAddress) {
      const original = data.mail.find(mail => mail.id === item.originalId);
      if (!original) return;
      let thread;
      try { thread = await google.thread(data.grant, item.threadId); }
      catch { return; } // A follow-up waits until the thread can be verified.
      if (!Array.isArray(thread?.messages) || !thread.messages.some(message => message.id === original.messageId)) return;
      if (thread.messages.some(message => message.id !== original.messageId &&
          Number(message.internalDate) >= Date.parse(original.sentAt) - 5000)) {
        const cancelled = structuredClone(data);
        cancelled.mail.find(mail => mail.id === item.id).status = 'Cancelled';
        await persist(cancelled);
        return;
      }
    }
    const next = structuredClone(data);
    let current = next.mail.find(mail => mail.id === item.id);
    current.status = 'Sending';
    current.attemptedAt = now();
    await persist(next);
    const result = structuredClone(store);
    current = result.mail.find(mail => mail.id === item.id);
    try {
      const sent = await google.send(data.grant, item);
      if (!sent?.id || !sent.threadId) throw new Error('Gmail did not return a send receipt.');
      current.status = 'Sent';
      current.messageId = sent.id;
      current.threadId = sent.threadId;
      current.sentAt = now();
      const update = result.inbox.items.find(entry => entry.id === item.updateId);
      if (update) { update.read = true; update.needsReply = false; }
    } catch (error) {
      if (error.reconnect) result.grant.reconnect = true;
      current.status = error.status && error.status < 500 ? 'Failed' : 'Check Gmail';
      current.issue = current.status === 'Check Gmail'
        ? 'Gmail did not confirm the send. Check Sent before trying again.' : error.message;
    }
    await persist(result);
  }

  async function monitor(data) {
    const item = data.mail.find(mail => isInitialMail(mail) && mail.status === 'Sent' && mail.threadId &&
      !mail.replyAddress && mail.grantId === data.grant.id && !mail.reply && clock() - Date.parse(mail.sentAt) < (mail.kind === 'Post-application' ? 14 : 7) * 24 * hour &&
      (!mail.checkedAt || clock() - Date.parse(mail.checkedAt) >= 5 * 60000));
    if (!item) return;
    const next = structuredClone(data);
    const current = next.mail.find(mail => mail.id === item.id);
    current.checkedAt = now();
    try {
      const thread = await google.thread(data.grant, item.threadId);
      const original = thread?.messages?.find(message => message.id === item.messageId);
      if (!original) { await persist(next); return; }
      const reply = thread.messages.find(message =>
        Number(message.internalDate) > Number(original.internalDate) && canAcknowledge(message, item.to));
      const alreadyReplied = reply && thread.messages.some(message => message.labelIds?.includes('SENT') &&
        Number(message.internalDate) > Number(reply.internalDate));
      if (reply) {
        const parent = messageHeader(reply, 'Message-ID');
        current.reply = { id: reply.id, at: new Date(Number(reply.internalDate)).toISOString() };
        if (!alreadyReplied && item.acknowledgement && /^<[^<>\s@]+@[^<>\s@]+>$/.test(parent)) {
          next.mail.push({
            id: randomUUID(), grantId: item.grantId, job: item.job, jobKey: item.jobKey,
            to: item.to, subject: 'Re: ' + item.subject.replace(/^Re:\s*/i, ''),
            body: item.acknowledgement, parent, threadId: item.threadId, auto: true,
            kind: 'Acknowledgement', status: 'Ready', at: now()
          });
        }
      }
      if (!reply && item.reminder && !item.reminderQueued && !thread.messages.some(message =>
          message.id !== original.id && Number(message.internalDate) >= Number(original.internalDate)) &&
          clock() >= followUpDue(item)) {
        const parent = messageHeader(original, 'Message-ID');
        if (/^<[^<>\s@]+@[^<>\s@]+>$/.test(parent)) {
          current.reminderQueued = true;
          next.mail.push({
            id: randomUUID(), grantId: item.grantId, job: item.job, jobKey: item.jobKey,
            to: item.to, subject: 'Re: ' + item.subject.replace(/^Re:\s*/i, ''),
            body: item.reminder, parent, threadId: item.threadId, auto: true, originalId: item.id,
            kind: 'Follow-up', status: item.kind === 'Post-application' && !item.auto ? 'Needs approval' : 'Ready', at: now()
          });
        }
      }
      if (reply) {
        const reminder = next.mail.find(mail => mail.originalId === item.id && ['Needs approval', 'Ready'].includes(mail.status));
        if (reminder) reminder.status = 'Cancelled';
      }
      delete current.issue;
    } catch (error) {
      if (error.reconnect) next.grant.reconnect = true;
      current.issue = 'Could not check this email thread. ' + (error.status ? error.message : '');
    }
    await persist(next);
  }

  async function applicationAddress(data, input) {
    if (!inbox.enabled) throw statusError('Configure a receiving domain and API key first.');
    const jobKey = text(input.jobKey, 300);
    const job = text(input.job, 180);
    if (!jobKey || !job) throw statusError('Choose an application first.');
    if (data.inbox.routes.some(route => route.kind === 'Employer email' && route.jobKey === jobKey)) return view(data);
    const next = structuredClone(data);
    next.inbox.routes.push({ id: randomUUID(), job, jobKey, address: inbox.address('apply'), at: now(), kind: 'Employer email' });
    await persist(next);
    return view(store);
  }

  async function markInbox(data, input) {
    const next = structuredClone(data);
    const ids = new Set(Array.isArray(input.ids) ? input.ids : []);
    for (const item of next.inbox.items) {
      if (!ids.has(item.id)) continue;
      item.read = true;
      if (input.resolve === true) item.needsReply = false;
    }
    await persist(next);
    return view(store);
  }

  async function draftReply(data, input) {
    if (!google.enabled || !data.grant || data.grant.reconnect) throw statusError('Connect Gmail to queue a reply.');
    const update = data.inbox.items.find(item => item.id === input.id);
    if (!update?.replyTo || !update.parent) throw statusError('This message does not have a verified reply destination.');
    if (data.mail.some(item => item.updateId === update.id && item.status !== 'Cancelled')) {
      throw statusError('There is already a reply queued for this message.', 409);
    }
    const next = structuredClone(data);
    if (data.mail.filter(item => ['Ready', 'Needs approval', 'Sending'].includes(item.status)).length >= 100) {
      throw statusError('The queue has 100 active items.', 409);
    }
    next.mail.push({
      id: randomUUID(), grantId: data.grant.id, job: update.job, jobKey: update.jobKey, to: update.replyTo,
      subject: 'Re: ' + update.subject.replace(/[\r\n]/g, ' ').replace(/^Re:\s*/i, ''),
      parent: update.parent, replyAddress: data.inbox.routes.find(route => route.id === update.routeId)?.address,
      body: body(input.body, true), updateId: update.id, kind: 'Reply', status: 'Needs approval', auto: false, at: now()
    });
    await persist(next);
    return view(store);
  }

  async function pollInbox(data) {
    if (!inbox.enabled || !data.inbox.routes.length) return true;
    const next = structuredClone(data);
    try {
      const result = await inbox.receive(data.inbox.routes, data.inbox.seen);
      next.inbox.seen = result.seen;
      next.inbox.items.push(...result.fresh);
      next.inbox.items.sort((a, b) => b.at.localeCompare(a.at));
      for (const update of result.fresh) {
        if (!update.matchedContact || update.automatic || update.kind !== 'Recruiter reply') continue;
        const original = next.mail.find(item => item.id === update.routeId && item.status === 'Sent');
        if (original && !original.reply) original.reply = { id: update.id, at: update.at };
        for (const item of next.mail) {
          if (item.originalId === update.routeId && ['Needs approval', 'Ready'].includes(item.status)) item.status = 'Cancelled';
        }
      }
      const reminders = next.mail.filter(item => isInitialMail(item) && item.status === 'Sent' &&
        item.replyAddress && item.reminder && !item.reply && !item.reminderQueued && item.grantId === next.grant?.id &&
        clock() >= followUpDue(item));
      for (const item of reminders) {
        item.reminderQueued = true;
        next.mail.push({
          id: randomUUID(), grantId: item.grantId, job: item.job, jobKey: item.jobKey, to: item.to,
          subject: 'Re: ' + item.subject.replace(/^Re:\s*/i, ''), body: item.reminder, replyAddress: item.replyAddress,
          originalId: item.id, auto: true, kind: 'Follow-up', status: item.kind === 'Post-application' && !item.auto ? 'Needs approval' : 'Ready', at: now()
        });
      }
      next.inbox.issue = '';
    } catch (error) {
      next.inbox.issue = error.message || 'Could not check the receiving mailbox.';
    }
    next.inbox.checkedAt = now();
    await persist(next);
    return !next.inbox.issue;
  }

  async function settleReferral(data) {
    const follow = data.mail.find(item => item.kind === 'Follow-up' && item.status === 'Sent' &&
      clock() >= fiveWeekdays(item.sentAt) && data.mail.some(original => original.id === item.originalId &&
        original.fallback && !original.reply && !original.fallbackAt && original.grantId === data.grant?.id));
    if (!follow) return;
    if (follow.replyAddress) {
      if (!inbox.enabled || !await pollInbox(data)) return;
      data = store;
      if (data.mail.find(item => item.id === follow.originalId)?.reply) return;
    } else {
      if (!data.grant?.monitor || !follow.threadId) return;
      let thread;
      try { thread = await google.thread(data.grant, follow.threadId); }
      catch { return; }
      if (!Array.isArray(thread?.messages) || !thread.messages.some(item => item.id === follow.messageId)) return;
      if (thread.messages.some(item => !item.labelIds?.includes('SENT') &&
        Number(item.internalDate) >= Date.parse(follow.sentAt) - 5000)) return;
    }
    const next = structuredClone(data);
    next.mail.find(item => item.id === follow.originalId).fallbackAt = now();
    await persist(next);
  }

  async function tick(data, manual = false) {
    if (data.settings.paused) return;
    if (inbox.enabled && (manual || !data.inbox.checkedAt || clock() - Date.parse(data.inbox.checkedAt) >= 2 * 60000)) {
      await pollInbox(data);
      data = store;
    }
    if (data.settings.discover && data.boards.length &&
        (manual || !data.scannedAt || clock() - Date.parse(data.scannedAt) >= 6 * hour)) {
      await scan(data);
      data = store;
    }
    await processApplication(data);
    data = store;
    if (!google.enabled || !data.grant || data.grant.reconnect) return;
    if (data.grant.monitor) {
      await monitor(data);
      data = store;
      if (data.grant.reconnect) return;
    }
    await settleReferral(data);
    data = store;
    const recent = data.mail.filter(item => item.attemptedAt && clock() - Date.parse(item.attemptedAt) < 24 * hour);
    if (recent.length >= data.settings.budget) return;
    const item = data.mail.find(item => eligible(data, item));
    if (item) await send(data, item);
  }

  async function oauthCallback(data, req, url, res) {
    const state = url.searchParams.get('state');
    const nonce = req.headers.cookie?.match(/(?:^|;\s*)career_ops_oauth=([a-f0-9]{64})(?:;|$)/)?.[1];
    if (!pendingOAuth || clock() > pendingOAuth.expires || !same(nonce, pendingOAuth.nonce) || !same(state, pendingOAuth.state)) {
      throw statusError('OAuth sign-in expired or did not match this browser. Start the connection again.', 403);
    }
    const { verifier } = pendingOAuth;
    pendingOAuth = undefined;
    res.setHeader('Set-Cookie', 'career_ops_oauth=; HttpOnly; SameSite=Lax; Path=/api/automation/google/callback; Max-Age=0');
    if (url.searchParams.has('error')) {
      res.writeHead(303, { Location: '/?gmail=denied#automation' });
      res.end();
      return;
    }
    const code = text(url.searchParams.get('code'), 2048);
    if (!code) throw statusError('Google did not return an authorization code.');
    const grant = await google.connect(code, verifier);
    const next = structuredClone(data);
    next.settings.paused = true;
    if (data.grant?.account === grant.account) {
      // Re-consent for the same Google identity preserves the queue binding.
      grant.id = data.grant.id;
    } else {
      for (const item of next.mail) {
        if (['Ready', 'Needs approval'].includes(item.status)) item.status = 'Cancelled';
      }
    }
    next.grant = grant;
    await persist(next);
    res.writeHead(303, { Location: '/?gmail=connected#automation' });
    res.end();
  }

  function sendJson(res, data, status = 200) {
    res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
    res.end(JSON.stringify(data));
  }

  async function handle(req, res, url) {
    res.setHeader('Cache-Control', 'no-store');
    try {
      const origin = 'http://' + req.headers.host;
      if (!/^http:\/\/(?:127\.0\.0\.1|localhost):\d+$/.test(origin) ||
          Number(new URL(origin).port) !== req.socket.localPort ||
          req.headers['sec-fetch-site'] === 'cross-site' && url.pathname !== '/api/automation/google/callback') {
        throw statusError('Open MOJOMO\'S Jobmate through its local address.', 403);
      }
      if (url.pathname === '/api/automation/google/callback' && req.method === 'GET' && origin === config.origin && google.enabled) {
        await work(data => oauthCallback(data, req, url, res));
        return;
      }
      if (req.method === 'GET' && url.pathname === '/api/automation/timeline') {
        const jobKey = url.searchParams.get('jobKey') || '';
        if (!/^[a-z0-9:_-]{1,140}$/i.test(jobKey)) throw statusError('Invalid job identifier.');
        sendJson(res, await work(data => ({
          applications: data.applications.filter(item => item.jobKey === jobKey).map(({ payload, ...item }) => item),
          mail: data.mail.filter(item => item.jobKey === jobKey).map(({ at, id, jobKey, kind, subject, status, sentAt, attemptedAt, issue, fallbackAt, reply }) =>
            ({ at, id, jobKey, kind, subject, status, sentAt, attemptedAt, issue, fallbackAt, reply })),
          inbox: { items: data.inbox.items.filter(item => item.jobKey === jobKey).map(({ id, at, jobKey, kind, subject, suggestedOutcome }) =>
            ({ id, at, jobKey, kind, subject, suggestedOutcome })) }
        })));
        return;
      }
      if (req.method === 'GET' && url.pathname === '/api/automation') {
        sendJson(res, await work(view));
        return;
      }
      if (req.method !== 'POST' || req.headers.origin !== origin || !/^application\/json\b/i.test(req.headers['content-type'] || '')) {
        throw statusError('Automation changes must come from the local workspace.', 403);
      }
      const input = await readJson(req);
      const output = await work(async data => {
        switch (url.pathname) {
          case '/api/automation/settings': return saveSettings(data, input);
          case '/api/automation/worker': {
            if (typeof input.paused !== 'boolean') throw statusError('Choose pause or resume.');
            const next = structuredClone(data);
            next.settings.paused = input.paused;
            await persist(next);
            return view(store);
          }
          case '/api/automation/exclude': return excludeCompanies(data, input);
          case '/api/automation/queue': return enqueue(data, input);
          case '/api/automation/campaign': return enqueue(data, input, 'Post-application');
          case '/api/automation/campaign/stop': return stopCampaign(data, input);
          case '/api/automation/edit': return updateItem(data, input, 'edit');
          case '/api/automation/inbox/address': return applicationAddress(data, input);
          case '/api/automation/inbox/read': return markInbox(data, input);
          case '/api/automation/inbox/reply': return draftReply(data, input);
          case '/api/automation/inbox/sync':
            await pollInbox(data);
            return view(store);
          case '/api/automation/application': return enqueueApplication(data, input);
          case '/api/automation/application/rules': return saveApplyRules(data, input);
          case '/api/automation/application/stop-rules': return clearApplyRules(data);
          case '/api/automation/application/manual': return recordManual(data, input);
          case '/api/automation/application/approve': return updateApplication(data, input, 'approve');
          case '/api/automation/application/cancel': return updateApplication(data, input, 'cancel');
          case '/api/automation/approve': return updateItem(data, input, 'approve');
          case '/api/automation/cancel': return updateItem(data, input, 'cancel');
          case '/api/automation/run':
            await tick(data, true);
            return view(store);
          case '/api/automation/connect': {
            if (!google.enabled) throw statusError('Configure the Google OAuth client and encryption key first.', 503);
            if (origin !== config.origin) throw statusError('Use the OAuth origin specified in your MOJOMO\'S Jobmate setup.');
            if (data.grant && !data.grant.reconnect) throw statusError('Disconnect the current Gmail grant before changing it.');
            const nonce = randomBytes(32).toString('hex');
            const state = randomBytes(32).toString('hex');
            const verifier = randomBytes(48).toString('base64url');
            pendingOAuth = { nonce, state, verifier, expires: clock() + 10 * 60000 };
            res.setHeader('Set-Cookie', 'career_ops_oauth=' + nonce + '; HttpOnly; SameSite=Lax; Path=/api/automation/google/callback; Max-Age=600');
            return { url: google.authorization(state, verifier, input.monitor === true) };
          }
          case '/api/automation/disconnect': {
            if (!data.grant) return view(data);
            const next = structuredClone(data);
            next.settings.paused = true;
            await persist(next);
            await google.revoke(next.grant);
            const disconnected = structuredClone(next);
            disconnected.grant = null;
            for (const item of disconnected.mail) {
              if (['Ready', 'Needs approval'].includes(item.status)) item.status = 'Cancelled';
            }
            await persist(disconnected);
            return view(store);
          }
          default: throw statusError('Automation action not found.', 404);
        }
      });
      sendJson(res, output);
    } catch (error) {
      // Only pass explicitly crafted app errors and sanitized Google HTTP failures to clients.
      sendJson(res, error.status >= 400 && error.status < 600 ? { error: error.message } :
        { error: 'Automation could not finish this operation. Check the local server and connection settings.' },
      error.status >= 400 && error.status < 600 ? error.status : 500);
    }
  }

  return {
    handle,
    start() {
      if (timer) return;
      const run = () => {
        if (tickQueued) return;
        tickQueued = true;
        work(tick).catch(() => {}).finally(() => { tickQueued = false; });
      };
      run();
      timer = setInterval(run, 30000);
      timer.unref();
    },
    stop() {
      clearInterval(timer);
      timer = undefined;
      return serial;
    }
  };
}
