import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { buildServer } from '../server.mjs';
import { batchLinks, calendarInvite, collectTimeline, fiveWeekdays, isFresh, suggestedOutcome } from '../public/workflows.mjs';

test('extracts and deduplicates supported job links without losing meaningful query values', () => {
  const result = batchLinks('https://boards.greenhouse.io/acme/jobs/123?utm_source=mail\nhttps://job-boards.greenhouse.io/acme/jobs/123\nhttps://example.com/open?id=4#section');
  assert.deepEqual(result, ['https://boards.greenhouse.io/acme/jobs/123', 'https://example.com/open?id=4']);
  assert.throws(() => batchLinks('javascript:alert(1)'));
  assert.throws(() => batchLinks(Array.from({ length: 6 }, (_, i) => 'https://example.com/' + i).join('\n')));
});

test('uses the fixed public board origin to look up a posted job', async t => {
  let requests = 0;
  const ashbyId = '12345678-1234-1234-1234-123456789abc';
  const server = buildServer(async (url, options) => {
    requests++;
    if (url === 'https://api.ashbyhq.com/posting-api/job-board/acme') return Response.json({ jobs: [{
      jobUrl: 'https://jobs.ashbyhq.com/acme/' + ashbyId, title: 'Cloud Engineer',
      publishedAt: '2026-12-01T00:00:00Z', employmentType: 'FullTime', descriptionPlain: 'AWS', workplaceType: 'Remote'
    }] });
    assert.equal(url, 'https://boards-api.greenhouse.io/v1/boards/acme/jobs/123');
    assert.equal(options.redirect, 'error');
    return Response.json({ id: 123, title: 'Engineer', absolute_url: 'https://job-boards.greenhouse.io/acme/jobs/123',
      first_published: '2026-12-01T00:00:00Z', content: 'AWS', location: { name: 'India' } });
  }, '');
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise(resolve => server.close(resolve)));
  const base = 'http://127.0.0.1:' + server.address().port + '/api/job-link?';
  const lookup = async url => (await fetch(base + new URLSearchParams({ url }))).json();
  assert.equal((await lookup('https://boards.greenhouse.io.evil.example/acme/jobs/123')).job, null);
  assert.equal((await lookup('https://boards.greenhouse.io:444/acme/jobs/123')).job, null);
  const result = await lookup('https://job-boards.greenhouse.io/acme/jobs/123');
  assert.equal(result.job.id, 'Greenhouse:acme:123');
  assert.equal(result.job.verifiedPostedAt, '2026-12-01T00:00:00.000Z');
  const ashby = await lookup('https://jobs.ashbyhq.com/acme/' + ashbyId + '/application');
  assert.equal(ashby.job.id, 'Ashby:acme:' + ashbyId);
  assert.equal(ashby.job.employment, 'Full Time');
  assert.equal(requests, 2);
});

test('sets weekday reminders, distinguishes receipts and creates calendar files', () => {
  const at = '2026-12-04T05:30:00.000Z'; // Friday
  assert.equal(new Date(fiveWeekdays(at)).toISOString(), '2026-12-11T05:30:00.000Z');
  assert.ok(isFresh(at, Date.parse('2027-01-03T05:30:00Z')));
  assert.ok(!isFresh(at, Date.parse('2027-01-03T05:30:01Z')));
  assert.ok(!isFresh(''));
  assert.equal(suggestedOutcome('Your interview invitation'), 'Interview');
  assert.equal(suggestedOutcome('Application received'), '');
  const job = { id: 'fixture', company: 'A;B, Inc.', title: 'Platform', appliedAt: at,
    receiptSource: 'provider', history: [{ at, stage: 'Applied' }] };
  const events = collectTimeline(job, { applications: [{ jobKey: 'fixture', submittedAt: at, receipt: { provider: 'Greenhouse' } }] });
  assert.deepEqual(events.map(event => event.label), ['Provider confirmed submission']);
  const ics = calendarInvite(job, { id: 'invite', kind: 'Interview', at, start: at, end: '2026-12-04T06:30:00Z', note: 'Line one\nSecond line' });
  assert.match(ics, /DTSTART:20261204T053000Z/);
  assert.match(ics, /SUMMARY:Interview with A\\;B\\, Inc\./);
  assert.match(ics, /DESCRIPTION:Platform\\nLine one\\nSecond line/);
  assert.ok(ics.endsWith('END:VCALENDAR\r\n'));
});
