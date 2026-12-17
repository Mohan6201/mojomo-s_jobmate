import { useEffect, useRef, useState } from 'react';
import { Briefcase } from 'lucide-react';
import { request } from '../../lib/client';

export default function RoleEditor({ initial }) {
  const [roles, setRoles] = useState(initial);
  const [draft, setDraft] = useState('');
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState('');
  const boxRef = useRef(null);

  const combined = [
    ...new Map(
      [...roles, ...draft.split(/[,\n]/)]
        .map((value) => value.trim())
        .filter(Boolean)
        .map((value) => [value.toLowerCase(), value])
    ).values(),
  ];

  useEffect(() => {
    function onOutside(e) {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    }
    document.addEventListener('mousedown', onOutside);
    return () => document.removeEventListener('mousedown', onOutside);
  }, []);

  useEffect(() => {
    if (!open) return;
    let active = true;
    const timer = setTimeout(async () => {
      try {
        const res = await request('/api/roles/suggest?q=' + encodeURIComponent(draft.trim()));
        if (active) setSuggestions(res?.suggestions || []);
      } catch {}
    }, 160);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [draft, open]);

  function add(explicit = null) {
    const nextList = explicit
      ? [...new Map([...roles, explicit.trim()].filter(Boolean).map((v) => [v.toLowerCase(), v])).values()]
      : combined;
    if (nextList.length > 25) {
      setError('Choose up to 25 target roles.');
      return;
    }
    setRoles(nextList);
    setDraft('');
    setError('');
    setOpen(false);
  }

  return (
    <div ref={boxRef} className="relative">
      <label>
        Target roles
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Briefcase className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--jm-muted)]" />
            <input
              value={draft}
              maxLength={160}
              placeholder="Search or add any role (e.g. Site Reliability Engineer)…"
              className="pl-9"
              onFocus={() => setOpen(true)}
              onChange={(event) => {
                setDraft(event.target.value);
                setOpen(true);
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault();
                  add();
                } else if (event.key === 'Escape') {
                  setOpen(false);
                }
              }}
            />
          </div>
          {draft.trim() && (
            <button type="button" className="secondary" onClick={() => add()}>
              Add role
            </button>
          )}
        </div>
      </label>

      {open && suggestions.length > 0 && (
        <div
          role="listbox"
          className="absolute z-30 mt-1 max-h-56 w-full overflow-y-auto rounded-xl border border-[var(--jm-border-strong)] bg-[var(--jm-surface)] p-1.5 shadow-xl"
        >
          {suggestions.map((item) => (
            <button
              key={item.label}
              type="button"
              onClick={() => add(item.label)}
              className="flex w-full items-center justify-between rounded-lg px-3 py-1.5 text-left text-xs text-[var(--jm-text)] hover:bg-[var(--jm-elevated)]"
            >
              <span>{item.label}</span>
              <span className="text-[10px] uppercase text-[var(--jm-muted)]">
                {item.source === 'jobs' ? 'Active job title' : 'Standard role'}
              </span>
            </button>
          ))}
        </div>
      )}

      <input type="hidden" name="target_roles" value={combined.join('\n')} />
      {error && <p role="alert">{error}</p>}
      <ul className="selection-chips" aria-label="Target roles">
        {roles.map((role) => (
          <li key={role}>
            {role}
            <button
              type="button"
              className="quiet"
              aria-label={'Remove ' + role}
              onClick={() => setRoles(roles.filter((item) => item !== role))}
            >
              ×
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
