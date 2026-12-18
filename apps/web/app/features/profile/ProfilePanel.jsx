import { useEffect, useState } from 'react';
import { request, useAction, useWorkspaceLive } from '../../lib/client';
import Icon from '../../components/workspace-icon';
import { Feedback, FitScore } from '../../components/workspace-ui';
import AboutSection from './AboutSection';
import AutomationDefaultsSection from './AutomationDefaultsSection';
import JobSearchSection from './JobSearchSection';
import NetworkSection from './NetworkSection';

export default function ProfilePanel({ openPanel }) {
  const [details, setDetails] = useState(null);
  const [resume, setResume] = useState(null);
  const [prefs, setPrefs] = useState(null);
  const [completeness, setCompleteness] = useState(null);
  const [suggestions, setSuggestions] = useState(null);
  const [selectedRoles, setSelectedRoles] = useState([]);
  const [status, setStatus] = useState('');
  const [loadError, setLoadError] = useState('');
  const { busy, error, setError, act } = useAction();
  const { subscribe } = useWorkspaceLive();

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const [profileData, prefData, sugData] = await Promise.all([
          request('/api/profile/structured'),
          request('/api/preferences'),
          request('/api/profile/suggestions'),
        ]);
        if (!active) return;
        setDetails(profileData.details);
        setResume(profileData.resume);
        setCompleteness(profileData.completeness);
        setPrefs(prefData);
        setSuggestions(sugData);
        setSelectedRoles(sugData.suggested_roles || []);
        setLoadError('');
      } catch (failure) {
        if (active) setLoadError(failure.message);
      }
    }
    load();
    const unsubscribe = subscribe(['profile_revisions', 'profile_details', 'preferences'], load);
    return () => {
      active = false;
      unsubscribe();
    };
  }, [subscribe]);

  function saveStructured(nextDetails) {
    act(async () => {
      setStatus('');
      const res = await request('/api/profile/structured', 'PUT', nextDetails);
      setDetails(res.details);
      setCompleteness(res.completeness);
      setSuggestions(await request('/api/profile/suggestions'));
      setStatus(`Saved and re-scored ${res.evaluated} jobs against your profile.`);
    });
  }

  function savePreferences(nextPrefs) {
    act(async () => {
      setStatus('');
      const saved = await request('/api/preferences', 'PUT', nextPrefs);
      setPrefs(saved);
      let cursor = 0;
      let evaluated = 0;
      do {
        const page = await request('/api/matches/rebuild?after_id=' + cursor, 'POST');
        evaluated += page.evaluated;
        cursor = page.next_after_id;
      } while (cursor !== null);
      const profileData = await request('/api/profile/structured');
      setCompleteness(profileData.completeness);
      setStatus(`Preferences saved and ${evaluated} jobs re-scored.`);
    });
  }

  function uploadResume(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fileInput = form.elements.file;
    if (!fileInput?.files?.length) {
      setStatus('');
      setError('Select a PDF, DOCX, or TXT résumé file first.');
      fileInput?.focus();
      return;
    }
    const body = new FormData(form);
    act(async () => {
      setStatus('');
      const parsed = await request('/api/resumes', 'POST', body);
      setResume(parsed);
      form.reset();
      const applied = await request('/api/profile/apply-resume', 'POST', { resume_id: parsed.id });
      setDetails(applied.details);
      setCompleteness(applied.completeness);
      const nextSug = await request('/api/profile/suggestions');
      setSuggestions(nextSug);
      setSelectedRoles(nextSug.suggested_roles || []);
      const domainNote = applied.career_brain?.domain_label ? ` Radar tuned for ${applied.career_brain.domain_label}.` : '';
      const alignNote = applied.alignment?.needs_alignment ? ' Target role suggestions updated above — review or sync in 1 click.' : '';
      setStatus(
        `Parsed ${parsed.filename} (${parsed.char_count.toLocaleString()} chars), synced to profile, and re-scored ${applied.evaluated} jobs.${domainNote}${alignNote}`
      );
    });
  }

  function applyResume(resumeId) {
    act(async () => {
      setStatus('');
      const applied = await request('/api/profile/apply-resume', 'POST', { resume_id: resumeId });
      setDetails(applied.details);
      setCompleteness(applied.completeness);
      setSuggestions(await request('/api/profile/suggestions'));
      setStatus(`Applied résumé facts and re-scored ${applied.evaluated} jobs.`);
    });
  }

  function syncRoles() {
    act(async () => {
      setStatus('');
      const res = await request('/api/profile/sync-preferences', 'POST', { roles: selectedRoles });
      setPrefs(await request('/api/preferences'));
      setSuggestions(await request('/api/profile/suggestions'));
      setStatus(`Added ${selectedRoles.length} résumé roles and re-scored ${res.evaluated} jobs.`);
    });
  }

  function jumpTo(id) {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  const initials = details?.full_name
    ? details.full_name
        .split(/\s+/)
        .slice(0, 2)
        .map((p) => p[0])
        .join('')
        .toUpperCase()
    : 'JM';

  const subtitle = details
    ? [
        details.current_role_title,
        details.experience_years != null &&
          `${details.experience_years} yrs${details.experience_months ? ` ${details.experience_months} mos` : ''}`,
        prefs?.locations?.[0],
      ]
        .filter(Boolean)
        .join(' · ')
    : '';

  return (
    <>
      <Feedback error={loadError || error} status={status} />
      {!details && !loadError && <p role="status">Loading structured profile…</p>}

      {details && (
        <>
          <section className="card profile-hero-card" aria-label="Profile overview">
            <div className="profile-hero-left">
              <div className="profile-avatar" aria-hidden="true">
                {initials}
              </div>
              <div>
                <h2>{details.full_name || 'Your Career Profile'}</h2>
                <p className="subtle">{subtitle || 'Complete your identity, work history, and preferences below.'}</p>
                <div className="summary-tags">
                  <span className="mini-chip chip-positive">
                    {(details.skills || []).length} approved skills
                  </span>
                  {resume?.filename && <span className="mini-chip">Résumé: {resume.filename}</span>}
                  {completeness && (
                    <span className="mini-chip">
                      {completeness.completed} of {completeness.total} sections ready
                    </span>
                  )}
                </div>
              </div>
            </div>
            {completeness && (
              <div className="profile-hero-score">
                <FitScore value={completeness.score} />
                <span className="subtle">Completeness</span>
              </div>
            )}
          </section>

          {suggestions?.suggested_roles?.length > 0 && (
            <section className="card profile-strip" aria-label="Inferred roles from résumé">
              <div className="profile-strip-info">
                <strong>Sync inferred résumé roles to job matching</strong>
                <div className="pill-row">
                  {suggestions.suggested_roles.map((role) => (
                    <button
                      key={role}
                      type="button"
                      className="pill-toggle"
                      aria-pressed={selectedRoles.includes(role)}
                      onClick={() =>
                        setSelectedRoles(
                          selectedRoles.includes(role)
                            ? selectedRoles.filter((r) => r !== role)
                            : [...selectedRoles, role]
                        )
                      }
                    >
                      {role}
                    </button>
                  ))}
                </div>
              </div>
              <button type="button" disabled={busy || !selectedRoles.length} onClick={syncRoles}>
                Add roles &amp; rebuild matches
              </button>
            </section>
          )}

          <div className="profile-shell">
            <aside className="profile-rail" aria-label="Profile sections">
              <nav className="profile-rail-nav">
                <button type="button" className="quiet" onClick={() => jumpTo('profile-about')}>
                  About you
                </button>
                <button type="button" className="quiet" onClick={() => jumpTo('profile-search')}>
                  Job search
                </button>
                <button type="button" className="quiet" onClick={() => jumpTo('profile-network')}>
                  Network &amp; routing
                </button>
                <button type="button" className="quiet" onClick={() => jumpTo('profile-controls')}>
                  Defaults &amp; controls
                </button>
              </nav>

              {completeness && (
                <details className="card profile-checklist">
                  <summary>
                    Readiness checklist ({completeness.completed}/{completeness.total})
                  </summary>
                  <ul>
                    {completeness.items.map((item) => (
                      <li key={item.id} className={item.complete ? 'ready-yes' : 'ready-no'}>
                        <span>{item.complete ? '✓' : '○'}</span> {item.label}
                      </li>
                    ))}
                  </ul>
                </details>
              )}

              <button type="button" className="secondary" onClick={() => openPanel('Matches')}>
                View matched jobs <Icon name="arrow" />
              </button>
            </aside>

            <div className="profile-sections">
              <AboutSection
                details={details}
                setDetails={setDetails}
                onSave={saveStructured}
                busy={busy}
              />
              <JobSearchSection
                prefs={prefs}
                setPrefs={setPrefs}
                resume={resume}
                onUploadResume={uploadResume}
                onApplyResume={applyResume}
                onSavePreferences={savePreferences}
                busy={busy}
              />
              <NetworkSection />
              <AutomationDefaultsSection
                prefs={prefs}
                setPrefs={setPrefs}
                onSavePreferences={savePreferences}
                busy={busy}
                openPanel={openPanel}
              />
            </div>
          </div>
        </>
      )}
    </>
  );
}
