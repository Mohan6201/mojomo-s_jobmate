import { createCipheriv, createDecipheriv, randomBytes } from 'node:crypto';
import { mailbox } from './gmail.mjs';
import { isFresh } from './public/workflows.mjs';

export function createApplications(config, fetcher = fetch) {
  const board = config.greenhouseBoard?.toLowerCase();
  const secret = config.greenhouseKey;
  const key = Buffer.from(config.key || '', 'base64');
  const enabled = /^[a-z0-9_-]{1,80}$/.test(board || '') && secret && key.length === 32;
  const base = 'https://boards-api.greenhouse.io/v1/boards/' + board + '/jobs/';

  function accepts(jobId) {
    return Boolean(enabled && new RegExp('^Greenhouse:' + board + ':\\d{1,20}$').test(jobId));
  }

  function protect(jobId, id, input) {
    if (!accepts(jobId) && !(enabled && id === 'rules' && jobId === board)) throw Object.assign(new Error('This employer board has no authorized submission connector.'), { status: 400 });
    const data = {
      first_name: String(input.firstName || '').trim().slice(0, 120),
      last_name: String(input.lastName || '').trim().slice(0, 120),
      email: mailbox(input.email),
      phone: String(input.phone || '').trim().slice(0, 40),
      resume_text: String(input.resume || '').trim().slice(0, 25000),
      cover_letter_text: String(input.cover || '').trim().slice(0, 6000)
    };
    if (input.consent !== true || !data.first_name || !data.last_name || !data.email || !data.resume_text) {
      throw Object.assign(new Error('Enter your name, email and résumé and authorize these details for this job.'), { status: 400 });
    }
    const iv = randomBytes(12);
    const cipher = createCipheriv('aes-256-gcm', key, iv);
    cipher.setAAD(Buffer.from(jobId + '/' + id));
    return [
      iv, Buffer.concat([cipher.update(JSON.stringify(data)), cipher.final()]), cipher.getAuthTag()
    ].map(part => part.toString('base64url')).join('.');
  }

  function read(item) {
    const [iv, encrypted, tag] = item.payload.split('.').map(part => Buffer.from(part, 'base64url'));
    const cipher = createDecipheriv('aes-256-gcm', key, iv);
    cipher.setAAD(Buffer.from(item.jobKey + '/' + item.id));
    cipher.setAuthTag(tag);
    return JSON.parse(Buffer.concat([cipher.update(encrypted), cipher.final()]));
  }

  async function postingDate(jobId) {
    if (!accepts(jobId)) return '';
    const response = await fetcher(base + jobId.split(':').at(-1), {
      redirect: 'error', signal: AbortSignal.timeout(12000)
    });
    return response.ok ? (await response.json())?.first_published || '' : '';
  }

  async function prepare(item) {
    if (!accepts(item.jobKey)) throw new Error('The employer connector is no longer available.');
    const endpoint = base + item.jobKey.split(':').at(-1);
    const response = await fetcher(endpoint + '?questions=true', {
      redirect: 'error', signal: AbortSignal.timeout(15000)
    });
    if (!response.ok) throw new Error('Greenhouse could not load this application form.');
    const form = await response.json();
    if (item.verifyFreshness && !isFresh(form?.first_published)) throw new Error('The original posting date could not be verified within 30 days.');
    const payload = read(item);
    const blocked = !Array.isArray(form?.questions) || form.location_questions?.length ||
      form.compliance?.length || form.demographic_questions?.questions?.length ||
      form.data_compliance?.length || form.data_compliance?.requires_consent || form.questions?.some(question => question.required &&
        !question.fields?.some(field => Object.hasOwn(payload, field.name) && payload[field.name]));
    if (blocked) throw new Error('The employer form requires additional answers or consent.');
    return { endpoint, payload };
  }

  async function submit({ endpoint, payload }) {
    const response = await fetcher(endpoint, {
      method: 'POST', headers: {
        Authorization: 'Basic ' + Buffer.from(secret + ':').toString('base64'),
        'Content-Type': 'application/json'
      },
      redirect: 'error', signal: AbortSignal.timeout(15000), body: JSON.stringify(payload)
    });
    if (!response.ok || response.status === 202) {
      throw Object.assign(new Error('Greenhouse returned HTTP ' + response.status + '.'), { status: response.status });
    }
    if (response.headers.get('content-type')?.includes('application/json')) {
      const result = await response.json();
      if (result?.success === false || result?.errors?.length || result?.error) {
        throw Object.assign(new Error('Greenhouse declined the submission.'), { status: 422 });
      }
    }
    return { at: new Date().toISOString(), provider: 'Greenhouse', status: response.status };
  }

  function readRules(sealed) {
    const data = read({ jobKey: board, id: 'rules', payload: sealed });
    return {
      firstName: data.first_name, lastName: data.last_name, email: data.email,
      phone: data.phone, resume: data.resume_text, cover: data.cover_letter_text, consent: true
    };
  }

  return { board: enabled ? board : '', accepts, protect, readRules, postingDate, prepare, submit };
}
