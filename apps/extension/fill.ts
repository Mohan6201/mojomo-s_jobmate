export type Answer = { label: string; type: string; value: string };
export type ResumeAttachment = {
  filename: string;
  content_type: string;
  mode: string;
  resume_url: string;
};

export function parseAnswers(raw: string): {
  run_id?: string;
  destination: string;
  answers: Answer[];
  resume_attachment?: ResumeAttachment;
  created_at: number;
} {
  if (raw.length > 256000) throw new Error('This answer packet is too large.');
  const data = JSON.parse(raw);
  const allowedTypes = ['text', 'email', 'tel', 'url', 'number', 'textarea', 'select', 'radio', 'checkbox'];
  if (
    data?.kind !== 'jobmate-reviews-v1' ||
    typeof data.destination !== 'string' ||
    !Number.isFinite(data.created_at) ||
    data.created_at > Date.now() + 60000 ||
    Date.now() - data.created_at > 15 * 60000 ||
    !Array.isArray(data.answers) ||
    data.answers.length < 1 ||
    data.answers.length > 60 ||
    !data.answers.every(
      (item: Answer) =>
        item &&
        typeof item.label === 'string' &&
        item.label.length > 0 &&
        item.label.length <= 220 &&
        allowedTypes.includes(item.type) &&
        typeof item.value === 'string' &&
        item.value.trim() &&
        item.value.length <= 2000
    )
  ) {
    throw new Error('Copy a current set of approved answers from Jobmate.');
  }
  return data;
}

// Chrome serializes this function into the active tab. Keep its dependencies inside it.
export function fillForm(destination: string, answers: Answer[], write: boolean): number[] {
  const canonical = location.origin + location.pathname.replace(/\/(?:apply|application)\/?$|\/$/, '');
  const destCanon = destination.replace(/\/(?:apply|application)\/?$|\/$/, '');
  if (canonical !== destCanon && location.href.split('?')[0] !== destination) return [];
  const normalize = (value: string) => value.replace(/\s+/g, ' ').trim().replace(/[\s*:]+$/, '').toLowerCase();
  const controls = Array.from(
    document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>('input, textarea, select')
  );

  const labelFor = (control: HTMLElement): string => {
    const aria = control.getAttribute('aria-label');
    if (aria?.trim()) return aria;
    const htmlCtrl = control as HTMLInputElement;
    if (htmlCtrl.labels?.length) return htmlCtrl.labels[0].textContent || '';
    const container = control.closest('div, fieldset, li');
    const lbl = container?.querySelector('label');
    return lbl && !lbl.querySelector('input, select, textarea') ? lbl.textContent || '' : '';
  };

  const matches = answers.map((answer) =>
    controls.filter((control) => {
      const ctrlType = control instanceof HTMLSelectElement ? 'select' : control instanceof HTMLTextAreaElement ? 'textarea' : (control as HTMLInputElement).type || 'text';
      const typeCompatible =
        ctrlType === answer.type ||
        (['text', 'tel', 'url', 'number'].includes(answer.type) && ctrlType === 'text');
      const label = labelFor(control);
      return typeCompatible && label && normalize(label) === normalize(answer.label);
    })
  );

  const result: number[] = [];
  matches.forEach((fields, index) => {
    const [field] = fields;
    if (
      fields.length !== 1 ||
      matches.some((others, i) => i !== index && others.includes(field)) ||
      !field.form ||
      field.form.querySelector('input[type="password"]') ||
      field.matches(':disabled') ||
      (field as HTMLInputElement).readOnly ||
      field.closest('[inert], [hidden]') ||
      !field.getClientRects().length ||
      getComputedStyle(field).visibility !== 'visible'
    ) {
      return;
    }

    if (field instanceof HTMLSelectElement) {
      const targetVal = normalize(answers[index].value);
      const opt = Array.from(field.options).find(
        (o) => normalize(o.text) === targetVal || normalize(o.value) === targetVal || normalize(o.text).includes(targetVal)
      );
      if (!opt) return;
      if (write) {
        field.value = opt.value;
        field.dispatchEvent(new Event('input', { bubbles: true }));
        field.dispatchEvent(new Event('change', { bubbles: true }));
      }
      result.push(index);
      return;
    }

    if (field.value) return;
    if (field.maxLength >= 0 && answers[index].value.length > field.maxLength) return;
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

export function attachResumeFile(
  destination: string,
  filename: string,
  contentType: string,
  base64Bytes: string
): boolean {
  const canonical = location.origin + location.pathname.replace(/\/(?:apply|application)\/?$|\/$/, '');
  const destCanon = destination.replace(/\/(?:apply|application)\/?$|\/$/, '');
  if (canonical !== destCanon && location.href.split('?')[0] !== destination) return false;
  const inputs = Array.from(document.querySelectorAll<HTMLInputElement>('input[type="file"]')).filter(
    (el) => !el.disabled && !el.closest('[inert], [hidden]')
  );
  if (!inputs.length) return false;
  const resumeInput =
    inputs.find((el) => /resume|cv|curriculum/i.test(`${el.id} ${el.name} ${el.getAttribute('aria-label') || ''} ${el.closest('div, fieldset')?.textContent || ''}`)) ||
    inputs[0];
  const bin = atob(base64Bytes);
  const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) arr[i] = bin.charCodeAt(i);
  const file = new File([arr], filename, { type: contentType || 'application/pdf' });
  const dt = new DataTransfer();
  dt.items.add(file);
  resumeInput.files = dt.files;
  resumeInput.dispatchEvent(new Event('input', { bubbles: true }));
  resumeInput.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
}
