import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto';

const googleToken = 'https://oauth2.googleapis.com/token';
const gmail = 'https://gmail.googleapis.com/gmail/v1/users/me';
const sendScope = 'https://www.googleapis.com/auth/gmail.send';
const metadataScope = 'https://www.googleapis.com/auth/gmail.metadata';
const emailScope = 'https://www.googleapis.com/auth/userinfo.email';
const headers = ['From', 'To', 'Subject', 'Message-ID', 'Auto-Submitted', 'Precedence', 'List-Id', 'List-Unsubscribe', 'Reply-To'];
const pathId = /^[A-Za-z0-9_-]{1,128}$/;

export const mailbox = value =>
  typeof value === 'string' && /^[a-z0-9.!#$%&'*+/=?^_{}|~-]+@[a-z0-9.-]+\.[a-z]{2,}$/i.test(value) && value.length <= 254
    ? value.toLowerCase() : '';

function headerMailbox(value) {
  return mailbox(value.match(/<([^<>]+)>$/)?.[1] || value.trim());
}

export function messageHeader(message, name) {
  return message.payload?.headers?.find(field => field.name.toLowerCase() === name.toLowerCase())?.value || '';
}

export function canAcknowledge(message, recipient) {
  const from = headerMailbox(messageHeader(message, 'From'));
  const replyTo = messageHeader(message, 'Reply-To');
  return from === recipient && (!replyTo || headerMailbox(replyTo) === from) &&
    !/(^|[.-])(no-?reply|do-?not-?reply|mailer-daemon|postmaster)[.@]/i.test(from) &&
    !message.labelIds?.some(label => ['SPAM', 'TRASH', 'SENT', 'DRAFT'].includes(label)) &&
    !messageHeader(message, 'List-Id') && !messageHeader(message, 'List-Unsubscribe') &&
    !['bulk', 'junk', 'list', 'auto_reply'].includes(messageHeader(message, 'Precedence').trim().toLowerCase()) &&
    ['', 'no'].includes(messageHeader(message, 'Auto-Submitted').trim().toLowerCase());
}

export function createGmail(config, fetcher = fetch) {
  const { clientId, clientSecret, origin } = config;
  const key = Buffer.from(config.key || '', 'base64');
  const enabled = Boolean(clientId && clientSecret && key.length === 32);
  const redirect = origin + '/api/automation/google/callback';
  let cache;

  async function request(url, options = {}) {
    const response = await fetcher(url, { ...options, signal: AbortSignal.timeout(15000), redirect: 'error' });
    const result = await response.json().catch(() => null);
    if (!response.ok) {
      const error = new Error(result?.error === 'invalid_grant'
        ? 'Google access expired or was revoked. Reconnect Gmail.'
        : 'Google returned HTTP ' + response.status + '.');
      error.status = response.status;
      error.reconnect = result?.error === 'invalid_grant' || response.status === 401;
      throw error;
    }
    return result;
  }

  function token(values) {
    return request(googleToken, { method: 'POST', body: new URLSearchParams({
      ...values, client_id: clientId, client_secret: clientSecret
    }) });
  }

  function seal(refresh, account) {
    const iv = randomBytes(12);
    const cipher = createCipheriv('aes-256-gcm', key, iv);
    cipher.setAAD(Buffer.from(account));
    const encrypted = Buffer.concat([cipher.update(refresh, 'utf8'), cipher.final()]);
    return [iv, cipher.getAuthTag(), encrypted].map(value => value.toString('base64url')).join('.');
  }

  function open(grant) {
    const [iv, tag, encrypted] = grant.token.split('.').map(value => Buffer.from(value, 'base64url'));
    const cipher = createDecipheriv('aes-256-gcm', key, iv);
    cipher.setAAD(Buffer.from(grant.account));
    cipher.setAuthTag(tag);
    return Buffer.concat([cipher.update(encrypted), cipher.final()]).toString('utf8');
  }

  async function access(grant, fresh = false) {
    if (!grant?.token || !enabled) throw new Error('Connect Gmail first.');
    if (!fresh && cache?.grant === grant.token && cache.expiry > Date.now() + 60000) return cache.access;
    let refresh;
    try { refresh = open(grant); } catch { throw Object.assign(new Error('The Gmail connection key changed. Reconnect Gmail.'), { reconnect: true }); }
    const result = await token({ grant_type: 'refresh_token', refresh_token: refresh });
    if (!result?.access_token) throw new Error('Google did not return an access token.');
    cache = { grant: grant.token, access: result.access_token, expiry: Date.now() + Number(result.expires_in || 0) * 1000 };
    return cache.access;
  }

  async function api(grant, url, options = {}) {
    const call = async fresh => request(url, { ...options, headers: {
      ...options.headers, Authorization: 'Bearer ' + await access(grant, fresh)
    } });
    // A rejected unauthorized request can safely refresh and try again.
    try { return await call(false); }
    catch (error) {
      if (error.status === 401) return call(true);
      throw error;
    }
  }

  return {
    enabled, redirect,
    authorization(state, verifier, monitor) {
      return 'https://accounts.google.com/o/oauth2/v2/auth?' + new URLSearchParams({
        client_id: clientId, redirect_uri: redirect, response_type: 'code',
        scope: ['openid', emailScope, sendScope, ...(monitor ? [metadataScope] : [])].join(' '),
        access_type: 'offline', prompt: 'consent select_account', state,
        code_challenge: createHash('sha256').update(verifier).digest('base64url'), code_challenge_method: 'S256'
      });
    },
    async connect(code, verifier) {
      const result = await token({ code, code_verifier: verifier, grant_type: 'authorization_code', redirect_uri: redirect });
      const scopes = new Set(result?.scope?.split(' '));
      if (!result?.refresh_token || !result.access_token || !scopes.has(sendScope)) {
        throw new Error('Google did not grant offline email sending access.');
      }
      const identity = await request('https://openidconnect.googleapis.com/v1/userinfo', {
        headers: { Authorization: 'Bearer ' + result.access_token }
      });
      const email = mailbox(identity?.email);
      if (!email || identity.email_verified !== true || !identity.sub) throw new Error('Google did not verify this email account.');
      return {
        id: randomBytes(16).toString('hex'), account: identity.sub, email,
        token: seal(result.refresh_token, identity.sub), monitor: scopes.has(metadataScope)
      };
    },
    async revoke(grant) {
      const response = await fetcher('https://oauth2.googleapis.com/revoke', {
        method: 'POST', body: new URLSearchParams({ token: open(grant) }),
        signal: AbortSignal.timeout(12000), redirect: 'error'
      });
      if (!response.ok && response.status !== 400) throw new Error('Google could not revoke this grant. Retry disconnecting.');
      cache = undefined;
    },
    async send(grant, mail) {
      return api(grant, gmail + '/messages/send', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(rawMessage(grant.email, mail))
      });
    },
    async thread(grant, id) {
      if (!grant.monitor || !pathId.test(id)) throw new Error('Thread monitoring is unavailable.');
      const query = new URLSearchParams({ format: 'metadata' });
      for (const header of headers) query.append('metadataHeaders', header);
      return api(grant, gmail + '/threads/' + id + '?' + query);
    }
  };
}

