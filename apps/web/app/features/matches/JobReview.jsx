import { useEffect, useState } from 'react';
import { label, request, useAction, useWorkspaceLive } from '../../lib/client';
import { Badge, FitScore } from '../../components/workspace-ui';

export default function JobReview({ jobId }) {
  const [review, setReview] = useState(null);
  const { busy, error, act } = useAction();
  const { subscribe } = useWorkspaceLive();
  const endpoint = '/api/job-reviews/' + jobId;
  const report = review?.report;

  useEffect(() => {
    let active = true;
    const loadSaved = () =>
      request(endpoint)
        .then((data) => {
          if (active) setReview(data || { empty: true });
        })
        .catch(() => {});
    loadSaved();
    const unsubscribe = subscribe(['job_reviews'], loadSaved);
    return () => {
      active = false;
      unsubscribe();
    };
  }, [endpoint, subscribe]);

  return (
    <section className="job-review" aria-label="Job review">
      <div className="toolbar">
        <button
          className="secondary"
          type="button"
          disabled={busy}
          onClick={() => act(async () => setReview(await request(endpoint, 'POST')))}
        >
          {busy ? 'Reviewing…' : report ? 'Run review again' : 'Run job review'}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {review?.empty && <p className="subtle">No saved review yet. Run a review to generate a readiness checklist.</p>}
      {report && (
        <div className="review-agents">
          <p className="subtle">
            Reviewed {new Date(review.updated_at).toLocaleString()} · Rules & evidence check
          </p>
          <details open>
            <summary>Fit analysis</summary>
            <FitScore value={report.fit.score} />
            <p>{report.fit.coverage}% evidence coverage</p>
            <p>{report.fit.rationale}</p>
          </details>
          <details open>
            <summary>Application strategy</summary>
            {report.route.strategy && <Badge value={report.route.strategy} />}
            <p>{report.route.reason || 'No route is available for this listing.'}</p>
          </details>
          <details open>
            <summary>Readiness checklist</summary>
            <ol>
              {report.checklist.map((check) => (
                <li key={check}>{check}</li>
              ))}
            </ol>
            {!!report.fit.unverified.length && (
              <p className="subtle">Unverified: {report.fit.unverified.map(label).join(', ')}</p>
            )}
          </details>
        </div>
      )}
    </section>
  );
}
