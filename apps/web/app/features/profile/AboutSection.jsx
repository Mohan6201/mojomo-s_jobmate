import { useState } from 'react';
import { splitSkills } from '../../lib/profile-skills';
import ProfileCard from './ProfileCard';

const COUNTRY_CODES = [
  ['+91', '+91 India'],
  ['+1', '+1 US / Canada'],
  ['+44', '+44 UK'],
  ['+971', '+971 UAE'],
  ['+65', '+65 Singapore'],
  ['+61', '+61 Australia'],
  ['+49', '+49 Germany'],
  ['+31', '+31 Netherlands'],
  ['+353', '+353 Ireland'],
];

const EXP_LEVELS = [
  ['', 'Select experience level'],
  ['fresher', 'Fresher (0–1 year)'],
  ['early', 'Early career (1–3 years)'],
  ['experienced', 'Experienced (3–5 years)'],
  ['senior', 'Senior (5+ years)'],
];

export default function AboutSection({ details, setDetails, onSave, busy }) {
  const [skillDraft, setSkillDraft] = useState((details.skills || []).join(', '));

  function updateField(key, value) {
    setDetails({ ...details, [key]: value });
  }

  function save(event) {
    event.preventDefault();
    const parsedSkills = splitSkills(skillDraft);
    const next = { ...details, skills: parsedSkills };
    setDetails(next);
    onSave(next);
  }

  function updateWork(index, key, value) {
    const list = (details.work_history || []).map((item, i) => (i === index ? { ...item, [key]: value } : item));
    updateField('work_history', list);
  }

  function addWork() {
    updateField('work_history', [
      ...(details.work_history || []),
      { title: '', company: '', start: '', end: '', summary: '' },
    ]);
  }

  function removeWork(index) {
    updateField(
      'work_history',
      (details.work_history || []).filter((_, i) => i !== index)
    );
  }

  function updateEdu(index, key, value) {
    const list = (details.education_entries || []).map((item, i) =>
      i === index ? { ...item, [key]: value } : item
    );
    updateField('education_entries', list);
  }

  function addEdu() {
    updateField('education_entries', [
      ...(details.education_entries || []),
      { degree: '', field: '', school: '', year: '' },
    ]);
  }

  function removeEdu(index) {
    updateField(
      'education_entries',
      (details.education_entries || []).filter((_, i) => i !== index)
    );
  }

  const parsedSkillList = splitSkills(skillDraft);
  const expSummary = [
    details.current_role_title &&
      (details.current_company
        ? `${details.current_role_title} at ${details.current_company}`
        : details.current_role_title),
    details.experience_years != null &&
      `${details.experience_years} yrs${details.experience_months ? ` ${details.experience_months} mos` : ''}`,
    `${parsedSkillList.length} skills`,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <section id="profile-about" className="profile-section-group" aria-label="About you">
      <h2 className="section-eyebrow">About you</h2>

      <ProfileCard
        title="Identity"
        summary={
          [details.full_name, details.phone_number && `${details.phone_country_code} ${details.phone_number}`]
            .filter(Boolean)
            .join(' · ') || 'Add your name, phone, and LinkedIn'
        }
        defaultOpen
      >
        <form onSubmit={save}>
          <div className="form-pair">
            <label>
              Full name
              <input
                maxLength={200}
                value={details.full_name || ''}
                onChange={(e) => updateField('full_name', e.target.value)}
                placeholder="Mohana Srinivasan"
              />
            </label>
            <label>
              Email address
              <input
                type="email"
                maxLength={200}
                value={details.email || ''}
                onChange={(e) => updateField('email', e.target.value)}
              />
            </label>
          </div>
          <div className="form-pair">
            <label>
              Country code
              <select
                value={details.phone_country_code || '+91'}
                onChange={(e) => updateField('phone_country_code', e.target.value)}
              >
                {COUNTRY_CODES.map(([code, text]) => (
                  <option key={code} value={code}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Phone number
              <input
                maxLength={40}
                value={details.phone_number || ''}
                onChange={(e) => updateField('phone_number', e.target.value)}
                placeholder="8098885683"
              />
            </label>
          </div>
          <label>
            LinkedIn URL
            <input
              maxLength={500}
              value={details.linkedin_url || ''}
              onChange={(e) => updateField('linkedin_url', e.target.value)}
              placeholder="https://linkedin.com/in/your-handle"
            />
          </label>
          <div className="save-row">
            <button type="submit" disabled={busy}>
              Save identity
            </button>
            <span className="subtle">Updates profile revision &amp; autofill</span>
          </div>
        </form>
      </ProfileCard>

      <ProfileCard title="Career & skills" summary={expSummary || 'Add role, experience & skills'} defaultOpen>
        <form onSubmit={save}>
          <div className="form-pair">
            <label>
              Current role
              <input
                maxLength={200}
                value={details.current_role_title || ''}
                onChange={(e) => updateField('current_role_title', e.target.value)}
                placeholder="AWS DevOps Engineer"
              />
            </label>
            <label>
              Current company
              <input
                maxLength={200}
                value={details.current_company || ''}
                onChange={(e) => updateField('current_company', e.target.value)}
                placeholder="Immediate Joiner or Employer"
              />
            </label>
          </div>
          <div className="three-col">
            <label>
              Experience level
              <select
                value={details.experience_level || ''}
                onChange={(e) => updateField('experience_level', e.target.value)}
              >
                {EXP_LEVELS.map(([val, text]) => (
                  <option key={val} value={val}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Total years
              <input
                type="number"
                min="0"
                max="75"
                value={details.experience_years ?? ''}
                onChange={(e) =>
                  updateField('experience_years', e.target.value === '' ? null : Number(e.target.value))
                }
                placeholder="Years"
              />
            </label>
            <label>
              Additional months
              <input
                type="number"
                min="0"
                max="11"
                value={details.experience_months ?? ''}
                onChange={(e) =>
                  updateField('experience_months', e.target.value === '' ? null : Number(e.target.value))
                }
                placeholder="0–11"
              />
            </label>
          </div>
          <label>
            College / Primary university
            <input
              maxLength={200}
              value={details.college || ''}
              onChange={(e) => updateField('college', e.target.value)}
            />
          </label>
          <label>
            Skills (comma or newline separated)
            <textarea
              value={skillDraft}
              onChange={(e) => setSkillDraft(e.target.value)}
              placeholder="AWS, Terraform, Docker, Kubernetes, Python, Prometheus"
            />
          </label>
          {!!parsedSkillList.length && (
            <ul className="selection-chips" aria-label="Approved skills">
              {parsedSkillList.map((skill) => (
                <li key={skill.toLowerCase()}>{skill}</li>
              ))}
            </ul>
          )}
          <div className="save-row">
            <button type="submit" disabled={busy}>
              Save career &amp; skills
            </button>
            <span className="subtle">Re-scores matches automatically</span>
          </div>
        </form>
      </ProfileCard>

      <ProfileCard
        title="Proof of work"
        summary={
          [details.github_url && 'GitHub', details.portfolio_url && 'Portfolio'].filter(Boolean).join(' · ') ||
          'Add GitHub or portfolio link'
        }
      >
        <form onSubmit={save}>
          <div className="form-pair">
            <label>
              GitHub URL
              <input
                maxLength={500}
                value={details.github_url || ''}
                onChange={(e) => updateField('github_url', e.target.value)}
                placeholder="https://github.com/username"
              />
            </label>
            <label>
              Portfolio / Notion / Drive URL
              <input
                maxLength={500}
                value={details.portfolio_url || ''}
                onChange={(e) => updateField('portfolio_url', e.target.value)}
                placeholder="https://portfolio.example.com"
              />
            </label>
          </div>
          <p className="subtle">Included in tailored résumé kits and employer form proposals.</p>
          <div className="save-row">
            <button type="submit" disabled={busy}>
              Save proof of work
            </button>
          </div>
        </form>
      </ProfileCard>

      <ProfileCard
        title="Work history"
        summary={`${(details.work_history || []).length} ${(details.work_history || []).length === 1 ? 'role' : 'roles'} added`}
      >
        <form onSubmit={save}>
          {(details.work_history || []).map((role, index) => (
            <fieldset className="inline-panel repeat-card" key={index}>
              <div className="repeat-card-head">
                <strong>Role #{index + 1}</strong>
                <button type="button" className="quiet" onClick={() => removeWork(index)}>
                  Remove role
                </button>
              </div>
              <div className="form-pair">
                <label>
                  Title
                  <input
                    required
                    maxLength={160}
                    value={role.title}
                    onChange={(e) => updateWork(index, 'title', e.target.value)}
                    placeholder="AWS DevOps Engineer"
                  />
                </label>
                <label>
                  Company
                  <input
                    maxLength={200}
                    value={role.company}
                    onChange={(e) => updateWork(index, 'company', e.target.value)}
                  />
                </label>
              </div>
              <div className="form-pair">
                <label>
                  Start
                  <input
                    maxLength={200}
                    value={role.start}
                    onChange={(e) => updateWork(index, 'start', e.target.value)}
                    placeholder="Nov 2025"
                  />
                </label>
                <label>
                  End
                  <input
                    maxLength={200}
                    value={role.end}
                    onChange={(e) => updateWork(index, 'end', e.target.value)}
                    placeholder="Present"
                  />
                </label>
              </div>
              <label>
                Impact &amp; summary
                <textarea
                  maxLength={2000}
                  value={role.summary}
                  onChange={(e) => updateWork(index, 'summary', e.target.value)}
                  placeholder="What you built, automated, and improved."
                />
              </label>
            </fieldset>
          ))}
          <div className="toolbar">
            <button type="button" className="secondary" onClick={addWork}>
              + Add role
            </button>
            <button type="submit" disabled={busy}>
              Save work history
            </button>
          </div>
        </form>
      </ProfileCard>

      <ProfileCard
        title="Education"
        summary={`${(details.education_entries || []).length} ${(details.education_entries || []).length === 1 ? 'entry' : 'entries'} added`}
      >
        <form onSubmit={save}>
          {(details.education_entries || []).map((edu, index) => (
            <fieldset className="inline-panel repeat-card" key={index}>
              <div className="repeat-card-head">
                <strong>Education #{index + 1}</strong>
                <button type="button" className="quiet" onClick={() => removeEdu(index)}>
                  Remove education
                </button>
              </div>
              <div className="form-pair">
                <label>
                  Degree
                  <input
                    required
                    maxLength={160}
                    value={edu.degree}
                    onChange={(e) => updateEdu(index, 'degree', e.target.value)}
                    placeholder="B.E."
                  />
                </label>
                <label>
                  Field
                  <input
                    maxLength={200}
                    value={edu.field}
                    onChange={(e) => updateEdu(index, 'field', e.target.value)}
                    placeholder="Computer Science / Engineering"
                  />
                </label>
              </div>
              <div className="form-pair">
                <label>
                  School
                  <input
                    maxLength={200}
                    value={edu.school}
                    onChange={(e) => updateEdu(index, 'school', e.target.value)}
                  />
                </label>
                <label>
                  Year
                  <input
                    maxLength={32}
                    value={edu.year}
                    onChange={(e) => updateEdu(index, 'year', e.target.value)}
                    placeholder="2018"
                  />
                </label>
              </div>
            </fieldset>
          ))}
          <label>
            No university degree? Tell employers about your path ({(details.no_degree_story || '').length}/1200)
            <textarea
              maxLength={1200}
              value={details.no_degree_story || ''}
              onChange={(e) => updateField('no_degree_story', e.target.value)}
              placeholder="Optional context for applications without fabricating a degree."
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={Boolean(details.skip_strict_degree)}
              onChange={(e) => updateField('skip_strict_degree', e.target.checked)}
            />
            Skip jobs that strictly require a degree
          </label>
          <div className="toolbar">
            <button type="button" className="secondary" onClick={addEdu}>
              + Add education
            </button>
            <button type="submit" disabled={busy}>
              Save education
            </button>
          </div>
        </form>
      </ProfileCard>
    </section>
  );
}
