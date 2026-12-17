import { useState } from 'react';
import { request, useAction } from '../../lib/client';
import { Feedback, FitScore } from '../../components/workspace-ui';

export default function ResumeTailor({ job }) {
  const [kit, setKit] = useState(null);
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();

  function loadKit() {
    act(async () => {
      setStatus('');
      const data = await request(`/api/jobs/${job.job_id}/tailor-resume`);
      setKit(data);
    });
  }

  async function copyMarkdown() {
    if (!kit) return;
    try {
      await navigator.clipboard.writeText(kit.markdown);
      setStatus('Tailored résumé kit copied as Markdown.');
    } catch {
      setStatus('Copy failed — use Download .md instead.');
    }
  }

  function downloadFile(extension) {
    if (!kit) return;
    const content = kit.markdown;
    const url = URL.createObjectURL(
      new Blob([content], { type: extension === 'md' ? 'text/markdown;charset=utf-8' : 'text/plain;charset=utf-8' })
    );
    const link = document.createElement('a');
    link.href = url;
    link.download = `Jobmate-tailored-${job.job_id}.${extension}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setStatus(`Downloaded tailored résumé (.${extension}).`);
  }

  function downloadPdf() {
    if (!kit) return;
    act(async () => {
      setStatus('');
      const res = await fetch('/api/documents/export-pdf', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          job_id: job.job_id,
          tailored_kit: {
            summary_pitch: kit.summary_pitch,
            matched_skills: kit.matched_skills,
            ranked_experience: kit.ranked_experience,
          },
        }),
      });
      if (!res.ok) {
        const msg = await res.text().catch(() => '');
        throw new Error(msg || `PDF export failed (${res.status})`);
      }
      const blob = await res.blob();
      const disp = res.headers.get('content-disposition') || '';
      const match = /filename="?([^"]+)"?/i.exec(disp);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = match ? match[1] : `Jobmate-ATS-${job.job_id}.pdf`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setStatus('Downloaded ATS-formatted PDF résumé.');
    });
  }

  function saveToLibrary() {
    if (!kit) return;
    act(async () => {
      setStatus('');
      await request('/api/documents', 'POST', {
        kind: 'resume',
        title: `${job.title} — ${job.company}`,
        target_role: job.title,
        company: job.company,
        job_id: job.job_id,
        content: kit.markdown,
      });
      setStatus('Saved to Profile → Saved résumés & cover letters.');
    });
  }

  return (
    <section className="inline-panel tailor-panel" aria-label="Résumé tailoring">
      <div className="panel-bar">
        <div>
          <h4>Tailored résumé &amp; gap kit</h4>
          <p className="subtle">Rank your approved résumé bullets and prioritize skills for this opening.</p>
        </div>
        <button type="button" className="secondary" disabled={busy} onClick={loadKit}>
          {busy ? 'Tailoring…' : kit ? 'Refresh tailored kit' : 'Generate tailored kit'}
        </button>
      </div>
      <Feedback error={error} status={status} />

      {kit && (
        <div className="tailor-body">
          <div className="tailor-summary">
            <FitScore value={kit.score} compact />
            <div>
              <p>
                <strong>Tailored pitch:</strong> {kit.summary_pitch}
              </p>
              <p className="subtle">{kit.coverage}% evidence coverage</p>
            </div>
          </div>

          <div className="two-col">
            <div>
              <strong>Matched profile skills ({kit.matched_skills.length})</strong>
              {kit.matched_skills.length ? (
                <ul className="selection-chips">
                  {kit.matched_skills.map((s) => (
                    <li key={s} className="chip-positive">
                      {s}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="subtle">No matched approved skills detected.</p>
              )}
            </div>
            <div>
              <strong>Missing / unapproved skills ({kit.missing_skills.length})</strong>
              {kit.missing_skills.length ? (
                <ul className="selection-chips">
                  {kit.missing_skills.map((s) => (
                    <li key={s} className="chip-gap">
                      {s}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="subtle">No skill gaps identified.</p>
              )}
            </div>
          </div>

          {!!kit.ranked_experience?.length && (
            <details open>
              <summary>Top relevant résumé bullets ({kit.ranked_experience.length})</summary>
              <ol className="tailor-bullets">
                {kit.ranked_experience.slice(0, 6).map((item, idx) => (
                  <li key={idx}>
                    <span>{item.text}</span>
                    {!!item.matched_terms?.length && (
                      <p className="subtle">Matches: {item.matched_terms.join(', ')}</p>
                    )}
                  </li>
                ))}
              </ol>
            </details>
          )}

          <div className="toolbar">
            <button type="button" disabled={busy} onClick={downloadPdf}>
              Download ATS PDF
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={saveToLibrary}>
              Save to library
            </button>
            <button type="button" className="secondary" onClick={copyMarkdown}>
              Copy Markdown kit
            </button>
            <button type="button" className="secondary" onClick={() => downloadFile('md')}>
              Download .md
            </button>
            <button type="button" className="quiet" onClick={() => downloadFile('txt')}>
              Download .txt
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
