import { useEffect, useRef, useState } from 'react';
import { Globe, MapPin, Plus } from 'lucide-react';
import { request } from '../../lib/client';

export default function LocationPicker({ values, onChange }) {
  const [query, setQuery] = useState('');
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [notice, setNotice] = useState('');
  const boxRef = useRef(null);
  const full = values.length >= 25;

  useEffect(() => {
    function onOutside(e) {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    }
    document.addEventListener('mousedown', onOutside);
    return () => document.removeEventListener('mousedown', onOutside);
  }, []);

  useEffect(() => {
    if (!open && !query.trim()) return;
    let active = true;
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const res = await request('/api/locations/suggest?q=' + encodeURIComponent(query.trim()));
        if (active) {
          setSuggestions(res?.suggestions || []);
          setActiveIndex(-1);
        }
      } catch {
        if (active) setSuggestions([]);
      } finally {
        if (active) setLoading(false);
      }
    }, 180);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [query, open]);

  function add(value) {
    const clean = (value || '').trim();
    if (!clean || full) return;
    if (values.some((item) => item.toLowerCase() === clean.toLowerCase())) {
      setNotice('This location is already selected.');
      return;
    }
    onChange([...values, clean]);
    setQuery('');
    setNotice('');
    setOpen(false);
    setActiveIndex(-1);
  }

  function handleKeyDown(event) {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((prev) => Math.min(suggestions.length - 1, prev + 1));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveIndex((prev) => Math.max(-1, prev - 1));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (activeIndex >= 0 && suggestions[activeIndex]) {
        add(suggestions[activeIndex].label);
      } else if (query.trim()) {
        add(query.trim());
      }
    } else if (event.key === 'Escape') {
      setOpen(false);
    }
  }

  return (
    <div className="location-picker" ref={boxRef}>
      <div className="relative">
        <label>
          Preferred locations (type any city, state, country, or &ldquo;Remote&rdquo;)
          <div className="flex gap-2">
            <div className="relative flex-1">
              <MapPin className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--jm-muted)]" />
              <input
                type="text"
                role="combobox"
                aria-expanded={open}
                aria-autocomplete="list"
                disabled={full}
                maxLength={160}
                value={query}
                onFocus={() => setOpen(true)}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setOpen(true);
                  setNotice('');
                }}
                onKeyDown={handleKeyDown}
                placeholder="Type any location (e.g. Chennai, Amsterdam, Austin, Remote)…"
                className="pl-9"
              />
            </div>
            <button
              type="button"
              className="secondary"
              disabled={!query.trim() || full}
              onClick={() => add(query)}
            >
              <Plus className="h-4 w-4" /> Add
            </button>
          </div>
        </label>

        {open && !full && (
          <div
            role="listbox"
            className="absolute z-30 mt-1.5 max-h-60 w-full overflow-y-auto rounded-xl border border-[var(--jm-border-strong)] bg-[var(--jm-surface)] p-1.5 shadow-xl"
          >
            {loading && (
              <p className="px-3 py-2 text-xs text-[var(--jm-muted)]">Searching global locations…</p>
            )}
            {!loading && suggestions.length === 0 && query.trim() && (
              <button
                type="button"
                onClick={() => add(query)}
                className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs hover:bg-[var(--jm-elevated)]"
              >
                <span>Add &ldquo;{query.trim()}&rdquo;</span>
                <span className="text-[11px] text-[var(--jm-muted)]">Custom</span>
              </button>
            )}
            {!loading &&
              suggestions.map((item, idx) => (
                <button
                  key={item.label}
                  type="button"
                  role="option"
                  aria-selected={idx === activeIndex}
                  onClick={() => add(item.label)}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs transition-colors ${
                    idx === activeIndex
                      ? 'bg-[var(--jm-accent)] text-[var(--jm-accent-ink)]'
                      : 'text-[var(--jm-text)] hover:bg-[var(--jm-elevated)]'
                  }`}
                >
                  <span className="flex items-center gap-2 font-medium">
                    <Globe className="h-3.5 w-3.5 opacity-70" />
                    {item.label}
                  </span>
                  <span className="text-[10px] uppercase tracking-wider opacity-70">
                    {item.source === 'live_geo' ? 'Global' : item.source === 'jobs' ? 'Live jobs' : 'Hub'}
                  </span>
                </button>
              ))}
          </div>
        )}
      </div>

      {(full || notice) && (
        <p className="subtle" role="status">
          {full ? 'You can select up to 25 locations.' : notice}
        </p>
      )}
      {!!values.length && (
        <ul className="selection-chips" aria-label="Selected locations">
          {values.map((name, index) => (
            <li key={index}>
              {name}
              <button
                type="button"
                className="quiet"
                aria-label={'Remove ' + name}
                onClick={() => {
                  setNotice('');
                  onChange(values.filter((_, itemIndex) => itemIndex !== index));
                }}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
