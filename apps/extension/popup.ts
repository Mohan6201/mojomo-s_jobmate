import { confirmationExcerpt } from './confirmation.js';
import { fillForm, parseAnswers, type Answer } from './fill.js';
import { postingUrl, reviewUrl } from './posting.js';

const status = document.querySelector<HTMLParagraphElement>('#status')!;
const button = document.querySelector<HTMLButtonElement>('#review')!;

async function prepare() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const posting = postingUrl(tab?.url);
  if (!posting) {
    status.textContent = 'Open an individual Greenhouse, Lever, or Ashby job posting.';
    return;
  }
  const title = tab.title?.trim().slice(0, 220) ?? '';
  status.textContent = title || posting.hostname;
  button.hidden = false;
  if (tab.id !== undefined) {
    enableAutofill(tab.id, posting.href);
    enableConfirmation(tab.id, posting);
  }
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
      // Recheck on the second click in case the active tab changed.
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
  const input = document.querySelector<HTMLTextAreaElement>('#answers')!;
  const preview = document.querySelector<HTMLButtonElement>('#preview')!;
  const list = document.querySelector<HTMLElement>('#review-fields')!;
  const notice = document.querySelector<HTMLElement>('#fill-status')!;
  const fill = document.querySelector<HTMLButtonElement>('#fill')!;
  let preparedAt = 0;
  let candidates: Array<{ answer: Answer; check: HTMLInputElement }> = [];
  section.hidden = false;

  async function execute(answers: Answer[], write: boolean) {
    const [result] = await chrome.scripting.executeScript({
      target: { tabId }, func: fillForm, args: [destination, answers, write],
    });
    return result?.result ?? [];
  }

  preview.addEventListener('click', async () => {
    preview.disabled = true;
    fill.hidden = true;
    list.replaceChildren();
    notice.textContent = '';
    try {
      const packet = parseAnswers(input.value);
      if (postingUrl(packet.destination)?.href !== destination) throw new Error('These answers belong to a different posting.');
      input.value = '';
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
      fill.hidden = candidates.length === 0;
      notice.textContent = candidates.length ? 'Review the answers before filling the form.' : 'No matching empty fields were found.';
    } catch (error) {
      notice.textContent = error instanceof SyntaxError ? 'Paste approved answers copied from Jobmate.' : (error as Error).message;
    } finally {
      preview.disabled = false;
    }
  });

  fill.addEventListener('click', async () => {
    if (Date.now() - preparedAt > 15 * 60000) {
      notice.textContent = 'The answers expired. Copy a new set from Jobmate.';
      list.replaceChildren();
      fill.hidden = true;
      return;
    }
    const selected = candidates.filter(({ check }) => check.checked).map(({ answer }) => answer);
    if (!selected.length) {
      notice.textContent = 'Select at least one answer.';
      return;
    }
    fill.disabled = true;
    preview.disabled = true;
    try {
      const filled = await execute(selected, true);
      notice.textContent = 'Filled ' + filled.length + ' of ' + selected.length + ' selected fields. Review the employer form.';
      candidates = [];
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
