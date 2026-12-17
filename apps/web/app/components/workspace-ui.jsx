import { useEffect, useState } from 'react';
import Icon from './workspace-icon';
import { label } from '../lib/client';

export function PanelBar({ title, description, children }) {
  return (
    <header className="panel-bar">
      <div>
        <h2>{title}</h2>
        {description && <p>{description}</p>}
      </div>
      {children && <div className="panel-actions">{children}</div>}
    </header>
  );
}

export function Badge({ value }) {
  return (
    <span className="state" data-state={String(value).toLowerCase()}>
      {label(value)}
    </span>
  );
}

export function Feedback({ error, status }) {
  return (
    <>
      {error && <p role="alert">{error}</p>}
      {status && (
        <p className="status-banner" role="status">
          {status}
        </p>
      )}
    </>
  );
}

export function EmptyState({ icon, title, children }) {
  return (
    <div className="empty-state">
      <div className="relative mb-2 h-28 w-48 overflow-hidden rounded-xl border border-[var(--jm-border)] bg-[#090b0f] shadow-sm">
        <img
          src="/workspace/images/copilot-constellation.jpg"
          alt=""
          className="studio-art opacity-85"
        />
        <span className="empty-icon absolute bottom-2 right-2 h-8 w-8 rounded-lg bg-[#090b0f]/85 text-emerald-400 backdrop-blur-xs">
          <Icon name={icon} />
        </span>
      </div>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}

export function SearchField({ label: name, value, onChange }) {
  return (
    <label className="search-field">
      <span className="sr-only">{name}</span>
      <Icon name="matches" />
      <input
        className="search-input"
        type="search"
        placeholder={name}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

export function CompanyMark({ company }) {
  return (
    <span className="company-mark" aria-hidden="true">
      {company?.trim().slice(0, 2).toUpperCase() || '–'}
    </span>
  );
}

const WORKPLACE_NAMES = { remote: 'Remote', hybrid: 'Hybrid', onsite: 'On-site' };

export function listingLocation({ locations = [], workplace }) {
  const mode = WORKPLACE_NAMES[workplace];
  const places = locations.filter((place) => place.toLowerCase() !== workplace);
  return [...(places.length ? places : ['Location unspecified']), mode].filter(Boolean).join(' · ');
}

export function FitScore({ value, compact = false }) {
  if (value == null) return <span className="score-unavailable">Unscored</span>;
  const score = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div
      className="score-ring"
      data-compact={compact}
      role="meter"
      aria-label="Match score"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={score}
      aria-valuetext={score + ' percent'}
    >
      <svg viewBox="0 0 48 48" aria-hidden="true">
        <circle className="score-track" cx="24" cy="24" r="20" />
        <circle className="score-fill" cx="24" cy="24" r="20" pathLength="100" strokeDasharray={score + ' 100'} />
      </svg>
      <span aria-hidden="true">{score}%</span>
    </div>
  );
}

export function FieldGroup({ title, children }) {
  return (
    <fieldset className="field-group">
      <legend>{title}</legend>
      {children}
    </fieldset>
  );
}

const THEMES = ['auto', 'light', 'dark'];
const THEME_LABELS = { auto: 'Auto theme', light: 'Light theme', dark: 'Dark theme' };
const THEME_ICONS = { auto: 'theme', light: 'sun', dark: 'moon' };

export function ThemeToggle() {
  const [theme, setTheme] = useState('auto');

  useEffect(() => {
    try {
      const saved = localStorage.getItem('jobmate-theme') || 'auto';
      const valid = THEMES.includes(saved) ? saved : 'auto';
      setTheme(valid);
      if (valid === 'auto') delete document.documentElement.dataset.theme;
      else document.documentElement.dataset.theme = valid;
    } catch {}
  }, []);

  function cycle() {
    const next = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
    setTheme(next);
    if (next === 'auto') delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem('jobmate-theme', next);
    } catch {}
  }

  return (
    <button
      type="button"
      className="secondary"
      onClick={cycle}
      title="Switch color theme (Auto / Light / Dark)"
      aria-label={`Color theme: ${THEME_LABELS[theme]}. Click to switch.`}
    >
      <Icon name={THEME_ICONS[theme]} />
      <span>{THEME_LABELS[theme]}</span>
    </button>
  );
}
