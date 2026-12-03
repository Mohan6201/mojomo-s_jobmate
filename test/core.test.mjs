import assert from 'node:assert/strict';
import { once } from 'node:events';
import test from 'node:test';
import { demoJobs, defaultProfile, sampleProfile, scoreJob, makeKit, extractSkills, webUrl, findDuplicate, routeFor, nextStep, jobActivity } from '../public/model.mjs';
import { buildServer, getBoard } from '../server.mjs';

test('scores evidence, role, location and work mode separately', () => {
  const job = demoJobs[0];
  const score = scoreJob(sampleProfile, job);
  assert.equal(score.score, 100);
  assert.deepEqual(score.gaps, []);
  assert.equal(scoreJob({ ...sampleProfile, mode: 'Onsite', locations: 'Canada' }, job).score, 90);
  assert.equal(scoreJob(defaultProfile, job).score, null);
  const partial = scoreJob({ ...defaultProfile, skills: 'AWS' }, job);
  assert.deepEqual(partial.strengths, ['AWS']);
  assert.deepEqual(partial.gaps, ['Terraform', 'Docker', 'ECS', 'GitHub Actions']);
  assert.deepEqual(extractSkills('awsome Go to the office. Terraform and Golang.'), ['Terraform', 'Go']);
});

test('prepares editable drafts without adding an unsupported skill to the candidate experience', () => {
  const job = { ...demoJobs[1], contact: 'Avery' };
  const kit = makeKit(sampleProfile, job);
  assert.match(kit.highlights, /Kubernetes/);
  assert.match(kit.referral, /Hi Avery,/);
  assert.doesNotMatch(kit.cover, /Incident response/);
  assert.equal(routeFor(job), 'Referral');
  assert.equal(routeFor(demoJobs[1]), 'Direct');
});

test('deduplicates tracking links without collapsing distinct posting IDs', () => {
  const base = { ...demoJobs[0], source: 'Manual', url: 'https://example.com/jobs?gh_jid=11&utm_source=a' };
  assert.equal(findDuplicate([base], { ...base, id: 'second', url: 'https://www.example.com/jobs?ref=1&gh_jid=11#details' }), base);
  assert.equal(findDuplicate([base], { ...base, id: 'third', url: 'https://example.com/jobs?gh_jid=12' }), undefined);
  assert.equal(webUrl('javascript:alert(1)'), '');
  assert.equal(webUrl('https://user:pass@example.com'), '');
});

test('prioritizes blocked roles and leaves submitted roles out of the review queue', () => {
  const job = { stage: 'Saved' };
  assert.equal(nextStep(job).label, 'Prepare application kit');
  assert.equal(nextStep({ stage: 'Review', kit: {} }).label, 'Review application kit');
  assert.equal(nextStep({ stage: 'Ready' }).priority, 1);
  assert.equal(nextStep({ stage: 'Ready', blocker: 'Employer sign-in' }).priority, 0);
  assert.equal(nextStep({ stage: 'Applied', blocker: 'Employer sign-in' }), null);
});

test('lists recorded submissions and outreach once alongside stage changes', () => {
  const savedAt = '2026-12-01T12:00:00Z';
  const appliedAt = '2026-12-01T14:00:00Z';
  const outreachAt = '2026-12-01T15:00:00Z';
  const job = { appliedAt, outreachAt, history: [{ stage: 'Saved', at: savedAt }, { stage: 'Applied', at: appliedAt }] };
  assert.deepEqual(jobActivity(job).map(event => event.kind), ['Referrals', 'Applications', 'Stage']);
  assert.equal(jobActivity({ history: [{ stage: 'Ready', at: savedAt }] })[0].label, 'Moved to Ready');
});

