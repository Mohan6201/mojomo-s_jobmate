import { useState } from 'react';
import { request } from './client';
import { splitSkills } from './profile-skills';

export default function ResumeExport({ job }) {
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  async function download() {
    setBusy(true);
    try {
      const { facts } = await request('/api/profile');
      if (!facts.length) throw new Error('Approve your profile before exporting.');
      const values = kind => facts.filter(fact => fact.kind === kind).map(fact => fact.value);
      const matched = new Set((job.components?.skills?.evidence?.matched_approved || []).map(s => s.toLowerCase()));
      const skills = splitSkills(values('skill').join('\n')).sort((a, b) =>
        Number(matched.has(b.toLowerCase())) - Number(matched.has(a.toLowerCase())));
      const sections = [values('name').join(' / '), [...values('email'), ...values('phone'), ...values('link')].join('\n'),
        'Target position\n' + job.title + ' at ' + job.company];
      for (const [heading, lines] of [['Skills', skills], ['Experience', values('experience')],
        ['Years of experience', values('experience_years')], ['Education', values('education')]]) {
        if (lines.length) sections.push(heading + '\n' + lines.join(heading === 'Skills' ? ', ' : '\n'));
      }
      const url = URL.createObjectURL(new Blob([sections.filter(Boolean).join('\n\n')], {type:'text/plain;charset=utf-8'}));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'Jobmate-profile-' + job.job_id + '.txt';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setStatus('Profile exported with matching approved skills first.');
    } catch (error) { setStatus(error.message); }
    finally { setBusy(false); }
  }
  return <div><button className="secondary" disabled={busy} onClick={download}>Export tailored profile</button>
    {status && <p role="status">{status}</p>}</div>;
}
