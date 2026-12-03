import { useEffect, useState } from 'react';
import { request, useAction } from './client';
import Icon from './workspace-icon';

const endpoint = '/api/dry-runs/control';

export default function PreviewControl() {
  const [paused, setPaused] = useState(null);
  const [loadError, setLoadError] = useState('');
  const { busy, error, act } = useAction();

  useEffect(() => {
    let active = true;
    request(endpoint).then((state) => {
      if (active) setPaused(state.paused);
    }).catch((failure) => {
      if (active) setLoadError(failure.message);
    });
    return () => { active = false; };
  }, []);

  function toggle() {
    act(async () => {
      const state = await request(endpoint, 'PUT', { paused: !paused });
      setPaused(state.paused);
    });
  }

  return <section className="preview-control" data-paused={paused ?? undefined} aria-label="Application previews">
    <div>
      <p role="status" className="queue-status"><span aria-hidden="true"></span>{paused === null ? (loadError ? 'Preview status unavailable' : 'Checking preview status…') :
        paused ? 'Previews paused' : 'Preview queue open'}</p>
      {paused === true && <p className="subtle">Queued previews wait. Previews already started can finish.</p>}
      {(error || loadError) && <p role="alert">{error || loadError}</p>}
    </div>
    {paused !== null && <button type="button" className="secondary" onClick={toggle} disabled={busy}>
      <Icon name={paused ? 'play' : 'pause'} /> {paused ? 'Resume previews' : 'Pause previews'}
    </button>}
  </section>;
}
