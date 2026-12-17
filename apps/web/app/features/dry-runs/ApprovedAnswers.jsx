import { useState } from 'react';
import { request, useAction } from '../../lib/client';
import { PanelBar } from '../../components/workspace-ui';

export default function ApprovedAnswers({ runId }) {
  const [packet, setPacket] = useState(null);
  const [copied, setCopied] = useState(false);
  const { busy, error, act } = useAction();

  return (
    <section className="card autofill-panel">
      <PanelBar
        title="Employer form autofill & résumé attachment"
        description="Copy approved answers or open Chrome Companion (with your API token) to autofill fields & attach your résumé PDF directly."
      />
      <div className="toolbar">
        {!packet ? (
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              act(async () => {
                setPacket(await request('/api/dry-runs/' + runId + '/fill', 'POST'));
              })
            }
          >
            Prepare autofill packet
          </button>
        ) : (
          <>
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  if (Date.now() - packet.created_at > 15 * 60000) {
                    setPacket(null);
                    setCopied(false);
                    throw new Error('The answers expired. Prepare autofill again.');
                  }
                  await navigator.clipboard.writeText(JSON.stringify(packet));
                  setCopied(true);
                })
              }
            >
              Copy {packet.answers.length} answers{packet.resume_attachment ? ` + ${packet.resume_attachment.filename}` : ''}
            </button>
            {packet.resume_attachment?.resume_url && (
              <a className="secondary" href={packet.resume_attachment.resume_url}>
                Download attached PDF
              </a>
            )}
          </>
        )}
        {copied && (
          <p role="status">
            Open the employer form, open Jobmate Companion, and paste (or click Auto-Load with your token) to fill fields and attach your résumé.
          </p>
        )}
        {error && <p role="alert">{error}</p>}
      </div>
    </section>
  );
}
