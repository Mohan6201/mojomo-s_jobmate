import { useEffect, useState } from 'react';
import { request, useAction, useWorkspaceLive } from '../lib/client';
import { ToggleSwitch } from './ui';

const endpoint = '/api/dry-runs/control';

export default function PreviewControl() {
  const [paused, setPaused] = useState(null);
  const [loadError, setLoadError] = useState('');
  const { busy, error, act } = useAction();
  const { subscribe } = useWorkspaceLive();

  useEffect(() => {
    let active = true;
    const load = () =>
      request(endpoint)
        .then((state) => {
          if (active) {
            setPaused(state.paused);
            setLoadError('');
          }
        })
        .catch((failure) => {
          if (active) setLoadError(failure.message);
        });
    load();
    const unsubscribe = subscribe(['owner', 'application_dry_runs'], load);
    return () => {
      active = false;
      unsubscribe();
    };
  }, [subscribe]);

  function toggle(nextOpen) {
    act(async () => {
      const state = await request(endpoint, 'PUT', { paused: !nextOpen });
      setPaused(state.paused);
    });
  }

  return (
    <section className="preview-control" data-paused={paused ?? undefined} aria-label="Application previews">
      <div className="w-full space-y-2">
        {paused !== null ? (
          <ToggleSwitch
            checked={!paused}
            onChange={toggle}
            disabled={busy}
            label={!paused ? 'Preview queue open' : 'Previews paused'}
            description={
              paused
                ? 'Queued previews wait while in-flight previews can finish cleanly.'
                : 'Playwright & LangGraph dry-run previews process new queue items automatically.'
            }
          />
        ) : (
          <p role="status" className="queue-status">
            <span aria-hidden="true"></span>
            {loadError ? 'Preview status unavailable' : 'Checking preview status…'}
          </p>
        )}
        {(error || loadError) && <p role="alert">{error || loadError}</p>}
      </div>
    </section>
  );
}
