import { confirmationExcerpt } from './confirmation.js';
import { attachResumeFile, fillForm, parseAnswers, type Answer, type ResumeAttachment } from './fill.js';
import { postingUrl, reviewUrl } from './posting.js';

const status = document.querySelector<HTMLParagraphElement>('#status')!;
const captureBtn = document.querySelector<HTMLButtonElement>('#capture')!;
const button = document.querySelector<HTMLButtonElement>('#review')!;
const tokenInput = document.querySelector<HTMLInputElement>('#api-token')!;

function extractPageSnapshot(): { title: string; company: string; description: string } {
  const title = (document.querySelector('h1')?.textContent || document.title || '').trim().slice(0, 220);
  const companyEl =
    document.querySelector('.job-details-jobs-unified-top-card__company-name a') ||
    document.querySelector('.jd-header-comp-name a') ||
    document.querySelector('[data-company-name]');
  const company = (companyEl?.textContent || location.hostname.replace(/^www\./, '')).trim().slice(0, 160);
  const descEl =
    document.querySelector('.jobs-description__content') ||
    document.querySelector('.styles_JDC__dang-inner-html__h0K4t') ||
    document.querySelector('#content, main, article');
  const description = (descEl?.textContent || document.body.innerText || '').trim().slice(0, 12000);
  return { title, company, description };
}

async function prepare() {
  const stored = await chrome.storage.local.get(['jobmate_token']);
  if (typeof stored.jobmate_token === 'string') {
    tokenInput.value = stored.jobmate_token;
  }
  tokenInput.addEventListener('change', () => {
    chrome.storage.local.set({ jobmate_token: tokenInput.value.trim() });
  });

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const posting = postingUrl(tab?.url);
  if (!posting) {
    status.textContent = 'Open a LinkedIn, Naukri, Workday, SmartRecruiters, Greenhouse, Lever, or Ashby job posting.';
    return;
  }
  const title = tab.title?.trim().slice(0, 220) ?? '';
  status.textContent = title || posting.hostname;
  button.hidden = false;
  captureBtn.hidden = false;

  if (tab.id !== undefined) {
    enableAutofill(tab.id, posting.href);
    enableConfirmation(tab.id, posting);
  }

  captureBtn.addEventListener('click', async () => {
    const token = tokenInput.value.trim();
    if (!token.startsWith('jm_pat_')) {
      status.textContent = 'Paste a scoped API token (jm_pat_...) from Settings → Security first.';
      return;
    }
    captureBtn.disabled = true;
    try {
      let snap = { title: title || 'Captured Role', company: posting.hostname, description: title };
      if (tab.id !== undefined) {
        const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: extractPageSnapshot });
        if (res?.result) snap = res.result;
      }
      const response = await fetch('http://127.0.0.1:18080/api/jobs/capture', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          apply_url: posting.href,
          title: snap.title || 'Captured Role',
          company: snap.company || posting.hostname,
          description: snap.description || snap.title,
          run_agents: true,
        }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || 'Capture failed');
      status.textContent = payload.agent_run?.summary || `Captured ${payload.job?.title}`;
    } catch (err) {
      status.textContent = (err as Error).message || 'Could not reach Jobmate API.';
    } finally {
      captureBtn.disabled = false;
    }
  });

  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      await chrome.tabs.create({ url: reviewUrl(posting, title) });
      window.close();
    } catch {
      status.textContent = 'Could not open Jobmate. Try again.';
      button.disabled = false;
    }
  });
}

function enableConfirmation(tabId: number, posting: URL) {
  const check = document.querySelector<HTMLButtonElement>('#confirmation')!;
  let excerpt: string | null = null;
  check.hidden = false;

  check.addEventListener('click', async () => {
    check.disabled = true;
    try {
      const [inspection] = await chrome.scripting.executeScript({
        target: { tabId }, func: confirmationExcerpt, args: [posting.href],
      });
      if (!inspection?.result) {
        excerpt = null;
        check.textContent = 'Check confirmation';
        status.textContent = 'No supported confirmation message found on this page.';
        return;
      }
      if (excerpt === inspection.result) {
        await chrome.tabs.create({ url: reviewUrl(posting, '', excerpt) });
        window.close();
        return;
      }
      excerpt = inspection.result;
      status.textContent = 'Confirmation detected: ' + excerpt;
      check.textContent = 'Review receipt in Jobmate';
    } catch {
      status.textContent = 'Could not check the active job page.';
    } finally {
      check.disabled = false;
    }
  });
}

