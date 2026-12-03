import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { randomBytes } from 'node:crypto';
import test from 'node:test';
import { createAutomation } from '../automation.mjs';
import { buildServer } from '../server.mjs';
import { recommendRoute } from '../public/model.mjs';

async function fixture(t, dependencies = {}) {
  const folder = await mkdtemp(join(tmpdir(), 'career-ops-test-'));
  const file = join(folder, 'automation.json');
  let worker;
  const server = buildServer(fetch, '', { handle: (...args) => worker.handle(...args) });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const origin = 'http://127.0.0.1:' + server.address().port;
  worker = createAutomation({
    file, getBoard: async () => ({ status: 200, jobs: [] }),
    ...dependencies, config: { origin, clientId: 'fake-id', clientSecret: 'fake-secret',
      ...dependencies.config, key: randomBytes(32).toString('base64') }
  });
  t.after(async () => {
    await worker.stop();
    await new Promise(resolve => server.close(resolve));
    await rm(folder, { recursive: true, force: true });
  });
  const call = (path = '', input) => fetch(origin + '/api/automation' + path, input === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json', Origin: origin }, body: JSON.stringify(input)
  });
  const json = async (...args) => {
    const response = await call(...args);
    const data = await response.json();
    assert.equal(response.status, 200, JSON.stringify(data));
    return data;
  };
  return { file, origin, call, json };
}

test('routes recent high matches with an available contact differently from older roles', () => {
  const now = Date.parse('2026-12-02T00:30:00Z');
  const age = { postedAt: '2026-12-01T23:00:00Z' };
  assert.equal(recommendRoute(age, { score: 90 }, now).route, 'Apply directly');
  assert.equal(recommendRoute({ ...age, contactEmail: 'hr@example.com' }, { score: 90 }, now).route, 'Apply, then ask for a referral');
  assert.equal(recommendRoute({ contactEmail: 'hr@example.com' }, { score: 90 }, now).route, 'Referral first');
});

