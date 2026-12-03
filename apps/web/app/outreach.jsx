import { useState } from 'react';

const tones = {
  warm: ['Warm', 'I’d love to learn more about', 'Would you be open to a quick conversation?'],
  concise: ['Concise', 'I’m interested in', 'Could you share the next step?'],
  formal: ['Professional', 'I am writing to express my interest in', 'I would welcome the opportunity to discuss the position.'],
  confident: ['Confident', 'I’d like to discuss', 'Let’s discuss how I could contribute.'],
};

export default function Outreach({ initial }) {
  const [tone, setTone] = useState(initial || 'formal');
  const [role, setRole] = useState('');
  const [company, setCompany] = useState('');
  const [message, setMessage] = useState('');
  const [, opening, closing] = tones[tone];
  const draft = 'Hello,\n\n' + opening + ' the ' + (role.trim() || '[role]') + ' position at ' +
    (company.trim() || '[company]') + '. ' + closing;
  return <fieldset className="field-group"><legend>Outreach draft</legend>
    <label>Writing style<select name="outreach_tone" value={tone} onChange={e => { setTone(e.target.value); setMessage(''); }}>
      {Object.entries(tones).map(([key, [label]]) => <option value={key} key={key}>{label}</option>)}</select></label>
    <div className="form-pair"><label>Role<input value={role} onChange={e => { setRole(e.target.value); setMessage(''); }} /></label>
      <label>Company<input value={company} onChange={e => { setCompany(e.target.value); setMessage(''); }} /></label></div>
    <blockquote>{draft}</blockquote>
    <button type="button" className="secondary" disabled={!role.trim() || !company.trim()} onClick={async () => {
      try { await navigator.clipboard.writeText(draft); setMessage('Draft copied.'); }
      catch { setMessage('Select the draft text to copy it.'); }
    }}>Copy draft</button>{message && <p role="status">{message}</p>}
  </fieldset>;
}