test('normalizes both job board providers and decodes Greenhouse descriptions', async () => {
  const greenhouse = await getBoard('Greenhouse', 'example', 'Example Co', async url => {
    assert.match(url, /^https:\/\/boards-api\.greenhouse\.io\/v1\/boards\/example/);
    return Response.json({ jobs: [{ id: 11, title: 'Cloud Engineer', location: { name: 'Remote India' }, content: '&lt;p&gt;AWS &amp;amp; Terraform&lt;/p&gt;', absolute_url: 'https://example.com/jobs/11' }] });
  });
  assert.equal(greenhouse.jobs[0].description, 'AWS & Terraform');
  assert.equal(greenhouse.jobs[0].mode, 'Remote');
  assert.deepEqual(greenhouse.jobs[0].skills, ['AWS', 'Terraform']);
  const lever = await getBoard('Lever', 'example', '', async url => {
    assert.match(url, /^https:\/\/api\.lever\.co\/v0\/postings\/example/);
    return Response.json([{ id: '1', text: 'DevOps Engineer', categories: { location: 'Chennai' }, descriptionPlain: 'Kubernetes', hostedUrl: 'https://example.com/a', workplaceType: 'hybrid' }]);
  });
  assert.equal(lever.jobs[0].company, 'Example');
  assert.equal(lever.jobs[0].mode, 'Hybrid');
  assert.equal((await getBoard('Lever', 'missing', '', async () => new Response(null, { status: 404 }))).status, 404);
});

test('searches the real provider endpoint and keeps open, attributed postings', async t => {
  const server = buildServer(async url => {
    assert.equal(url.origin + url.pathname, 'https://himalayas.app/jobs/api/search');
    assert.equal(url.searchParams.get('q'), 'DevOps Engineer');
    assert.equal(url.searchParams.get('country'), 'IN');
    assert.equal(url.searchParams.get('page'), '2');
    const posting = { title: 'DevOps Engineer', companyName: 'Employer', locationRestrictions: ['India'],
      description: '<p>Deploy with AWS and Terraform</p>', applicationLink: 'https://himalayas.app/companies/employer/jobs/devops?utm_source=api' };
    return Response.json({ limit: 20, totalCount: 66, jobs: [
      posting, { ...posting, expiryDate: 1 }, { ...posting, applicationLink: 'https://example.com/jobs/devops' }
    ] });
  });
  t.after(() => new Promise(resolve => server.close(resolve)));
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const endpoint = 'http://127.0.0.1:' + server.address().port + '/api/jobs/search';
  assert.equal((await fetch(endpoint + '?q=DevOps&country=IND')).status, 400);
  const response = await fetch(endpoint + '?q=DevOps+Engineer&country=in&page=2');
  assert.equal(response.status, 200);
  const data = await response.json();
  assert.equal(data.hasMore, true);
  assert.equal(data.jobs.length, 1);
  assert.equal(data.jobs[0].source, 'Himalayas');
  assert.equal(data.jobs[0].location, 'India eligible');
  assert.match(data.jobs[0].url, /utm_source=api$/);
  assert.deepEqual(data.jobs[0].skills, ['AWS', 'Terraform']);
  assert.equal(data.jobs[0].verifiedPostedAt, undefined);
});

test('serves the app and only forwards valid same-origin draft inputs to the local model', async t => {
  let requests = 0;
  const server = buildServer(async (url, options) => {
    assert.equal(url, 'http://127.0.0.1:11434/api/chat');
    assert.match(JSON.parse(options.body).messages[0].content, /Never invent/);
    requests++;
    return Response.json({ message: { content: 'Edited draft' } });
  }, 'local-test:1b');
  t.after(() => new Promise(resolve => server.close(resolve)));
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const base = 'http://127.0.0.1:' + server.address().port;
  assert.match(await (await fetch(base)).text(), /MOJOMO'S Jobmate/);
  assert.equal((await fetch(base + '/api/jobs?provider=Greenhouse&board=..%2Fpath')).status, 400);
  const request = origin => fetch(base + '/api/draft', {
    method: 'POST', headers: { 'Content-Type': 'application/json', Origin: origin },
    body: JSON.stringify({ kind: 'cover', context: 'Candidate uses AWS.' })
  });
  assert.equal((await request('https://example.com')).status, 403);
  assert.deepEqual(await (await request(base)).json(), { draft: 'Edited draft' });
  assert.equal(requests, 1);
});
