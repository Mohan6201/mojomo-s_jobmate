import { randomBytes } from 'node:crypto';
import { mailbox } from './gmail.mjs';
import { suggestedOutcome } from './public/workflows.mjs';

const api = 'https://api.resend.com/emails/receiving';
const incomingId = /^[a-f0-9-]{36}$/i;
const asText = (value, size) => typeof value === 'string' ? value.slice(0, size) : '';

export function fromAddress(value) {
  if (typeof value !== 'string') return '';
  return mailbox(value.trim().match(/<([^<>]+)>$/)?.[1] || value.trim());
}

export function createInbox(config, fetcher = fetch) {
  const domain = config.inboundDomain?.toLowerCase();
  const enabled = Boolean(config.inboundKey && mailbox('career-ops@' + domain));

  function address(prefix) {
    return enabled ? prefix + '-' + randomBytes(16).toString('hex') + '@' + domain : '';
  }

  async function request(url) {
    const response = await fetcher(url, {
      headers: { Authorization: 'Bearer ' + config.inboundKey },
      redirect: 'error', signal: AbortSignal.timeout(12000)
    });
    if (!response.ok) throw new Error('The inbound email provider returned HTTP ' + response.status + '.');
    return response.json();
  }

  async function receive(routes, seen) {
    const fresh = [];
    const next = new Set(seen);
    const routeMap = new Map(routes.map(route => [route.address, route]));
    let after;
    // The first known item bounds subsequent scans. Unrelated mail bodies are never fetched.
    for (let page = 0; page < 5; page++) {
      const query = new URLSearchParams({ limit: '50' });
      if (after) query.set('after', after);
      const list = await request(api + '?' + query);
      if (!Array.isArray(list?.data)) throw new Error('The inbound email provider returned an invalid list.');
      let reachedKnown = false;
      for (const item of list.data) {
        if (!incomingId.test(item.id)) continue;
        if (seen.includes(item.id)) {
          reachedKnown = true;
          break;
        }
        const matches = [...new Set((item.to || []).map(fromAddress))]
          .map(recipient => routeMap.get(recipient)).filter(Boolean);
        next.add(item.id);
        if (matches.length !== 1) continue;
        const route = matches[0];
        const stamp = Date.parse(item.created_at);
        if (!Number.isFinite(stamp) || stamp < Date.parse(route.at) - 5000) continue;
        const full = await request(api + '/' + item.id);
        const sender = fromAddress(full.from || item.from);
        if (!sender) continue;
        const subject = asText(full.subject || item.subject, 180);
        const verification = /\b(?:verification code|security code|sign[ -]?in code|one[ -]?time (?:code|password|pin)|otp|passcode)\b/i.test(subject);
        const automated = Object.entries(full.headers || {}).some(([name, value]) => {
          const header = name.toLowerCase();
          const flags = String(value).trim().toLowerCase();
          return ['list-id', 'list-unsubscribe'].includes(header) ||
            header === 'auto-submitted' && flags !== 'no' ||
            header === 'precedence' && ['bulk', 'junk', 'list', 'auto_reply'].includes(flags);
        });
        const matchedContact = route.kind === 'Recruiter reply' && sender === route.contact;
        const replyHeader = (full.reply_to || []).map(fromAddress).filter(Boolean);
        const confirmedContact = (matchedContact || route.kind === 'Employer email') &&
          String(full.authentication?.dmarc).toLowerCase() === 'pass' &&
          (!replyHeader.length || replyHeader.length === 1 && replyHeader[0] === sender) &&
          !/(?:^|[.\-])(?:no-?reply|do-?not-?reply|mailer-daemon|postmaster)[.@]/i.test(sender);
        fresh.push({
          id: item.id, routeId: route.id, jobKey: route.jobKey, job: route.job,
          kind: verification ? 'Portal verification' : route.kind, sender,
          subject: verification ? 'Portal verification requested' : subject,
          body: verification ? 'Complete verification on the employer’s site. Open the receiving mailbox if you need the code.' :
            asText(full.text, 12000) || 'This message has no plain-text version. Open the receiving mailbox to view it.',
          at: new Date(stamp).toISOString(), automatic: automated, matchedContact,
          suggestedOutcome: !verification && route.kind === 'Employer email' ? suggestedOutcome(subject) : '',
          needsReply: !verification && !automated && (matchedContact || route.kind === 'Employer email'),
          replyTo: confirmedContact && !automated && !verification ? sender : '',
          parent: /^<[^<>\s@]+@[^<>\s@]+>$/.test(full.message_id || '') ? full.message_id : ''
        });
      }
      if (reachedKnown || !list.has_more || !list.data.length) break;
      after = list.data.at(-1).id;
      if (!incomingId.test(after)) break;
      if (page === 4 && seen.length) {
        // Do not move past mail that could not be inspected within this cycle.
        throw new Error('Inbound backlog exceeds the scan window. Review the receiving mailbox.');
      }
    }
    return { fresh, seen: [...next].slice(-5000) };
  }

  return { enabled, address, receive };
}
