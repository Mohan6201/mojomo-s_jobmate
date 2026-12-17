import { useEffect, useRef, useState } from 'react';
import { request, useAction, useLiveResource } from '../../lib/client';
import { Feedback } from '../../components/workspace-ui';
import LocationPicker from '../settings/LocationPicker';
import LocationPriorities from '../settings/LocationPriorities';
import ProfileCard from './ProfileCard';

const ROLE_PRESETS = [
  'AWS DevOps Engineer',
  'DevOps Engineer',
  'Cloud Engineer',
  'Site Reliability Engineer',
  'Platform Engineer',
  'Infrastructure Engineer',
  'Software Engineer',
  'Backend Engineer',
  'Full Stack Engineer',
  'Data Engineer',
  'Security Engineer',
  'Product Manager',
  'Data Analyst',
  'Data Scientist',
  'Solutions Architect',
];

const STAGES = ['Seed', 'Series A', 'Series B/C', 'Series D+ / Unicorn', 'MNC / Big Tech', 'Any stage'];
const EMP_TYPES = [
  ['full_time', 'Full-time'],
  ['part_time', 'Part-time'],
  ['internship', 'Internship'],
];

export default function JobSearchSection({
  prefs,
  setPrefs,
  resume,
  onUploadResume,
  onApplyResume,
  onSavePreferences,
  busy,
}) {
  const [customRole, setCustomRole] = useState('');
  const [roleSuggestions, setRoleSuggestions] = useState([]);
  const [roleMenuOpen, setRoleMenuOpen] = useState(false);
  const roleBoxRef = useRef(null);
  const [blockedInput, setBlockedInput] = useState('');

  useEffect(() => {
    function handleOutside(e) {
      if (roleBoxRef.current && !roleBoxRef.current.contains(e.target)) setRoleMenuOpen(false);
    }
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, []);

  useEffect(() => {
    if (!roleMenuOpen) return;
    let active = true;
    const timer = setTimeout(async () => {
      try {
        const res = await request('/api/roles/suggest?q=' + encodeURIComponent(customRole.trim()));
        if (active) setRoleSuggestions(res?.suggestions || []);
      } catch {}
    }, 150);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [customRole, roleMenuOpen]);
  const [showText, setShowText] = useState(false);
  const [docTitle, setDocTitle] = useState('');
  const [docKind, setDocKind] = useState('resume');
  const [docContent, setDocContent] = useState('');
  const [docStatus, setDocStatus] = useState('');
  const { busy: docBusy, error: docError, act: docAct } = useAction();

  const docs = useLiveResource('/api/documents', {
    key: 'documents',
    scopes: ['saved_documents'],
    fallbackInterval: 0,
  });

  if (!prefs) return null;

  function toggleList(key, value) {
    const current = prefs[key] || [];
    const exists = current.some((v) => v.toLowerCase() === value.toLowerCase());
    setPrefs({
      ...prefs,
      [key]: exists ? current.filter((v) => v.toLowerCase() !== value.toLowerCase()) : [...current, value],
    });
  }

  function addCustomRole() {
    const val = customRole.trim();
    if (!val) return;
    if (!(prefs.target_roles || []).some((r) => r.toLowerCase() === val.toLowerCase())) {
      setPrefs({ ...prefs, target_roles: [...(prefs.target_roles || []), val] });
    }
    setCustomRole('');
  }

  function addBlocked() {
    const val = blockedInput.trim();
    if (!val) return;
    if (!(prefs.blocked_employers || []).some((c) => c.toLowerCase() === val.toLowerCase())) {
      setPrefs({ ...prefs, blocked_employers: [...(prefs.blocked_employers || []), val] });
    }
    setBlockedInput('');
  }

  function updateAuthDetail(country, field, value) {
    const current = prefs.work_authorization_details || [
      { country: 'IN', authorized: 'yes', sponsorship_now: 'no', sponsorship_later: 'no' },
      { country: 'US', authorized: 'not_sure', sponsorship_now: 'yes', sponsorship_later: 'yes' },
    ];
    const has = current.some((d) => d.country === country);
    const next = has
      ? current.map((d) => (d.country === country ? { ...d, [field]: value } : d))
      : [...current, { country, authorized: 'not_sure', sponsorship_now: 'not_sure', sponsorship_later: 'not_sure', [field]: value }];
    setPrefs({ ...prefs, work_authorization_details: next });
  }

  function authValue(country, field) {
    const entry = (prefs.work_authorization_details || []).find((d) => d.country === country);
    if (entry) return entry[field];
    const legacy = (prefs.work_authorization || []).find((d) => d.country === country)?.status;
    if (field === 'authorized') return legacy === 'authorized' ? 'yes' : 'not_sure';
    if (field === 'sponsorship_now') return legacy === 'requires_sponsorship' ? 'yes' : legacy === 'authorized' ? 'no' : 'not_sure';
    return 'not_sure';
  }

  function saveDoc(event) {
    event.preventDefault();
    docAct(async () => {
      setDocStatus('');
      await request('/api/documents', 'POST', {
        kind: docKind,
        title: docTitle.trim(),
        content: docContent.trim(),
      });
      setDocTitle('');
      setDocContent('');
      setDocStatus('Document saved to your library.');
      await docs.refresh();
    });
  }

  const allRoleChoices = [...new Set([...ROLE_PRESETS, ...(prefs.target_roles || [])])];

  return (
    <section id="profile-search" className="profile-section-group" aria-label="Job search">
      <h2 className="section-eyebrow">Job search</h2>

      <ProfileCard
        title="Location & work modes"
        summary={`${(prefs.locations || []).join(', ') || 'No locations'} · modes: ${(prefs.work_modes || []).join(', ') || 'any'}`}
      >
        <div className="stack-md">
          <div>
            <strong>How do you want to work?</strong>
            <div className="option-card-grid">
              {[
                ['remote', 'Remote', 'Jobs from anywhere'],
                ['onsite', 'On-site', 'In a specific city'],
                ['hybrid', 'Hybrid', 'Few days in office'],
              ].map(([mode, label, hint]) => {
                const active = (prefs.work_modes || []).includes(mode);
                return (
                  <button
                    key={mode}
                    type="button"
                    className="option-card"
                    aria-pressed={active}
                    onClick={() => toggleList('work_modes', mode)}
                  >
                    <strong>{label}</strong>
                    <span className="subtle">{hint}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <LocationPicker
            values={prefs.locations || []}
            onChange={(locations) => setPrefs({ ...prefs, locations })}
          />

          <LocationPriorities
            values={prefs.location_priorities || []}
            places={prefs.locations || []}
            onChange={(location_priorities) => setPrefs({ ...prefs, location_priorities })}
          />

          <div className="form-pair">
            <div>
              <strong>Open to relocating?</strong>
              <div className="segmented" role="group" aria-label="Open to relocating">
                <button
                  type="button"
                  aria-pressed={prefs.open_to_relocate === true}
                  onClick={() => setPrefs({ ...prefs, open_to_relocate: true })}
                >
                  Yes, I’ll relocate
                </button>
                <button
                  type="button"
                  aria-pressed={prefs.open_to_relocate === false}
                  onClick={() => setPrefs({ ...prefs, open_to_relocate: false })}
                >
                  No, location-bound
                </button>
              </div>
            </div>
            <label>
              Nationality / Passport
              <input
                maxLength={120}
                value={prefs.nationality || ''}
                onChange={(e) => setPrefs({ ...prefs, nationality: e.target.value })}
                placeholder="India"
              />
            </label>
          </div>

          <div>
            <strong>Companies never to apply to</strong>
            <p className="subtle">Your current employer and blocked companies are always skipped.</p>
            <div className="inline-add-row">
              <input
                maxLength={160}
                value={blockedInput}
                onChange={(e) => setBlockedInput(e.target.value)}
                placeholder="Company name"
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    addBlocked();
                  }
                }}
              />
              <button type="button" className="secondary" onClick={addBlocked}>
                Add
              </button>
            </div>
            {!!prefs.blocked_employers?.length && (
              <ul className="selection-chips">
                {prefs.blocked_employers.map((company) => (
                  <li key={company}>
                    {company}
                    <button
                      type="button"
                      className="quiet"
                      aria-label={`Allow ${company}`}
                      onClick={() =>
                        setPrefs({
                          ...prefs,
                          blocked_employers: prefs.blocked_employers.filter((c) => c !== company),
                        })
                      }
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="two-col">
            {[
              ['IN', 'India'],
              ['US', 'United States'],
            ].map(([code, country]) => (
              <fieldset className="inline-panel" key={code}>
                <legend>{country} work authorization</legend>
                <label>
                  Authorized to work
                  <select
                    value={authValue(code, 'authorized')}
                    onChange={(e) => updateAuthDetail(code, 'authorized', e.target.value)}
                  >
                    <option value="not_sure">Not sure (ask me)</option>
                    <option value="yes">Yes</option>
                    <option value="no">No</option>
                  </select>
                </label>
                <label>
                  Need sponsorship now
                  <select
                    value={authValue(code, 'sponsorship_now')}
                    onChange={(e) => updateAuthDetail(code, 'sponsorship_now', e.target.value)}
                  >
                    <option value="not_sure">Not sure</option>
                    <option value="yes">Yes</option>
                    <option value="no">No</option>
                  </select>
                </label>
                <label>
                  Need sponsorship later
                  <select
                    value={authValue(code, 'sponsorship_later')}
                    onChange={(e) => updateAuthDetail(code, 'sponsorship_later', e.target.value)}
                  >
                    <option value="not_sure">Not sure</option>
                    <option value="yes">Yes</option>
                    <option value="no">No</option>
                  </select>
                </label>
              </fieldset>
            ))}
          </div>

          <div className="save-row">
            <button type="button" disabled={busy} onClick={() => onSavePreferences(prefs)}>
              Save location &amp; eligibility
            </button>
          </div>
        </div>
      </ProfileCard>

      <ProfileCard
        title="Targeting & compensation"
        summary={`${(prefs.target_roles || []).length} target roles · ${(prefs.locations || []).length} locations`}
      >
        <div className="stack-md">
          <div>
            <strong>What kind of roles?</strong>
            <div className="pill-row">
              {EMP_TYPES.map(([key, title]) => (
                <button
                  key={key}
                  type="button"
                  className="pill-toggle"
                  aria-pressed={(prefs.employment_types || []).includes(key)}
                  onClick={() => toggleList('employment_types', key)}
                >
                  {title}
                </button>
              ))}
            </div>
          </div>

          <div>
            <strong>Target roles</strong>
            <div className="pill-row">
              {allRoleChoices.map((role) => (
                <button
                  key={role}
                  type="button"
                  className="pill-toggle"
                  aria-pressed={(prefs.target_roles || []).some(
                    (r) => r.toLowerCase() === role.toLowerCase()
                  )}
                  onClick={() => toggleList('target_roles', role)}
                >
                  {role}
                </button>
              ))}
            </div>
            <div className="inline-add-row combobox-anchor" ref={roleBoxRef}>
              <input
                maxLength={160}
                role="combobox"
                aria-autocomplete="list"
                aria-expanded={roleMenuOpen}
                aria-label="Search or add any target role"
                value={customRole}
                onFocus={() => setRoleMenuOpen(true)}
                onChange={(e) => {
                  setCustomRole(e.target.value);
                  setRoleMenuOpen(true);
                }}
                placeholder="Search or type any role (e.g. SRE, Platform Engineer)…"
                onKeyDown={(e) => {
                  if (e.key === 'Escape') {
                    setRoleMenuOpen(false);
                  } else if (e.key === 'Enter') {
                    e.preventDefault();
                    addCustomRole();
                  }
                }}
              />
              <button type="button" className="secondary" onClick={addCustomRole}>
                Add role
              </button>
              {roleMenuOpen && (
                <ul className="combobox-dropdown" role="listbox" aria-label="Role suggestions">
                  {roleSuggestions.length === 0 ? (
                    <li className="combobox-empty subtle">Press Add role to use &ldquo;{customRole.trim() || 'custom role'}&rdquo;</li>
                  ) : (
                    roleSuggestions.map((item) => (
                      <li key={item.label} role="option">
                        <button
                          type="button"
                          className="combobox-option"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            if (!(prefs.target_roles || []).some((r) => r.toLowerCase() === item.label.toLowerCase())) {
                              setPrefs({ ...prefs, target_roles: [...(prefs.target_roles || []), item.label] });
                            }
                            setCustomRole('');
                            setRoleMenuOpen(false);
                          }}
                        >
                          <span>{item.label}</span>
                          <small className="subtle">
                            {item.source === 'jobs' ? 'Active jobs' : item.source === 'history' ? 'Saved' : 'Catalog'}
                          </small>
                        </button>
                      </li>
                    ))
                  )}
                </ul>
              )}
            </div>
          </div>

          <div className="form-pair">
            <div>
              <strong>Target company stages</strong>
              <div className="pill-row">
                {STAGES.map((stage) => (
                  <button
                    key={stage}
                    type="button"
                    className="pill-toggle"
                    aria-pressed={(prefs.target_stages || []).includes(stage)}
                    onClick={() => toggleList('target_stages', stage)}
                  >
                    {stage}
                  </button>
                ))}
              </div>
            </div>
            <label>
              Timeline
              <select
                value={prefs.timeline || ''}
                onChange={(e) => setPrefs({ ...prefs, timeline: e.target.value })}
              >
                <option value="">Unspecified</option>
                <option value="immediate">Immediate</option>
                <option value="1_month">Within 1 month</option>
                <option value="3_months">Within 3 months</option>
                <option value="6_months">Within 6 months</option>
              </select>
            </label>
          </div>

          <div className="two-col">
            <fieldset className="inline-panel">
              <legend>Current salary</legend>
              <label>
                Amount (full value)
                <input
                  type="number"
                  min="1"
                  max="100000000"
                  value={prefs.current_salary?.amount ?? ''}
                  onChange={(e) =>
                    setPrefs({
                      ...prefs,
                      current_salary:
                        e.target.value === ''
                          ? null
                          : {
                              amount: Number(e.target.value),
                              currency: prefs.current_salary?.currency || 'INR',
                              period: prefs.current_salary?.period || 'year',
                              confirmed: false,
                            },
                    })
                  }
                />
              </label>
              <div className="form-pair">
                <label>
                  Currency
                  <select
                    value={prefs.current_salary?.currency || 'INR'}
                    onChange={(e) =>
                      prefs.current_salary &&
                      setPrefs({
                        ...prefs,
                        current_salary: { ...prefs.current_salary, currency: e.target.value },
                      })
                    }
                  >
                    {['INR', 'USD', 'EUR', 'GBP', 'CAD', 'AUD', 'SGD', 'AED'].map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Period
                  <select
                    value={prefs.current_salary?.period || 'year'}
                    onChange={(e) =>
                      prefs.current_salary &&
                      setPrefs({
                        ...prefs,
                        current_salary: { ...prefs.current_salary, period: e.target.value },
                      })
                    }
                  >
                    <option value="year">Per year</option>
                    <option value="month">Per month</option>
                    <option value="hour">Per hour</option>
                  </select>
                </label>
              </div>
            </fieldset>

            <fieldset className="inline-panel">
              <legend>Expected salary</legend>
              <label>
                Amount (full value, e.g. 1400000)
                <input
                  type="number"
                  min="1"
                  max="100000000"
                  value={prefs.expected_salary?.amount ?? prefs.minimum_salary?.annual_amount ?? ''}
                  onChange={(e) =>
                    setPrefs({
                      ...prefs,
                      expected_salary:
                        e.target.value === ''
                          ? null
                          : {
                              amount: Number(e.target.value),
                              currency: prefs.expected_salary?.currency || prefs.minimum_salary?.currency || 'INR',
                              period: prefs.expected_salary?.period || 'year',
                              confirmed: false,
                            },
                    })
                  }
                />
              </label>
              <div className="form-pair">
                <label>
                  Currency
                  <select
                    value={prefs.expected_salary?.currency || prefs.minimum_salary?.currency || 'INR'}
                    onChange={(e) => {
                      const base = prefs.expected_salary || {
                        amount: prefs.minimum_salary?.annual_amount || 1400000,
                        period: 'year',
                        confirmed: false,
                      };
                      setPrefs({ ...prefs, expected_salary: { ...base, currency: e.target.value, confirmed: false } });
                    }}
                  >
                    {['INR', 'USD', 'EUR', 'GBP', 'CAD', 'AUD', 'SGD', 'AED'].map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Period
                  <select
                    value={prefs.expected_salary?.period || 'year'}
                    onChange={(e) => {
                      const base = prefs.expected_salary || {
                        amount: prefs.minimum_salary?.annual_amount || 1400000,
                        currency: 'INR',
                        confirmed: false,
                      };
                      setPrefs({ ...prefs, expected_salary: { ...base, period: e.target.value, confirmed: false } });
                    }}
                  >
                    <option value="year">Per year</option>
                    <option value="month">Per month</option>
                    <option value="hour">Per hour</option>
                  </select>
                </label>
              </div>
              <p className="subtle">Enter full amount (not LPA/thousands) and confirm to apply to scoring.</p>
              <button
                type="button"
                className="secondary"
                disabled={busy || !(prefs.expected_salary?.amount || prefs.minimum_salary?.annual_amount)}
                onClick={() => {
                  const base = prefs.expected_salary || {
                    amount: prefs.minimum_salary?.annual_amount,
                    currency: prefs.minimum_salary?.currency || 'INR',
                    period: 'year',
                  };
                  const next = { ...prefs, expected_salary: { ...base, confirmed: true } };
                  setPrefs(next);
                  onSavePreferences(next);
                }}
              >
                {prefs.expected_salary?.confirmed ? 'Salary confirmed ✓' : 'Confirm expected salary'}
              </button>
            </fieldset>
          </div>

          <div className="save-row">
            <button type="button" disabled={busy} onClick={() => onSavePreferences(prefs)}>
              Save targeting &amp; salary
            </button>
          </div>
        </div>
      </ProfileCard>

      <ProfileCard
        title="Resume"
        summary={
          resume
            ? `${resume.filename}${resume.char_count ? ` · ${resume.char_count.toLocaleString()} characters` : ''}`
            : 'Upload PDF, DOCX, or TXT'
        }
        defaultOpen
      >
        <div className="stack-md">
          <form onSubmit={onUploadResume} noValidate>
            <div className="form-pair">
              <label>
                {resume ? 'Replace résumé file' : 'Upload résumé file'}
                <input type="file" name="file" accept=".pdf,.docx,.txt" />
              </label>
              <div className="toolbar">
                <button type="submit" disabled={busy}>
                  {resume ? 'Replace & parse' : 'Upload & parse'}
                </button>
                {resume && (
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() => onApplyResume(resume.id)}
                  >
                    Apply parsed résumé to profile
                  </button>
                )}
              </div>
            </div>
          </form>

          {resume && (
            <div className="inline-panel">
              <div className="repeat-card-head">
                <strong>
                  {resume.filename}
                  {resume.char_count ? ` · ${resume.char_count.toLocaleString()} characters extracted` : ''}
                </strong>
                <button type="button" className="quiet" onClick={() => setShowText(!showText)}>
                  {showText ? 'Hide extracted text' : 'Show extracted text (what scoring reads)'}
                </button>
              </div>
              {showText && (
                <pre className="extracted-preview">
                  {resume.extracted_text ||
                    'Re-upload your résumé once to store and inspect the full extracted text preview.'}
                </pre>
              )}
            </div>
          )}
        </div>
      </ProfileCard>

      <ProfileCard
        title="Previously saved resumes & cover letters"
        summary={`${(docs.items || []).length} saved`}
      >
        <Feedback error={docError || docs.loadError} status={docStatus} />
        {!!docs.items?.length && (
          <ul className="record-list">
            {docs.items.map((doc) => (
              <li key={doc.id} className="record-row">
                <div>
                  <strong>{doc.title}</strong>{' '}
                  <span className="mini-chip">{doc.kind === 'resume' ? 'Résumé' : 'Cover letter'}</span>{' '}
                  {doc.is_default && <span className="mini-chip chip-positive">Default</span>}
                  <p className="subtle">
                    {[doc.target_role, doc.company, `${doc.content.length.toLocaleString()} chars`]
                      .filter(Boolean)
                      .join(' · ')}
                  </p>
                </div>
                <div className="toolbar">
                  {!doc.is_default && (
                    <button
                      type="button"
                      className="secondary"
                      disabled={docBusy}
                      onClick={() =>
                        docAct(async () => {
                          setDocStatus('');
                          await request(`/api/documents/${doc.id}`, 'PATCH', { is_default: true });
                          setDocStatus('Default document updated.');
                          await docs.refresh();
                        })
                      }
                    >
                      Set default
                    </button>
                  )}
                  <button
                    type="button"
                    className="quiet"
                    disabled={docBusy}
                    onClick={() =>
                      docAct(async () => {
                        setDocStatus('');
                        await request(`/api/documents/${doc.id}`, 'DELETE');
                        setDocStatus('Document deleted.');
                        await docs.refresh();
                      })
                    }
                  >
                    Delete
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={saveDoc}>
          <div className="form-pair">
            <label>
              Document title
              <input
                required
                maxLength={200}
                value={docTitle}
                onChange={(e) => setDocTitle(e.target.value)}
                placeholder="e.g. AWS DevOps Baseline Kit"
              />
            </label>
            <label>
              Type
              <select value={docKind} onChange={(e) => setDocKind(e.target.value)}>
                <option value="resume">Tailored résumé</option>
                <option value="cover_letter">Cover letter</option>
              </select>
            </label>
          </div>
          <label>
            Content
            <textarea
              required
              maxLength={40000}
              value={docContent}
              onChange={(e) => setDocContent(e.target.value)}
              placeholder="Paste or draft reusable tailored content, or save directly from any Match card."
            />
          </label>
          <div>
            <button type="submit" className="secondary" disabled={docBusy}>
              Save document
            </button>
          </div>
        </form>
      </ProfileCard>
    </section>
  );
}