test('Gmail OAuth validates state, encrypts grants, approves outreach, and acknowledges a tracked reply once', async t => {
  let sent = 0;
  let refreshes = 0;
  let replies = false;
  let clock = Date.parse('2026-12-02T06:00:00Z');
  const replyTime = clock + 120000;
  const { file, call, json, origin } = await fixture(t, {
    clock: () => clock,
    fetcher: async (url, options) => {
      if (url.endsWith('/token')) {
        if (options.body.get('grant_type') === 'authorization_code') {
          assert.equal(options.body.get('code'), 'fake-code');
          assert.ok(options.body.get('code_verifier'));
          return Response.json({ refresh_token: 'refresh-value-to-encrypt', access_token: 'access-in-memory', expires_in: 3600,
            scope: 'https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.metadata' });
        }
        refreshes++;
        assert.equal(options.body.get('refresh_token'), 'refresh-value-to-encrypt');
        return Response.json({ access_token: 'cached-access', expires_in: 3600 });
      }
      if (url.endsWith('/userinfo')) return Response.json({ sub: 'test-user', email: 'candidate@example.com', email_verified: true });
      if (url.includes('/threads/')) {
        const messageId = url.match(/\/thread(\d+)\?/)?.[1];
        const original = { id: 'message' + messageId, internalDate: String(replyTime - 60000), labelIds: ['SENT'],
          payload: { headers: [{ name: 'Message-ID', value: '<original@example.com>' }] } };
        const reply = { id: 'reply1', internalDate: String(replyTime), labelIds: ['INBOX'], payload: { headers: [
          { name: 'From', value: 'Recruiter <hr@example.com>' }, { name: 'Message-ID', value: '<reply@example.com>' }
        ] } };
        return Response.json({ messages: replies && url.includes('/thread2?') ? [original, reply] : [original] });
      }
      assert.match(url, /messages\/send$/);
      assert.equal(options.headers.Authorization, 'Bearer cached-access');
      const mail = JSON.parse(options.body);
      const raw = Buffer.from(mail.raw, 'base64url').toString('utf8');
      assert.match(raw, /To: hr@example.com/);
      sent++;
      if (sent === 3) {
        assert.equal(mail.threadId, 'thread2');
        assert.match(raw, /In-Reply-To: <reply@example.com>/);
        assert.match(raw, /Auto-Submitted: auto-replied/);
      }
      if (sent === 5) {
        assert.equal(mail.threadId, 'thread4');
        assert.match(raw, /In-Reply-To: <original@example.com>/);
      }
      return Response.json({ id: 'message' + sent, threadId: mail.threadId || 'thread' + sent });
    }
  });
  const start = await call('/connect', { monitor: true });
  assert.equal(start.status, 200);
  const cookie = start.headers.get('set-cookie').split(';')[0];
  const authorization = new URL((await start.json()).url);
  const callback = new URL(authorization.searchParams.get('redirect_uri'));
  callback.searchParams.set('code', 'fake-code');
  callback.searchParams.set('state', 'wrong');
  assert.equal((await fetch(callback, { headers: { Cookie: cookie } })).status, 403);
  callback.searchParams.set('state', authorization.searchParams.get('state'));
  const linked = await fetch(callback, { headers: { Cookie: cookie }, redirect: 'manual' });
  assert.equal(linked.status, 303);
  assert.doesNotMatch(await readFile(file, 'utf8'), /refresh-value-to-encrypt/);

  const outreach = { to: 'hr@example.com', subject: 'Referral inquiry', body: 'Would you be open to a brief career conversation?', job: 'Platform role' };
  await json('/settings', { mode: 'Notify', budget: 5, paused: false });
  const item = (await json('/queue', outreach)).mail[0];
  assert.equal(item.status, 'Needs approval');
  await json('/run', {});
  assert.equal(sent, 0);
  assert.equal((await call('/approve', { id: item.id })).status, 400);
  await json('/settings', { mode: 'Review', budget: 5, paused: false });
  await json('/approve', { id: item.id });
  assert.equal((await json('/run', {})).mail[0].status, 'Sent');
  assert.equal(sent, 1);
  await json('/settings', { mode: 'Autopilot', budget: 5, paused: false });
  assert.equal((await call('/queue', outreach)).status, 409);
  await json('/queue', { ...outreach, job: 'Cloud role', auto: true, acknowledgement: 'Thank you for getting back to me.' });
  await json('/run', {});
  assert.equal(sent, 2);
  clock += 6 * 60000;
  replies = true;
  await json('/run', {});
  const acknowledgement = (await json('/run', {})).mail.find(entry => entry.kind === 'Acknowledgement');
  assert.equal(acknowledgement.status, 'Sent');
  assert.equal(sent, 3);
  assert.equal((await json('/run', {})).mail.filter(entry => entry.kind === 'Acknowledgement').length, 1);
  assert.equal(refreshes, 1);
  await json('/queue', { ...outreach, job: 'SRE role', auto: true, reminder: 'Following up on my previous message.' });
  await json('/run', {});
  assert.equal(sent, 4);
  clock += 73 * 3600000;
  await json('/run', {});
  assert.equal((await json('/run', {})).mail.find(entry => entry.kind === 'Follow-up').status, 'Sent');
  assert.equal(sent, 5);
  assert.equal((await fetch(origin + '/api/automation/settings', { method: 'POST',
    headers: { 'Content-Type': 'application/json', Origin: 'https://example.com' }, body: '{}' })).status, 403);
});

