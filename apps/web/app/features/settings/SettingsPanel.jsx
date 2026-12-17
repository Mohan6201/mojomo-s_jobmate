import { useEffect, useState } from 'react';
import { request, useAction } from '../../lib/client';
import { Feedback, FieldGroup } from '../../components/workspace-ui';
import IntegrationsPanel from './IntegrationsPanel';
import JobBoardsPanel from './JobBoardsPanel';
import LocationPicker from './LocationPicker';
import LocationPriorities from './LocationPriorities';
import OutreachPanel from './OutreachPanel';
import RoleEditor from './RoleEditor';
import SecurityPanel from './SecurityPanel';

export default function SettingsPanel({ compact = false }) {
  const [prefs, setPrefs] = useState(null);
  const [locations, setLocations] = useState([]);
  const [priorities, setPriorities] = useState([]);
  const [loadError, setLoadError] = useState('');
  const [status, setStatus] = useState('');
  const { busy, error, act } = useAction();

  useEffect(() => {
    let active = true;
    request('/api/preferences')
      .then((data) => {
        if (active) {
          setPrefs(data);
          setLocations(data.locations);
          setPriorities(data.location_priorities || []);
        }
      })
      .catch((failure) => {
        if (active) setLoadError(failure.message);
      });
    return () => {
      active = false;
    };
  }, []);

  function save(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const lines = (key) =>
      (fields.get(key) || '')
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean);
    act(async () => {
      setStatus('');
      const channels = {
        ...prefs.channels,
        employer_ats: {
          ...prefs.channels.employer_ats,
          enabled: fields.has('employer_ats'),
        },
      };
      const mode = fields.get('automation_mode') || prefs.automation_mode || 'review';
      setPrefs(
        await request('/api/preferences', 'PUT', {
          ...prefs,
          channels,
          automation_mode: mode,
          approval_required: mode !== 'autopilot',
          outreach_tone: fields.get('outreach_tone') || prefs.outreach_tone,
          tailor_resume: fields.has('tailor_resume'),
          reuse_answers: fields.has('reuse_answers'),
          discovery_answer: (fields.get('discovery_answer') || '').trim(),
          career_goal_answer: (fields.get('career_goal_answer') || '').trim(),
          target_roles: lines('target_roles'),
          locations,
          location_priorities: priorities,
          work_modes: fields.getAll('mode'),
          min_match_score: Number(fields.get('min_match_score')),
          min_route_coverage: Number(fields.get('min_route_coverage')),
          blocked_employers: lines('blocked_employers'),
          notice_days: fields.get('notice_days') === '' ? null : Number(fields.get('notice_days')),
          minimum_salary:
            fields.get('annual_amount') === ''
              ? null
              : {
                  annual_amount: Number(fields.get('annual_amount')),
                  currency: fields.get('currency'),
                },
          work_authorization: [
            ...prefs.work_authorization.filter(({ country }) => !['IN', 'US'].includes(country)),
            ...['IN', 'US'].flatMap((country) =>
              fields.get(country) ? [{ country, status: fields.get(country) }] : []
            ),
          ],
        })
      );
      setStatus('Settings saved. Updating matches…');
      try {
        let cursor = 0;
        do {
          const page = await request('/api/matches/rebuild?after_id=' + cursor, 'POST');
          cursor = page.next_after_id;
        } while (cursor != null);
        setStatus('Settings saved and matches updated.');
      } catch (failure) {
        setStatus('Settings saved. Match refresh requires attention. ' + failure.message);
      }
    });
  }

  return (
    <>
      <Feedback error={error || loadError} status={status} />
      {!prefs && !loadError && <p role="status">Loading preferences…</p>}
      {prefs && (
        <form className="settings-form" onSubmit={save}>
          <FieldGroup title="Search preferences">
            <RoleEditor initial={prefs.target_roles} />
            <LocationPicker values={locations} onChange={setLocations} />
            <div className="work-modes" role="group" aria-label="Work modes">
              {['remote', 'hybrid', 'onsite'].map((mode) => (
                <label className="check" key={mode}>
                  <input
                    type="checkbox"
                    name="mode"
                    value={mode}
                    defaultChecked={prefs.work_modes.includes(mode)}
                  />{' '}
                  {mode === 'onsite' ? 'On-site' : mode[0].toUpperCase() + mode.slice(1)}
                </label>
              ))}
            </div>
            <LocationPriorities
              values={priorities}
              places={locations}
              onChange={setPriorities}
              onApplyPreset={() => {
                setLocations(['Chennai, India', 'Bengaluru, India', 'Remote']);
                setPriorities([
                  { location: 'Chennai, India', mode: 'hybrid' },
                  { location: 'Chennai, India', mode: 'onsite' },
                  { location: 'Bengaluru, India', mode: 'hybrid' },
                  { location: 'Remote', mode: 'remote' },
                ]);
                setStatus('Loaded Chennai Hybrid > Chennai Onsite > Bengaluru Hybrid > Remote preset. Click Save preferences to rebuild matches.');
              }}
            />
          </FieldGroup>

          <details className="preference-section">
            <summary>Application answers and résumé tailoring</summary>
            <FieldGroup title="Application answers">
              <label className="check">
                <input
                  type="checkbox"
                  name="tailor_resume"
                  defaultChecked={prefs.tailor_resume ?? true}
                />
                Prioritize matching skills in résumé previews
              </label>
              <label className="check">
                <input type="checkbox" name="reuse_answers" defaultChecked={prefs.reuse_answers} />
                Reuse these answers for matching questions
              </label>
              <label>
                How did you hear about this position?
                <textarea
                  name="discovery_answer"
                  maxLength={600}
                  defaultValue={prefs.discovery_answer || ''}
                />
              </label>
              <label>
                What are your career goals?
                <textarea
                  name="career_goal_answer"
                  maxLength={600}
                  defaultValue={prefs.career_goal_answer || ''}
                />
              </label>
            </FieldGroup>
          </details>

          <details className="preference-section">
            <summary>Match and preview rules</summary>
            <FieldGroup title="Match thresholds">
              <div className="form-pair">
                <label>
                  Minimum match score (%)
                  <input
                    type="number"
                    name="min_match_score"
                    min="0"
                    max="100"
                    required
                    defaultValue={prefs.min_match_score}
                  />
                </label>
                <label>
                  Minimum evidence coverage (%)
                  <input
                    type="number"
                    name="min_route_coverage"
                    min="0"
                    max="100"
                    required
                    defaultValue={prefs.min_route_coverage}
                  />
                </label>
              </div>
              <label>
                Excluded employers
                <textarea
                  name="blocked_employers"
                  defaultValue={prefs.blocked_employers.join('\n')}
                />
              </label>
              <p className="subtle">
                Enter one employer name per line. Matching uses exact company names.
              </p>
              <label className="check">
                <input
                  type="checkbox"
                  name="employer_ats"
                  defaultChecked={prefs.channels.employer_ats?.enabled}
                />{' '}
                Enable employer ATS previews
              </label>
              <label>
                Automation Mode (Autopilot vs Guided Review)
                <select name="automation_mode" defaultValue={prefs.automation_mode || 'review'}>
                  <option value="notify">Notify only (score &amp; alert only)</option>
                  <option value="review">Guided review (pause every form for review)</option>
                  <option value="autopilot">Autopilot (auto-queue DIRECT_ATS &amp; auto-approve clean forms)</option>
                </select>
              </label>
            </FieldGroup>
          </details>

          <details className="preference-section">
            <summary>Compensation and eligibility</summary>
            <FieldGroup title="Compensation and availability">
              <div className="form-pair">
                <label>
                  Minimum annual salary
                  <input
                    type="number"
                    min="1"
                    max="100000000"
                    name="annual_amount"
                    defaultValue={prefs.minimum_salary?.annual_amount ?? ''}
                  />
                </label>
                <label>
                  Currency
                  <select name="currency" defaultValue={prefs.minimum_salary?.currency ?? 'INR'}>
                    {['INR', 'USD', 'EUR', 'GBP', 'CAD', 'AUD', 'SGD'].map((currency) => (
                      <option key={currency}>{currency}</option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                Notice period in days
                <input
                  type="number"
                  min="0"
                  max="365"
                  name="notice_days"
                  defaultValue={prefs.notice_days ?? ''}
                />
              </label>
              <p className="subtle">Use 0 for immediate availability.</p>
            </FieldGroup>
            <FieldGroup title="Work authorization">
              {[
                ['IN', 'India'],
                ['US', 'United States'],
              ].map(([code, country]) => (
                <label key={code}>
                  {country}
                  <select
                    name={code}
                    defaultValue={
                      prefs.work_authorization.find((entry) => entry.country === code)?.status ?? ''
                    }
                  >
                    <option value="">Unspecified</option>
                    <option value="authorized">Authorized</option>
                    <option value="requires_sponsorship">Requires sponsorship</option>
                    <option value="unknown">Unknown</option>
                  </select>
                </label>
              ))}
            </FieldGroup>
          </details>

          <details className="preference-section">
            <summary>Default outreach style</summary>
            <FieldGroup title="Preferred outreach tone">
              <label>
                Default writing style
                <select name="outreach_tone" defaultValue={prefs.outreach_tone || 'formal'}>
                  <option value="warm">Warm</option>
                  <option value="concise">Concise</option>
                  <option value="formal">Professional</option>
                  <option value="confident">Confident</option>
                </select>
              </label>
            </FieldGroup>
          </details>

          <div className="settings-actions">
            <button type="submit" disabled={busy}>
              Save preferences
            </button>
          </div>
        </form>
      )}
      {!compact && (
        <>
          <JobBoardsPanel />
          <OutreachPanel defaultTone={prefs?.outreach_tone || 'formal'} />
          <IntegrationsPanel />
          <SecurityPanel />
        </>
      )}
    </>
  );
}
