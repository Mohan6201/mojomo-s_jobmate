import { useState } from 'react';

export default function RoleEditor({ initial }) {
  const [roles, setRoles] = useState(initial);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');
  const combined = [...new Map([...roles, ...draft.split(/[,\n]/)].map(value => value.trim())
    .filter(Boolean).map(value => [value.toLowerCase(), value])).values()];
  function add() {
    if (combined.length > 25) { setError('Choose up to 25 target roles.'); return; }
    setRoles(combined);
    setDraft('');
    setError('');
  }
  return <div>
    <label>Target roles<input value={draft} maxLength={160} placeholder="Add a role and press Enter"
      onChange={event => setDraft(event.target.value)} onKeyDown={event => {
        if (event.key === 'Enter') { event.preventDefault(); add(); }
      }} /></label>
    <input type="hidden" name="target_roles" value={combined.join('\n')} />
    {draft.trim() && <button type="button" className="secondary" onClick={add}>Add role</button>}
    {error && <p role="alert">{error}</p>}
    <ul className="selection-chips" aria-label="Target roles">{roles.map(role => <li key={role}>{role}
      <button type="button" className="quiet" aria-label={'Remove ' + role}
        onClick={() => setRoles(roles.filter(item => item !== role))}>×</button>
    </li>)}</ul>
  </div>;
}
