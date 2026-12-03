import { useEffect, useState } from 'react';
import { ExternalLink, label, request, useAction } from './client';
import Icon from './workspace-icon';
import InterviewCalendar from './calendar';
import { Badge, FieldGroup, PanelBar } from './workspace-ui';

export function ApplicationForm({ onSaved, draft, clearDraft }) {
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
    const { company, title, posting_url, ...details } = Object.fromEntries(new FormData(form));
    act(async () => {
      setStatus('');
      await request('/api/applications', 'POST', { company, title, posting_url, ...(receipt && { receipt: details }) });
      form.reset();
      setTitle('');
      setExcerpt('');
      setPostingUrl('');
      clearDraft();
      setStatus(receipt ? 'Application receipt recorded.' : 'Posting saved.');
      await onSaved();
    });
  }

  return <details className="card compose-card" open={openedFromDraft || undefined}>
    <summary><Icon name="plus" /> Record an application or save a posting</summary>
    <form onSubmit={submit} className="application-compose">
      <FieldGroup title="Job posting">
        <div className="form-pair"><label>Company <input name="company" required maxLength={220} /></label>
        <label>Job title <input name="title" required maxLength={220} value={title} onChange={(event) => setTitle(event.target.value)} /></label></div>
        <label>Employer posting URL <input name="posting_url" type="url" required maxLength={2048} placeholder="https://"
          value={postingUrl} onChange={(event) => setPostingUrl(event.target.value)} /></label>
        <label className="check"><input type="checkbox" checked={receipt} onChange={(event) => setReceipt(event.target.checked)} /> I have a confirmation receipt</label>
      </FieldGroup>
      {receipt && <FieldGroup title="Employer confirmation">
        <label>Confirmation reference <input name="reference" required minLength={3} maxLength={120} /></label>
        <label>Confirmation source <select name="source"><option value="confirmation_page">Confirmation page</option><option value="confirmation_email">Confirmation email</option></select></label>
        <label>Confirmation message <textarea name="excerpt" required maxLength={600} value={excerpt} onChange={(event) => setExcerpt(event.target.value)} /></label>
        <label>Submission date <input name="submitted_on" type="date" required /></label>
      </FieldGroup>}
      <div><button disabled={busy}>{receipt ? 'Record application' : 'Save posting'}</button></div>
      {error && <p role="alert">{error}</p>}
      {status && <p role="status">{status}</p>}
    </form>
  </details>;
}

export function ApplicationDetail({ id, onChanged }) {
  const [item, setItem] = useState(null);
  const [loadError, setLoadError] = useState('');
  const { busy, error, act } = useAction();
  const path = '/api/applications/' + id;
  useEffect(() => {
    let active = true;
    request(path).then((data) => { if (active) setItem(data); })
      .catch((failure) => { if (active) setLoadError(failure.message); });
    return () => { active = false; };
  }, [path]);

  function update(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const { state, note } = Object.fromEntries(new FormData(form));
    act(async () => {
      await request(path + '/status', 'PATCH', { revision: item.revision, state, ...(note.trim() && { note }) });
      form.reset();
      setItem(await request(path));
      await onChanged();
    });
  }

  if (loadError) return <p role="alert">{loadError}</p>;
  if (!item) return <p role="status">Loading application…</p>;
  return <article className="card application-detail">
    <PanelBar title={item.title} description={item.company}><Badge value={item.state} /></PanelBar>
    <ExternalLink url={item.posting_url}>Open on employer site</ExternalLink>
    <div className="review-layout">
      {item.receipt_ref && <section className="receipt-panel"><h3>Employer receipt</h3><dl>
        <div><dt>Receipt</dt><dd>{item.receipt_ref}</dd></div>
        <div><dt>Source</dt><dd>{label(item.receipt_source)}</dd></div>
        <div><dt>Submitted</dt><dd>{item.applied_on}</dd></div>
        <div><dt>Confirmation</dt><dd>{item.receipt_excerpt}</dd></div>
      </dl></section>}
      {!!item.allowed_transitions?.length && <form className="review-editor" onSubmit={update}>
        <h3>Update application</h3>
        <label>Update status <select name="state" required><option value="">Select status</option>
          {item.allowed_transitions.map((state) => <option key={state} value={state}>{label(state)}</option>)}
        </select></label>
        <label>Note <textarea name="note" maxLength={600} /></label>
        <div><button disabled={busy}>Save status</button></div>
      </form>}
    </div>
    {error && <p role="alert">{error}</p>}
    {item.state === 'interview' && <InterviewCalendar item={item} />}
    <details><summary>Status history</summary><ol>{item.history?.map((entry, index) =>
      <li key={index}>{label(entry.state)} · {new Date(entry.occurred_at).toLocaleString()}{entry.note && <p>{entry.note}</p>}</li>
    )}</ol></details>
  </article>;
}