test('Greenhouse automatically submits only newly discovered authorized fits and hands off extra questions', async t => {
  const board = 'example';
  const verifiedPostedAt = new Date(Date.now() - 86400000).toISOString();
  const sample = id => ({
    id: 'Greenhouse:example:' + id, title: 'DevOps Engineer', company: 'Example', location: 'Chennai, India',
    url: 'https://job-boards.greenhouse.io/example/jobs/' + id, mode: 'Remote', skills: ['AWS'], description: 'AWS', source: 'Greenhouse', verifiedPostedAt
  });
  let listings = [sample(1)];
  let posts = 0;
  const { file, json, call } = await fixture(t, {
    config: { greenhouseBoard: board, greenhouseKey: 'employer-test-key' },
    getBoard: async () => ({ status: 200, jobs: listings }),
    fetcher: async (url, options) => {
      assert.match(url, /^https:\/\/boards-api.greenhouse.io\/v1\/boards\/example\/jobs\/[235]/);
      if (url.endsWith('/5')) return Response.json({ id: 5 });
      if (options.method !== 'POST') return Response.json({ first_published: verifiedPostedAt, questions: [{
        required: true, fields: [{ name: url.includes('/3?') ? 'question_51' : 'resume_text' }]
      }] });
      posts++;
      assert.equal(options.headers.Authorization, 'Basic ' + Buffer.from('employer-test-key:').toString('base64'));
      assert.equal(JSON.parse(options.body).resume_text, 'My private resume text');
      return Response.json({ success: true });
    }
  });
  await json('/settings', { mode: 'Autopilot', budget: 5, paused: false, discover: true,
    boards: [{ provider: 'Greenhouse', board }], profile: { roles: 'DevOps Engineer', locations: 'India', mode: 'Remote', skills: 'AWS' } });
  const applicant = { board, firstName: 'Test', lastName: 'Candidate', email: 'candidate@example.com',
    resume: 'My private resume text', consent: true };
  assert.equal((await call('/application/rules', { ...applicant, consent: false })).status, 400);
  await json('/application/rules', applicant);
  assert.doesNotMatch(await readFile(file, 'utf8'), /My private resume text|candidate@example.com/);
  assert.equal((await json('/run', {})).applications.length, 0);
  await json('/application/manual', { jobKey: 'Greenhouse:example:4' });
  listings = [sample(1), sample(2), sample(3), sample(4), { ...sample(5), verifiedPostedAt: '' }];
  const first = await json('/run', {});
  assert.equal(first.applications.find(item => item.jobKey.endsWith(':2')).status, 'Submitted');
  assert.equal(first.applications.find(item => item.jobKey.endsWith(':2')).receipt.provider, 'Greenhouse');
  const second = await json('/run', {});
  assert.equal(second.applications.find(item => item.jobKey.endsWith(':3')).status, 'Needs you');
  assert.equal((await json('/run', {})).applications.length, 2);
  assert.equal(posts, 1);
});
test('dedicated addresses route employer and recruiter messages into Updates and replies wait for approval', async t => {
  let listing = [];
  const details = new Map();
  const fetched = [];
  const sent = [];
  let timestamp = Date.parse('2026-12-02T06:00:00Z');
  const clock = () => timestamp;
  const { file, call, json } = await fixture(t, {
    clock,
    config: { inboundDomain: 'inbox.example.com', inboundKey: 'test-resend-key' },
    fetcher: async (url, options) => {
      if (url.includes('api.resend.com')) {
        assert.equal(options.headers.Authorization, 'Bearer test-resend-key');
        if (url.includes('?')) return Response.json({ data: listing });
        const id = url.split('/').at(-1);
        fetched.push(id);
        return Response.json(details.get(id));
      }
      if (url.endsWith('/token')) return Response.json({
        refresh_token: 'test-refresh', access_token: 'test-access', expires_in: 3600,
        scope: 'https://www.googleapis.com/auth/gmail.send'
      });
      if (url.endsWith('/userinfo')) return Response.json({ sub: 'test', email: 'candidate@example.com', email_verified: true });
      assert.match(url, /messages\/send$/);
      sent.push(Buffer.from(JSON.parse(options.body).raw, 'base64url').toString('utf8'));
      return Response.json({ id: 'message' + sent.length, threadId: 'thread' + sent.length });
    }
  });
  const start = await call('/connect', { monitor: false });
  const cookie = start.headers.get('set-cookie').split(';')[0];
  const authorization = new URL((await start.json()).url);
  const callback = new URL(authorization.searchParams.get('redirect_uri'));
  callback.searchParams.set('code', 'local-code');
  callback.searchParams.set('state', authorization.searchParams.get('state'));
  assert.equal((await fetch(callback, { headers: { Cookie: cookie }, redirect: 'manual' })).status, 303);

  const job = { jobKey: 'role-123', job: 'DevOps Engineer · Example' };
  const application = await json('/inbox/address', job);
  const applicationAddress = application.inbox.addresses[0].address;
  assert.match(applicationAddress, /^apply-[a-f0-9]{32}@inbox\.example\.com$/);
  assert.equal((await json('/inbox/address', job)).inbox.addresses.length, 1);
  await json('/settings', { mode: 'Autopilot', budget: 5, paused: false });
  await json('/queue', { ...job, to: 'recruiter@example.com', subject: 'DevOps referral', body: 'May I ask about a referral?', auto: true });
  await json('/run', {});
  const replyAddress = sent[0].match(/Reply-To: (.+)\r\n/)?.[1];
  assert.match(replyAddress, /^reply-[a-f0-9]{32}@inbox\.example\.com$/);

  function receive(number, address, from, subject, body) {
    const id = 'c48eacd4-2e50-4c5b-a3d1-' + String(number).padStart(12, '0');
    const item = { id, to: [address], from, subject, created_at: new Date(clock() + 60000 + number).toISOString() };
    listing.unshift(item);
    details.set(id, { ...item, text: body, authentication: { dmarc: 'pass' }, message_id: '<reply' + number + '@example.com>' });
    return id;
  }

  const recruiter = receive(1, replyAddress, 'Recruiter <recruiter@example.com>', 'Re: DevOps referral', 'Please send more information.');
  receive(2, applicationAddress, 'employer@example.com', 'Interview invite', 'Are you available next week?');
  receive(3, applicationAddress, 'employer@example.com', 'Your verification code', 'Example secret 123456');
  const unrelated = receive(4, 'another@example.com', 'unrelated@example.com', 'Unrelated', 'Unrelated private body');
  const sync = await json('/inbox/sync', {});
  assert.deepEqual(sync.inbox.items.map(item => item.kind), ['Portal verification', 'Employer email', 'Recruiter reply']);
  assert.equal(sync.inbox.items[0].canDraft, false);
  assert.equal(sync.inbox.items[1].suggestedOutcome, 'Interview');
  assert.equal(sync.inbox.items[2].jobKey, job.jobKey);
  assert.equal(sync.inbox.items[2].body, 'Please send more information.');
  assert.equal(sync.mail[0].reply.id, recruiter);
  assert.ok(!fetched.includes(unrelated));
  assert.doesNotMatch(await readFile(file, 'utf8'), /Example secret 123456|Unrelated private body/);
  await json('/inbox/sync', {});
  assert.equal(fetched.length, 3);

  const draft = await json('/inbox/reply', { id: recruiter, body: 'Thank you. I can share more details.' });
  assert.equal(draft.mail[0].status, 'Needs approval');
  await json('/run', {});
  assert.equal(sent.length, 1);
  await json('/approve', { id: draft.mail[0].id });
  const approved = await json('/run', {});
  assert.equal(sent.length, 2);
  assert.match(sent[1], /In-Reply-To: <reply1@example.com>/);
  assert.equal(approved.inbox.items.find(item => item.id === recruiter).needsReply, false);
  const marks = await json('/inbox/read', { ids: sync.inbox.items.map(item => item.id) });
  assert.ok(marks.inbox.items.every(item => item.read));

  const campaign = { jobKey: 'post-fixture', job: 'Platform role', to: 'recruiter@example.com',
    subject: 'Following up after applying', body: 'Initial text', reminder: 'Following up once.' };
  assert.equal((await call('/campaign', campaign)).status, 400);
  await json('/application/manual', { jobKey: campaign.jobKey });
  const queued = (await json('/campaign', campaign)).mail[0];
  await json('/edit', { id: queued.id, body: 'Reviewed text' });
  await json('/run', {});
  assert.equal(sent.length, 2);
  await json('/approve', { id: queued.id });
  await json('/run', {});
  assert.equal(sent.length, 3);
  timestamp += 6 * 86400000;
  assert.equal((await json('/run', {})).mail.some(item => item.originalId === queued.id), false);
  timestamp += 86400000;
  const waiting = (await json('/run', {})).mail.find(item => item.originalId === queued.id);
  assert.equal(waiting.status, 'Needs approval');
  assert.equal(sent.length, 3);
  await json('/campaign/stop', { id: queued.id });
  assert.equal((await json('')).mail.find(item => item.id === waiting.id).status, 'Cancelled');
  const timeline = await json('/timeline?jobKey=' + job.jobKey);
  assert.ok(timeline.mail.length >= 2);
  assert.ok(timeline.mail.every(item => item.jobKey === job.jobKey && !Object.hasOwn(item, 'body')));

  const referralJob = 'role-referral-handoff';
  await json('/queue', { ...campaign, jobKey: referralJob, subject: 'Referral inquiry',
    body: 'May I ask about a referral?', auto: true, fallback: 'on' });
  await json('/run', {});
  timestamp += 73 * 3600000;
  let state = await json('/run', {});
  assert.equal(state.mail.find(item => item.jobKey === referralJob && item.kind === 'Follow-up').status, 'Sent');
  timestamp += 7 * 86400000;
  state = await json('/run', {});
  assert.ok(state.mail.find(item => item.jobKey === referralJob && item.kind === 'Outreach').fallbackAt);
  assert.equal(state.applications.length, 0);
});
