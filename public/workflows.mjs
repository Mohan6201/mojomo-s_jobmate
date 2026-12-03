import { webUrl } from './model.mjs';

export const outcomeTypes = ['Recruiter reply', 'Screening', 'Assessment', 'Interview', 'Offer', 'Rejected', 'No response'];

export function suggestedOutcome(subject) {
  if (/\b(?:interview invite|interview invitation|schedule (?:an? |your )?interview)\b/i.test(subject)) return 'Interview';
  if (/\b(?:assessment invitation|assessment invite|take-home assessment|coding assessment|assessment task)\b/i.test(subject)) return 'Assessment';
  if (/\b(?:screening call|phone screen invitation|schedule (?:an? |your )?screening)\b/i.test(subject)) return 'Screening';
  if (/\b(?:offer letter|offer of employment)\b/i.test(subject)) return 'Offer';
  return '';
}

export function postingIdentity(value) {
  const safe = webUrl(value);
  if (!safe) return null;
  const url = new URL(safe);
  if (url.protocol !== 'https:' || url.port) return null;
  const greenhouse = ['boards.greenhouse.io', 'job-boards.greenhouse.io'].includes(url.hostname);
  const lever = ['jobs.lever.co', 'jobs.eu.lever.co'].includes(url.hostname);
  const ashby = url.hostname === 'jobs.ashbyhq.com';
  const path = url.pathname.split('/').filter(Boolean);
  const [board, second, third, fourth] = path;
  if (!/^[A-Za-z0-9_-]{1,80}$/.test(board || '')) return null;
  if (greenhouse && path.length === 3 && second === 'jobs' && /^\d{1,20}$/.test(third || '')) {
    return { provider: 'Greenhouse', board: board.toLowerCase(), id: third };
  }
  if ((lever || ashby) && (path.length === 2 || path.length === 3 && third === (ashby ? 'application' : 'apply')) &&
      /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(second || '')) {
    return { provider: ashby ? 'Ashby' : 'Lever', board, id: second, region: url.hostname === 'jobs.eu.lever.co' ? 'eu' : 'global' };
  }
  return null;
}

export function batchLinks(value) {
  const items = new Map();
  for (const input of value.trim().split(/\s+/).filter(Boolean)) {
    const link = webUrl(input);
    if (!link) throw new Error('Each entry must be a valid HTTP or HTTPS job link.');
    const url = new URL(link);
    url.hash = '';
    for (const key of [...url.searchParams.keys()]) {
      if (/^(utm_|trk$|trackingId$)/i.test(key)) url.searchParams.delete(key);
    }
    const known = postingIdentity(url.href);
    const key = known ? [known.provider, known.region, known.board, known.id].join(':') : url.href;
    if (!items.has(key)) items.set(key, url.href);
  }
  if (!items.size || items.size > 5) throw new Error('Enter one to five unique job links.');
  return [...items.values()];
}

export function isFresh(postedAt, now = Date.now()) {
  const date = Date.parse(postedAt);
  return Number.isFinite(date) && date <= now && now - date <= 30 * 86400000;
}

export function fiveWeekdays(at) {
  const date = new Date(at);
  for (let remaining = 5; remaining > 0;) {
    date.setUTCDate(date.getUTCDate() + 1);
    if (date.getUTCDay() !== 0 && date.getUTCDay() !== 6) remaining--;
  }
  return date.getTime();
}

export function collectTimeline(job, data) {
  const stageLabel = event => event.stage === 'Applied' && event.at === job.appliedAt && job.receiptSource !== 'provider'
    ? 'Application confirmed by you' : 'Moved to ' + event.stage;
  const events = [
    ...(job.history || []).filter(event => event.stage !== 'Applied' || job.receiptSource !== 'provider')
      .map(event => ({ at: event.at, label: stageLabel(event), detail: '' })),
    ...(!job.history?.some(event => event.stage === 'Applied') && job.appliedAt && job.receiptSource !== 'provider'
      ? [{ at: job.appliedAt, label: 'Application confirmed by you', detail: '' }] : []),
    ...(job.outcomes || []).map(event => ({ at: event.at, label: event.kind, detail: event.note })),
    ...(data?.applications || []).filter(item => item.jobKey === job.id).flatMap(item => [
      { at: item.at, label: 'Application queued', detail: '' },
      ...(item.submittedAt ? [{ at: item.submittedAt, label: 'Provider confirmed submission', detail: item.receipt?.provider || '' }] :
        ['Ready', 'Needs approval'].includes(item.status) ? [] : [{ at: item.attemptedAt || item.at,
          label: item.status, detail: item.issue || '' }])
    ]),
    ...(data?.mail || []).filter(item => item.jobKey === job.id).flatMap(item => [
      { at: item.at, label: 'Gmail · ' + item.kind + ' queued', detail: item.subject },
      ...(item.fallbackAt && !item.reply ? [{ at: item.fallbackAt, label: 'Direct application recommended after referral', detail: '' }] : []),
      ...(['Ready', 'Needs approval'].includes(item.status) ? [] : [{ at: item.sentAt || item.attemptedAt || item.at,
        label: 'Gmail · ' + item.status, detail: item.issue || item.subject }])
    ]),
    ...(data?.inbox?.items || []).filter(item => item.jobKey === job.id)
      .map(item => ({ at: item.at, label: item.suggestedOutcome ? item.suggestedOutcome + ' signal' : item.kind, detail: item.subject })),
    ...(job.outreachAt && !(data?.mail || []).some(item => item.jobKey === job.id && item.sentAt === job.outreachAt)
      ? [{ at: job.outreachAt, label: 'Outreach recorded', detail: '' }] : [])
  ];
  return events.filter(event => event.at).sort((a, b) => b.at.localeCompare(a.at));
}

const calendarText = value => String(value || '').replace(/\\/g, '\\\\').replace(/\r\n|\r|\n/g, '\\n').replace(/[;,]/g, '\\$&');
const stamp = value => new Date(value).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
function fold(line) {
  const encoder = new TextEncoder();
  const lines = [];
  let size = 0;
  let current = '';
  for (const character of line) {
    const bytes = encoder.encode(character).length;
    if (size + bytes > 75) {
      lines.push(current);
      current = ' ';
      size = 1;
    }
    current += character;
    size += bytes;
  }
  lines.push(current);
  return lines.join('\r\n');
}

export function calendarInvite(job, event) {
  const end = Date.parse(event.end);
  const start = Date.parse(event.start);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) throw new Error('Enter a valid start and end time.');
  const uid = String(event.id).replace(/[^a-z0-9_-]/gi, '');
  return ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//MOJOMO\'S Jobmate//Interview//EN', 'CALSCALE:GREGORIAN',
    'BEGIN:VEVENT', 'UID:' + uid + '@career-ops.local', 'DTSTAMP:' + stamp(event.at),
    'DTSTART:' + stamp(start), 'DTEND:' + stamp(end),
    'SUMMARY:' + calendarText(event.kind + ' with ' + job.company),
    'DESCRIPTION:' + calendarText([job.title, event.note].filter(Boolean).join('\n')),
    'END:VEVENT', 'END:VCALENDAR', ''].map(fold).join('\r\n');
}

export async function kitFingerprint(profile, job) {
  const source = [profile.name, profile.skills, profile.resume, profile.outreachTone, job.title, job.company, job.description, job.skills];
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(source)));
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}
