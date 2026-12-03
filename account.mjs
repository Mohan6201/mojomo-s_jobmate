import { randomBytes, scrypt, timingSafeEqual } from 'node:crypto';
import { link, mkdir, readFile, unlink, writeFile } from 'node:fs/promises';
import { dirname } from 'node:path';
import { promisify } from 'node:util';

const derive = promisify(scrypt);
const parameters = { N: 131072, r: 8, p: 1, maxmem: 160 * 1024 * 1024 };
const cookieName = 'jobmate_session';
const lifetime = 12 * 60 * 60;
const cookie = (token, maxAge) => cookieName + '=' + token + '; Path=/; HttpOnly; SameSite=Lax; Max-Age=' + maxAge;

function sessionToken(req) {
  return (req.headers.cookie || '').split(';').map(pair => pair.trim())
    .find(pair => pair.startsWith(cookieName + '='))?.slice(cookieName.length + 1);
}

async function readPassword(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 2048) return '';
    chunks.push(chunk);
  }
  const result = JSON.parse(Buffer.concat(chunks));
  return typeof result?.password === 'string' && result.password.length <= 128 ? result.password : '';
}

export function createAccount(file, now = Date.now) {
  const sessions = new Map();
  let credentialOperation = false;
  let nextAttempt = 0;
  let failures = 0;

  function authorized(req) {
    const token = sessionToken(req);
    const expires = sessions.get(token);
    if (expires > now()) return true;
    sessions.delete(token);
    return false;
  }

  async function handle(req, res, path, json) {
    const reply = (status, body) => json(res, status, body);
    const origin = 'http://' + req.headers.host;
    if (path === '/api/session' && req.method === 'GET') {
      try {
        await readFile(file);
        return reply(200, { initialized: true, signedIn: authorized(req) });
      } catch (error) {
        if (error.code === 'ENOENT') return reply(200, { initialized: false, signedIn: false });
        return reply(500, { error: 'Could not read the local account.' });
      }
    }
    if (req.method !== 'POST' || req.headers.origin !== origin ||
        !/^application\/json\b/i.test(req.headers['content-type'] || '')) {
      return reply(403, { error: 'Use the local Jobmate sign-in page.' });
    }
    if (path === '/api/session/signout') {
      sessions.delete(sessionToken(req));
      res.setHeader('Set-Cookie', cookie('', 0));
      return reply(200, { signedIn: false });
    }
    const setup = path === '/api/session/setup';
    if (!setup && path !== '/api/session/signin') return reply(404, { error: 'Account action not found.' });
    if (credentialOperation || now() < nextAttempt) return reply(429, { error: 'Wait a moment before trying again.' });
    credentialOperation = true;
    try {
      let password;
      try { password = await readPassword(req); } catch { return reply(400, { error: 'Enter a valid password.' }); }
      if (password.length < 12) return reply(400, { error: 'Use a password between 12 and 128 characters.' });
      if (setup) {
        try {
          await readFile(file);
          return reply(409, { error: 'A local account already exists. Sign in instead.' });
        } catch (error) {
          if (error.code !== 'ENOENT') throw error;
        }
        const salt = randomBytes(24);
        const hash = await derive(password, salt, 64, parameters);
        const temporary = file + '.' + randomBytes(12).toString('hex') + '.tmp';
        await mkdir(dirname(file), { recursive: true });
        try {
          await writeFile(temporary, JSON.stringify({ salt: salt.toString('hex'), hash: hash.toString('hex') }), { mode: 0o600, flag: 'wx' });
          await link(temporary, file);
        } catch (error) {
          if (error.code === 'EEXIST') return reply(409, { error: 'A local account already exists. Sign in instead.' });
          throw error;
        } finally {
          await unlink(temporary).catch(() => {});
        }
      } else {
        let saved;
        try { saved = JSON.parse(await readFile(file, 'utf8')); }
        catch (error) {
          if (error.code === 'ENOENT') return reply(409, { error: 'Create the local account first.' });
          throw error;
        }
        const expected = Buffer.from(saved.hash, 'hex');
        const actual = await derive(password, Buffer.from(saved.salt, 'hex'), 64, parameters);
        if (expected.length !== actual.length || !timingSafeEqual(expected, actual)) {
          failures++;
          nextAttempt = now() + Math.min(30_000, failures * 1000);
          return reply(401, { error: 'Incorrect password.' });
        }
      }
      failures = 0;
      nextAttempt = 0;
      sessions.delete(sessionToken(req));
      for (const [token, expires] of sessions) if (expires <= now()) sessions.delete(token);
      const token = randomBytes(32).toString('hex');
      sessions.set(token, now() + lifetime * 1000);
      res.setHeader('Set-Cookie', cookie(token, lifetime));
      return reply(200, { signedIn: true });
    } catch {
      return reply(500, { error: 'Could not open the local account. Check the data directory.' });
    } finally {
      credentialOperation = false;
    }
  }

  return { authorized, handle };
}
