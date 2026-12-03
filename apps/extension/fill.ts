export type Answer = { label: string; type: string; value: string };

export function parseAnswers(raw: string): { destination: string; answers: Answer[]; created_at: number } {
  if (raw.length > 256000) throw new Error('This answer packet is too large.');
  const data = JSON.parse(raw);
  if (data?.kind !== 'jobmate-reviews-v1' || typeof data.destination !== 'string' ||
      !Number.isFinite(data.created_at) || data.created_at > Date.now() + 60000 ||
      Date.now() - data.created_at > 15 * 60000 ||
      !Array.isArray(data.answers) || data.answers.length < 1 || data.answers.length > 60 ||
      !data.answers.every((item: Answer) => item && typeof item.label === 'string' &&
        item.label.length > 0 && item.label.length <= 220 &&
        ['text', 'email', 'tel', 'url', 'textarea'].includes(item.type) &&
        typeof item.value === 'string' && item.value.trim() && item.value.length <= 2000)) {
    throw new Error('Copy a current set of approved answers from Jobmate.');
  }
  return data;
}

// Chrome serializes this function into the active tab. Keep its dependencies inside it.
export function fillForm(destination: string, answers: Answer[], write: boolean): number[] {
  const canonical = location.origin + location.pathname.replace(/\/(?:apply|application)\/?$|\/$/, '');
  if (canonical !== destination) return [];
  const normalize = (value: string) => value.replace(/\s+/g, ' ').trim().replace(/[\s*:]+$/, '').toLowerCase();
  const controls = Array.from(document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('input, textarea'));
  const matches = answers.map((answer) => controls.filter((control) => {
    const associated = control.labels;
    const label = control.getAttribute('aria-label') || (associated?.length === 1 ? associated[0].textContent : '');
    return control.type === answer.type && label && normalize(label) === normalize(answer.label);
  }));
  const result: number[] = [];
  matches.forEach((fields, index) => {
    const [field] = fields;
    if (fields.length !== 1 || matches.some((others, i) => i !== index && others.includes(field)) ||
        !field.form || field.form.querySelector('input[type="password"]') ||
        field.matches(':disabled') || field.readOnly || field.value ||
        field.closest('[inert], [hidden]') || !field.getClientRects().length ||
        getComputedStyle(field).visibility !== 'visible' ||
        (field.maxLength >= 0 && answers[index].value.length > field.maxLength)) return;
    if (write) {
      const prototype = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, 'value')?.set?.call(field, answers[index].value);
      field.dispatchEvent(new Event('input', { bubbles: true }));
      field.dispatchEvent(new Event('change', { bubbles: true }));
    }
    result.push(index);
  });
  return result;
}
