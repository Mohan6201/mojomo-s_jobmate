import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createAccount } from '../account.mjs';
import { createAutomation } from '../automation.mjs';
import { buildServer } from '../server.mjs';

test('a local account protects the workspace and persists worker controls', async t => {
  const directory = await mkdtemp(join(tmpdir(), 'jobmate-account-'));
  const file = join(directory, 'account.json');
  let clock = Date.now();
  const automation = createAutomation({ file: join(directory, 'automation.json'), config: {}, getBoard: async () => ({ jobs: [] }) });
  const server = buildServer(fetch, '', automation, createAccount(file, () => clock));
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(async () => {
    await new Promise(resolve => server.close(resolve));
    await automation.stop();
    await rm(directory, { recursive: true, force: true });
  });
  const base = 'http://127.0.0.1:' + server.address().port;
  const password = 'test workspace password';
  const request = (path, body, cookie, origin = base) => fetch(base + path, {
    method: 'POST', headers: { Origin: origin, 'Content-Type': 'application/json', ...(cookie ? { Cookie: cookie } : {}) },
    body: JSON.stringify(body)
  });
  const guest = await fetch(base, { redirect: 'manual' });
  assert.equal(guest.status, 303);
  assert.equal(guest.headers.get('location'), '/signin');
  assert.match(await (await fetch(base + '/signin')).text(), /Sign in to Jobmate/);
  assert.equal((await fetch(base + '/api/automation')).status, 401);
  assert.equal((await request('/api/session/setup', { password }, '', 'https://example.com')).status, 403);
  const setup = await request('/api/session/setup', { password });
  assert.equal(setup.status, 200);
  assert.match(setup.headers.get('set-cookie'), /HttpOnly; SameSite=Lax/);
  const cookie = setup.headers.get('set-cookie').split(';')[0];
  assert.doesNotMatch(await readFile(file, 'utf8'), /test workspace password/);
  assert.equal((await request('/api/session/setup', { password })).status, 409);
  assert.match(await (await fetch(base, { headers: { Cookie: cookie } })).text(), /#settings/);
  const options = { mode: 'Autopilot', budget: 3, paused: true, discover: false };
  const updated = await request('/api/automation/settings', options, cookie);
  assert.equal(updated.status, 200);
  const resumed = await request('/api/automation/worker', { paused: false }, cookie);
  assert.deepEqual((await resumed.json()).settings, { ...options, paused: false });
  const snapshot = await fetch(base + '/api/automation', { headers: { Cookie: cookie } });
  assert.deepEqual((await snapshot.json()).settings, { ...options, paused: false });
  assert.equal((await request('/api/session/signout', {}, cookie)).status, 200);
  assert.equal((await fetch(base + '/api/automation', { headers: { Cookie: cookie } })).status, 401);
  assert.equal((await request('/api/session/signin', { password: 'incorrect password for test' })).status, 401);
  assert.equal((await request('/api/session/signin', { password })).status, 429);
  clock += 2000;
  const signIn = await request('/api/session/signin', { password });
  assert.equal(signIn.status, 200);
  const restoredCookie = signIn.headers.get('set-cookie').split(';')[0];
  clock += 12 * 60 * 60 * 1000;
  assert.equal((await fetch(base + '/api/automation', { headers: { Cookie: restoredCookie } })).status, 401);
});
