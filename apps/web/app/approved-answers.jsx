import { useState } from 'react';
import { request, useAction } from './client';
import { PanelBar } from './workspace-ui';

export default function ApprovedAnswers({ runId }) {
  const [packet, setPacket] = useState(null);
  const [copied, setCopied] = useState(false);
  const { busy, error, act } = useAction();

  return <section className="card autofill-panel">
    <PanelBar title="Employer form autofill" description="Copy approved answers to review in Jobmate Companion." />
    <div className="toolbar">
      {!packet ? <button className="secondary" disabled={busy} onClick={() => act(async () => {
        setPacket(await request('/api/dry-runs/' + runId + '/fill', 'POST'));
      })}>Prepare autofill</button> : <button className="secondary" disabled={busy} onClick={() => act(async () => {
        if (Date.now() - packet.created_at > 15 * 60000) {
          setPacket(null);
          setCopied(false);
          throw new Error('The answers expired. Prepare autofill again.');
        }
        await navigator.clipboard.writeText(JSON.stringify(packet));
        setCopied(true);
      })}>Copy {packet.answers.length} approved answers</button>}
      {copied && <p role="status">Open the employer form, open Jobmate Companion, and paste the answers to review them.</p>}
      {error && <p role="alert">{error}</p>}
    </div>
  </section>;
}