function messageId(value) {
  return /^<[^<>\s@]+@[^<>\s@]+>$/.test(value || '') ? value : '';
}

export function rawMessage(from, mail) {
  if (!mailbox(from) || !mailbox(mail.to) || typeof mail.body !== 'string' ||
      typeof mail.subject !== 'string' || !mail.subject.trim() || /[\r\n]/.test(mail.subject)) {
    throw new Error('Email fields are invalid.');
  }
  const encodedSubject = /^[\x20-\x7e]+$/.test(mail.subject) ? mail.subject :
    [...mail.subject].reduce((chunks, character) => {
      const last = chunks.length - 1;
      if (Buffer.byteLength(chunks[last] + character) > 42) chunks.push(character);
      else chunks[last] += character;
      return chunks;
    }, ['']).map(chunk => '=?UTF-8?B?' + Buffer.from(chunk).toString('base64') + '?=').join('\r\n ');
  const lines = [
    'From: ' + from, 'To: ' + mail.to, 'Subject: ' + encodedSubject,
    'MIME-Version: 1.0', 'Content-Type: text/plain; charset=UTF-8', 'Content-Transfer-Encoding: base64'
  ];
  if (mail.replyAddress) {
    if (!mailbox(mail.replyAddress)) throw new Error('Invalid reply address.');
    lines.push('Reply-To: ' + mail.replyAddress);
  }
  if (mail.parent) {
    if (mail.threadId && !pathId.test(mail.threadId) || !messageId(mail.parent)) throw new Error('Invalid email thread.');
    lines.push('In-Reply-To: ' + mail.parent, 'References: ' + mail.parent);
  }
  if (mail.auto) lines.push('Auto-Submitted: auto-replied');
  lines.push('', (Buffer.from(mail.body).toString('base64').match(/.{1,76}/g) || []).join('\r\n'));
  const raw = Buffer.from(lines.join('\r\n')).toString('base64url');
  return mail.parent && mail.threadId ? { raw, threadId: mail.threadId } : { raw };
}
