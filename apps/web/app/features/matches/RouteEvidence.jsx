import { useState } from 'react';
import { label, request, useAction, useLiveResource } from '../../lib/client';
import { Badge, Feedback } from '../../components/workspace-ui';

const CHANNEL_OPTIONS = {
  referrer: ['linkedin', 'email'],
  recruiter: ['email'],
  portal: ['linkedin', 'naukri', 'internshala'],
};

export default function RouteEvidence({ jobId, onUpdated }) {
  const [kind, setKind] = useState('referrer');
  const [channel, setChannel] = useState('linkedin');
  const [contactLabel, setContactLabel] = useState('');
  const [destination, setDestination] = useState('');
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();

  const { items, loadError, refresh } = useLiveResource('/api/route-evidence?job_id=' + jobId, {
    key: 'evidence',
    scopes: ['job_route_evidence'],
    fallbackInterval: 0,
  });

  function changeKind(nextKind) {
    setKind(nextKind);
    setChannel(CHANNEL_OPTIONS[nextKind][0]);
    setDestination('');
  }

  async function submit(event) {
    event.preventDefault();
    await act(async () => {
      setStatus('');
      await request('/api/route-evidence', 'POST', {
        job_id: jobId,
        kind,
        channel,
        contact_label: contactLabel.trim() || null,
        destination: kind === 'portal' ? destination.trim() : null,
      });
      setContactLabel('');
      setDestination('');
      setStatus('Verified route evidence saved and route refreshed.');
      await refresh();
      await onUpdated?.();
    });
  }

  async function revoke(entry) {
    await act(async () => {
      setStatus('');
      const params = new URLSearchParams({ job_id: String(jobId), kind: entry.kind, channel: entry.channel });
      await request('/api/route-evidence?' + params, 'DELETE');
      setStatus('Route evidence removed and route refreshed.');
      await refresh();
      await onUpdated?.();
    });
  }

  return (
    <div className="inline-panel">
      <h4>Verified route contacts &amp; portals</h4>
      <p className="subtle">
        Attach a verified referrer, recruiter, or portal posting URL to enable Referral, Email, or Portal routing.
      </p>
      <Feedback error={error || loadError} status={status} />
      {!!items?.length && (
        <ul className="record-list">
          {items.map((entry) => (
            <li key={`${entry.kind}-${entry.channel}`} className="record-row">
              <div>
                <Badge value={entry.kind} /> <span className="subtle">{label(entry.channel)}</span>
                {entry.contact_label && <p>{entry.contact_label}</p>}
                {entry.destination && <p className="subtle">{entry.destination}</p>}
              </div>
              <button type="button" className="quiet" disabled={busy} onClick={() => revoke(entry)}>
                Revoke
              </button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={submit}>
        <div className="form-pair">
          <label>
            Evidence type
            <select value={kind} onChange={(e) => changeKind(e.target.value)}>
              <option value="referrer">Verified referrer</option>
              <option value="recruiter">Verified recruiter</option>
              <option value="portal">Verified portal link</option>
            </select>
          </label>
          <label>
            Channel
            <select value={channel} onChange={(e) => setChannel(e.target.value)}>
              {CHANNEL_OPTIONS[kind].map((ch) => (
                <option key={ch} value={ch}>
                  {label(ch)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label>
          Contact name or note
          <input
            maxLength={160}
            value={contactLabel}
            onChange={(e) => setContactLabel(e.target.value)}
            placeholder={kind === 'portal' ? 'e.g. LinkedIn verified listing' : 'e.g. Alex Rivera (Staff SRE)'}
          />
        </label>
        {kind === 'portal' && (
          <label>
            Portal posting URL (HTTPS)
            <input
              type="url"
              required
              maxLength={2048}
              value={destination}
              onChange={(e) => setDestination(e.target.value)}
              placeholder={`https://www.${channel}.com/...`}
            />
          </label>
        )}
        <div>
          <button type="submit" className="secondary" disabled={busy}>
            Save route evidence
          </button>
        </div>
      </form>
    </div>
  );
}
