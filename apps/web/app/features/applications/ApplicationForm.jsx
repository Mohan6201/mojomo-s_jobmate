import { useState } from 'react';
import { request, useAction } from '../../lib/client';
import Icon from '../../components/workspace-icon';
import { Feedback, FieldGroup } from '../../components/workspace-ui';

export default function ApplicationForm({ onSaved, draft, clearDraft }) {
  const [openedFromDraft] = useState(Boolean(draft));
  const [receipt, setReceipt] = useState(!draft || Boolean(draft.excerpt));
  const [excerpt, setExcerpt] = useState(draft?.excerpt ?? '');
  const [title, setTitle] = useState(draft?.title ?? '');
  const [postingUrl, setPostingUrl] = useState(draft?.posting_url ?? '');
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();

  function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const { company, title: roleTitle, posting_url, ...details } = Object.fromEntries(new FormData(form));
    act(async () => {
      setStatus('');
      await request('/api/applications', 'POST', {
        company,
        title: roleTitle,
        posting_url,
        ...(receipt && { receipt: details }),
      });
      form.reset();
      setTitle('');
      setExcerpt('');
      setPostingUrl('');
      clearDraft?.();
      setStatus(receipt ? 'Application receipt recorded.' : 'Posting saved.');
      await onSaved();
    });
  }

  return (
    <details className="card compose-card" open={openedFromDraft || undefined}>
      <summary>
        <Icon name="plus" /> Record an application or save a posting
      </summary>
      <form onSubmit={submit} className="application-compose">
        <FieldGroup title="Job posting">
          <div className="form-pair">
            <label>
              Company <input name="company" required maxLength={220} />
            </label>
            <label>
              Job title{' '}
              <input
                name="title"
                required
                maxLength={220}
                value={title}
                onChange={(event) => setTitle(event.target.value)}
              />
            </label>
          </div>
          <label>
            Employer posting URL{' '}
            <input
              name="posting_url"
              type="url"
              required
              maxLength={2048}
              placeholder="https://"
              value={postingUrl}
              onChange={(event) => setPostingUrl(event.target.value)}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={receipt}
              onChange={(event) => setReceipt(event.target.checked)}
            />{' '}
            I have a confirmation receipt
          </label>
        </FieldGroup>
        {receipt && (
          <FieldGroup title="Employer confirmation">
            <label>
              Confirmation reference <input name="reference" required minLength={3} maxLength={120} />
            </label>
            <label>
              Confirmation source{' '}
              <select name="source">
                <option value="confirmation_page">Confirmation page</option>
                <option value="confirmation_email">Confirmation email</option>
              </select>
            </label>
            <label>
              Confirmation message{' '}
              <textarea
                name="excerpt"
                required
                maxLength={600}
                value={excerpt}
                onChange={(event) => setExcerpt(event.target.value)}
              />
            </label>
            <label>
              Submission date <input name="submitted_on" type="date" required />
            </label>
          </FieldGroup>
        )}
        <div>
          <button type="submit" disabled={busy}>
            {receipt ? 'Record application' : 'Save posting'}
          </button>
        </div>
        <Feedback error={error} status={status} />
      </form>
    </details>
  );
}
