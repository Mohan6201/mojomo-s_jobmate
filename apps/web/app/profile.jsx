import { useEffect, useState } from 'react';
import { request, useAction } from './client';
import Icon from './workspace-icon';
import { PanelBar } from './workspace-ui';
import { splitSkills } from './profile-skills';

const detailSections = [
  { title: 'Identity and contact', fields: { name: 'Full name', email: 'Email address', phone: 'Phone number', link: 'Professional link' } },
  { title: 'Career and education', fields: { experience_years: 'Total years of experience', experience: 'Experience or achievement', education: 'Education' } },
];

export default function Profile({ openPanel }) {
  const [current, setCurrent] = useState(null);
  const [upload, setUpload] = useState(null);
  const [manual, setManual] = useState([]);
  const [accepted, setAccepted] = useState([]);
  const [skills, setSkills] = useState('');
  const [factKind, setFactKind] = useState('');
  const [status, setStatus] = useState('');
  const [loadError, setLoadError] = useState('');
  const { busy, error, act } = useAction();

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const profile = await request('/api/profile');
        const savedUpload = profile.resume_id && await request('/api/resumes/' + profile.resume_id);
        if (!active) return;
        setCurrent(profile);
        setUpload(savedUpload);
        setAccepted(profile.facts.filter((fact) => fact.source === 'resume').map((fact) => fact.id));
        setManual(profile.facts.filter((fact) => fact.source === 'manual' && fact.kind !== 'skill'));
        setSkills(splitSkills(profile.facts.filter((fact) => fact.source === 'manual' && fact.kind === 'skill')
          .map((fact) => fact.value).join('\n')).join(', '));
      } catch (failure) {
        if (active) setLoadError(failure.message);
      }
    }
    load();
    return () => { active = false; };
  }, []);

  function uploadResume(event) {
    event.preventDefault();
    const body = new FormData(event.currentTarget);
    act(async () => {
      setStatus('');
      setUpload(await request('/api/resumes', 'POST', body));
      setAccepted([]);
      setFactKind('');
      setStatus('Résumé parsed. Select the facts you want to approve.');
    });
  }

  function approve(event) {
    event.preventDefault();
    act(async () => {
      setStatus('');
      if (manualSkills.some((value) => value.length > 1200)) throw new Error('Use a short name for each skill.');
      if (manual.length + manualSkills.filter((value) => !resumeSkills.has(value.toLowerCase())).length > 300) {
        throw new Error('Save up to 300 manual skills and details.');
      }
      const profile = await request('/api/profile', 'PUT', {
        expected_revision: current.revision, resume_id: upload?.id ?? null,
        approved_candidate_ids: accepted,
        manual_facts: [...manual.map(({ kind, value }) => ({ kind, value })),
          ...manualSkills.filter((value) => !resumeSkills.has(value.toLowerCase())).map((value) => ({ kind: 'skill', value }))],
      });
      setCurrent(profile);
      setStatus('Profile approved. Rebuild matches to score jobs with these facts.');
    });
  }

  function changeManual(index, key, value) {
    setManual(manual.map((fact, position) => position === index ? { ...fact, [key]: value } : fact));
  }

  const candidates = upload?.candidates ?? [];
  const manualSkills = splitSkills(skills);
  const selectedResumeSkills = splitSkills(candidates.filter((fact) => fact.kind === 'skill' && accepted.includes(fact.id))
    .map((fact) => fact.value).join('\n'));
  const resumeSkills = new Set(selectedResumeSkills.map((skill) => skill.toLowerCase()));
  const allSkills = splitSkills([...selectedResumeSkills, ...manualSkills].join('\n'));
  const visibleCandidates = candidates.filter((fact) => !factKind || fact.kind === factKind);
  const savedFacts = current?.facts ?? [];
  const name = savedFacts.find(fact => fact.kind === 'name')?.value;
  const years = savedFacts.find(fact => fact.kind === 'experience_years')?.value;
  const confirmedSkills = savedFacts.filter(fact => fact.kind === 'skill').length;
  const readiness = [
    ['Identity', Boolean(name), 'profile-contact'],
    ['Contact method', savedFacts.some(f => ['phone', 'email'].includes(f.kind)), 'profile-contact'],
    ['Experience', savedFacts.some(f => ['experience', 'experience_years'].includes(f.kind)), 'profile-career'],
    ['Skills', confirmedSkills > 0, 'profile-skills'],
    ['Résumé', Boolean(current?.resume_id), 'profile-resume'],
  ];
  const complete = readiness.filter(([, done]) => done).length;
  function editSection(id) {
    const section = document.getElementById(id);
    if (section?.tagName === 'DETAILS') section.open = true;
    section?.scrollIntoView({block:'start'});
    section?.focus({preventScroll:true});
  }
  return <>
    {current && <section className="card profile-overview">
      <div className="company-mark" aria-hidden="true">{name ? name.split(/\s+/).slice(0, 2).map(part => part[0]).join('') : <Icon name="profile" />}</div>
      <div><h2>{name || 'Career profile'}</h2><p>{[years && years + ' years of experience',
        confirmedSkills + ' approved skills', current.resume_id && 'Résumé linked'].filter(Boolean).join(' · ')}</p></div>
      <details className="profile-readiness"><summary>Profile readiness · {complete} of {readiness.length}</summary>
        <ul>{readiness.map(([label, done, id]) => <li key={label}><button type="button" className="quiet"
          onClick={() => editSection(id)}>{label} · {done ? 'Complete' : 'Add details'}</button></li>)}</ul>
      </details>
    </section>}
    {(loadError || error) && <p role="alert">{loadError || error}</p>}
    {status && <p role="status">{status}</p>}
    {!current && !loadError && <p role="status">Loading profile…</p>}
    {current && <div className="profile-layout">
      <section className="card upload-panel" id="profile-resume" tabIndex={-1}>
        <span className="metric-icon"><Icon name="upload" /></span>
        <PanelBar title="Résumé" description="Upload a PDF, DOCX, or TXT file to extract profile facts." />
        {upload?.filename && <p><strong>{upload.filename}</strong> · {upload.id === current.resume_id ? 'Current résumé' : 'Awaiting profile approval'}</p>}
        <form onSubmit={uploadResume}>
          <label>Résumé file <input type="file" name="file" accept=".pdf,.docx,.txt" required /></label>
          <div><button disabled={busy}>{current.resume_id ? 'Review replacement résumé' : 'Upload résumé'}</button></div>
        </form>
        <nav className="profile-index" aria-label="Profile sections">
          <button className="quiet" onClick={() => editSection('profile-contact')}>Identity and contact</button>
          <button className="quiet" onClick={() => editSection('profile-career')}>Career and education</button>
          <button className="quiet" onClick={() => editSection('profile-skills')}>Skills</button>
          <button className="quiet" onClick={() => openPanel('Settings')}>Search preferences</button>
        </nav>
      </section>
      <form className="card profile-facts" id="profile-skills" tabIndex={-1} onSubmit={approve}>
        <PanelBar title="Skills" />
        <label>Add or edit skills
          <textarea value={skills} onChange={(event) => setSkills(event.target.value)}
            placeholder="AWS, Terraform, Docker, Kubernetes" aria-describedby="skills-help" />
        </label>
        <p className="subtle" id="skills-help">Separate skills with commas or new lines.</p>
        {!!allSkills.length && <ul className="selection-chips" aria-label="Selected skills">
          {allSkills.map((skill) => <li key={skill.toLowerCase()}>{skill}</li>)}
        </ul>}
        {upload?.candidates?.length > 0 && <details>
          <summary>Résumé facts ({accepted.length} selected)</summary>
          <div className="toolbar">
            <label>Fact type <select value={factKind} onChange={(event) => setFactKind(event.target.value)}>
              <option value="">All facts</option>
              {[...new Set(candidates.map((fact) => fact.kind))].map((kind) => <option key={kind} value={kind}>{kind.replaceAll('_', ' ')}</option>)}
            </select></label>
            <button type="button" className="secondary" onClick={() =>
              setAccepted([...new Set([...accepted, ...visibleCandidates.map((fact) => fact.id)])])}>Select visible facts</button>
            <button type="button" className="quiet" onClick={() =>
              setAccepted(accepted.filter((id) => !visibleCandidates.some((fact) => fact.id === id)))}>Clear visible facts</button>
          </div>
          {visibleCandidates.map((fact) => <label className="check" key={fact.id}>
            <input type="checkbox" checked={accepted.includes(fact.id)} onChange={(event) =>
              setAccepted(event.target.checked ? [...accepted, fact.id] : accepted.filter((id) => id !== fact.id))
            } />
            {fact.kind.replaceAll('_', ' ')} · {fact.value}
          </label>)}
        </details>}
        {detailSections.map(section => <details className="additional-profile" key={section.title}
          id={section.fields.name ? 'profile-contact' : 'profile-career'} tabIndex={-1}>
          <summary>{section.title}</summary>
          {Object.entries(section.fields).map(([kind, label]) => <div key={kind}>
            {candidates.filter(f => f.kind === kind && accepted.includes(f.id)).map(f => <div key={f.id}><p>{label} · {f.value}</p>
              <button type="button" className="secondary" onClick={() => {
                setAccepted(ids => ids.filter(id => id !== f.id));
                setManual(rows => [...rows, {kind, value: f.value}]);
              }}>Edit {label.toLowerCase()}</button></div>)}
            {manual.map((f, index) => f.kind === kind && <div key={index}>
              <label>{label}<input required maxLength={1200} value={f.value}
                onChange={e => changeManual(index, 'value', e.target.value)} /></label>
              <button type="button" className="quiet" onClick={() => setManual(rows => rows.filter((_, i) => i !== index))}>Remove {label.toLowerCase()}</button>
            </div>)}
            {((kind !== 'experience_years' && kind !== 'name') ||
              !manual.some(f => f.kind === kind) && !candidates.some(f => f.kind === kind && accepted.includes(f.id))) &&
              <button type="button" className="secondary" onClick={() => setManual(rows => [...rows, {kind, value: ''}])}>Add {label.toLowerCase()}</button>}
          </div>)}
        </details>)}
        <div className="toolbar"><button disabled={busy}>Save profile</button></div>
      </form>
    </div>}
  </>;
}