function enableAutofill(tabId: number, destination: string) {
  const section = document.querySelector<HTMLElement>('#autofill')!;
  const autoLoad = document.querySelector<HTMLButtonElement>('#auto-load')!;
  const input = document.querySelector<HTMLTextAreaElement>('#answers')!;
  const preview = document.querySelector<HTMLButtonElement>('#preview')!;
  const list = document.querySelector<HTMLElement>('#review-fields')!;
  const notice = document.querySelector<HTMLElement>('#fill-status')!;
  const fill = document.querySelector<HTMLButtonElement>('#fill')!;
  let preparedAt = 0;
  let pendingResume: { meta: ResumeAttachment; b64: string } | null = null;
  let candidates: Array<{ answer: Answer; check: HTMLInputElement }> = [];
  section.hidden = false;

  async function execute(answers: Answer[], write: boolean) {
    const [result] = await chrome.scripting.executeScript({
      target: { tabId }, func: fillForm, args: [destination, answers, write],
    });
    return result?.result ?? [];
  }

  async function renderPacket(packet: ReturnType<typeof parseAnswers>) {
    if (postingUrl(packet.destination)?.href !== destination) {
      throw new Error('These answers belong to a different posting.');
    }
    const indices = await execute(packet.answers, false);
    preparedAt = packet.created_at;
    candidates = indices.map((index) => {
      const answer = packet.answers[index];
      const label = document.createElement('label');
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = true;
      label.append(check, ' ' + answer.label + ': ' + answer.value);
      list.append(label);
      return { answer, check };
    });
    fill.hidden = candidates.length === 0 && !pendingResume;
    notice.textContent = candidates.length || pendingResume
      ? `Review ${candidates.length} field(s)${pendingResume ? ` + attach ${pendingResume.meta.filename}` : ''} before filling.`
      : 'No matching empty fields were found.';
  }

  autoLoad.addEventListener('click', async () => {
    const token = tokenInput.value.trim();
    if (!token.startsWith('jm_pat_')) {
      notice.textContent = 'Save a scoped API token (jm_pat_...) above to use Auto-Load.';
      return;
    }
    autoLoad.disabled = true;
    fill.hidden = true;
    list.replaceChildren();
    pendingResume = null;
    notice.textContent = 'Fetching approved run & résumé PDF from Jobmate…';
    try {
      const runsRes = await fetch('http://127.0.0.1:18080/api/dry-runs?limit=50', {
        headers: { Authorization: `Bearer ${token}` },
      });
      const runsData = await runsRes.json();
      const approvedRuns = (runsData.runs || []).filter((r: { state: string }) => r.state === 'approved');
      let matchedPacket: ReturnType<typeof parseAnswers> | null = null;
      for (const r of approvedRuns.slice(0, 10)) {
        const fillRes = await fetch(`http://127.0.0.1:18080/api/dry-runs/${r.id}/fill`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!fillRes.ok) continue;
        const pkt = parseAnswers(await fillRes.text());
        if (postingUrl(pkt.destination)?.href === destination) {
          matchedPacket = pkt;
          break;
        }
      }
      if (!matchedPacket) {
        throw new Error('No approved dry run found matching this exact job URL.');
      }
      if (matchedPacket.resume_attachment?.resume_url) {
        const pdfRes = await fetch(`http://127.0.0.1:18080${matchedPacket.resume_attachment.resume_url}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (pdfRes.ok) {
          const buf = new Uint8Array(await pdfRes.arrayBuffer());
          let bin = '';
          for (let i = 0; i < buf.length; i += 1) bin += String.fromCharCode(buf[i]);
          pendingResume = { meta: matchedPacket.resume_attachment, b64: btoa(bin) };
        }
      }
      await renderPacket(matchedPacket);
    } catch (err) {
      notice.textContent = (err as Error).message || 'Could not auto-load approved run.';
    } finally {
      autoLoad.disabled = false;
    }
  });

  preview.addEventListener('click', async () => {
    preview.disabled = true;
    fill.hidden = true;
    list.replaceChildren();
    pendingResume = null;
    notice.textContent = '';
    try {
      const packet = parseAnswers(input.value);
      input.value = '';
      await renderPacket(packet);
    } catch (error) {
      notice.textContent = error instanceof SyntaxError ? 'Paste approved answers copied from Jobmate.' : (error as Error).message;
    } finally {
      preview.disabled = false;
    }
  });

  fill.addEventListener('click', async () => {
    if (Date.now() - preparedAt > 15 * 60000) {
      notice.textContent = 'The answers expired. Prepare a fresh set from Jobmate.';
      list.replaceChildren();
      fill.hidden = true;
      return;
    }
    const selected = candidates.filter(({ check }) => check.checked).map(({ answer }) => answer);
    if (!selected.length && !pendingResume) {
      notice.textContent = 'Select at least one answer.';
      return;
    }
    fill.disabled = true;
    preview.disabled = true;
    try {
      const filled = selected.length ? await execute(selected, true) : [];
      let attached = false;
      if (pendingResume) {
        const [attRes] = await chrome.scripting.executeScript({
          target: { tabId },
          func: attachResumeFile,
          args: [destination, pendingResume.meta.filename, pendingResume.meta.content_type, pendingResume.b64],
        });
        attached = Boolean(attRes?.result);
      }
      notice.textContent = `Filled ${filled.length} of ${selected.length} fields${attached ? ` & attached ${pendingResume?.meta.filename}` : ''}. Review and submit manually.`;
      candidates = [];
      pendingResume = null;
      list.replaceChildren();
      fill.hidden = true;
    } catch {
      notice.textContent = 'The form could not be filled. Reopen the extension on the job page.';
    } finally {
      fill.disabled = false;
      preview.disabled = false;
    }
  });
}

prepare().catch(() => {
  status.textContent = 'Could not read the active tab.';
});
