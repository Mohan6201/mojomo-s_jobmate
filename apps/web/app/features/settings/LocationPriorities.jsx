import { useState } from 'react';
import { request } from '../../lib/client';

export default function LocationPriorities({ values, places, onChange, onApplyPreset }) {
  const [place, setPlace] = useState('');
  const [mode, setMode] = useState('remote');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  function reorder(index, delta) {
    const ordered = [...values];
    [ordered[index], ordered[index + delta]] = [ordered[index + delta], ordered[index]];
    onChange(ordered);
  }

  async function preview(event) {
    const fields = new FormData(event.currentTarget.form);
    const roles = fields.get('target_roles').split('\n').filter(Boolean);
    setLoading(true);
    setError('');
    setResult(null);
    try {
      const data = await request('/api/preferences/location-preview', 'POST', {
        target_roles: roles,
        location_priorities: values,
      });
      setResult({ groups: data.groups, values, roles });
    } catch (failure) {
      setError(failure.message);
    } finally {
      setLoading(false);
    }
  }

  const choices = [...new Set([...places, 'Remote', ...values.map((pair) => pair.location)])];

  return (
    <fieldset className="field-group">
      <legend>Location priorities</legend>
      <p className="subtle">
        Rank a location together with its work mode. Ranked pairs take precedence over the broader location and mode filters.
      </p>
      {!!values.length && (
        <ol className="priority-list">
          {values.map(({ location, mode: workMode }, i) => (
            <li key={location + ':' + workMode}>
              <strong>
                {location} · {workMode}
              </strong>
              <div className="toolbar">
                <button
                  type="button"
                  className="secondary"
                  aria-label={'Move ' + location + ' ' + workMode + ' up'}
                  disabled={!i}
                  onClick={() => reorder(i, -1)}
                >
                  ↑
                </button>
                <button
                  type="button"
                  className="secondary"
                  aria-label={'Move ' + location + ' ' + workMode + ' down'}
                  disabled={i === values.length - 1}
                  onClick={() => reorder(i, 1)}
                >
                  ↓
                </button>
                <button
                  type="button"
                  className="quiet"
                  onClick={() => onChange(values.filter((_, j) => i !== j))}
                >
                  Remove
                </button>
              </div>
            </li>
          ))}
        </ol>
      )}
      <div className="form-pair">
        <label>
          Location to rank
          <select value={place} onChange={(e) => setPlace(e.target.value)}>
            <option value="">Choose a preferred location</option>
            {choices.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          Work mode to rank
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            {['remote', 'hybrid', 'onsite'].map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="toolbar">
        <button
          type="button"
          className="secondary"
          disabled={
            !choices.includes(place) ||
            values.length >= 25 ||
            values.some((pair) => pair.location === place && pair.mode === mode)
          }
          onClick={() => onChange([...values, { location: place, mode }])}
        >
          Add priority
        </button>
        <button
          type="button"
          className="secondary"
          disabled={!values.length || loading}
          onClick={preview}
        >
          {loading ? 'Checking listings…' : 'Preview matching locations'}
        </button>
        {onApplyPreset && (
          <button type="button" className="secondary" onClick={onApplyPreset}>
            Preset: Chennai Hybrid &gt; Onsite &gt; BLR Hybrid &gt; Remote
          </button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {result?.values === values && (
        <section aria-label="Location preview">
          <p>{result.roles.join(', ') || 'All roles'} · last preview</p>
          {result.groups.map((group) => (
            <div key={group.priority}>
              <strong>
                {values[group.priority - 1].location} · {values[group.priority - 1].mode} ({group.count})
              </strong>
              {group.examples.map((title, i) => (
                <p key={i}>{title}</p>
              ))}
            </div>
          ))}
        </section>
      )}
    </fieldset>
  );
}
