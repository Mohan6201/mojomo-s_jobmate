import { useState } from 'react';
import Icon from './workspace-icon';

const places = {
  India: ['India', 'Chennai, India', 'Bengaluru, India', 'Hyderabad, India', 'Pune, India',
    'Mumbai, India', 'Delhi NCR, India', 'Kolkata, India', 'Kochi, India', 'Ahmedabad, India'],
  'United States': ['United States', 'New York, United States', 'San Francisco, United States',
    'Seattle, United States', 'Austin, United States', 'Chicago, United States',
    'Boston, United States', 'Los Angeles, United States', 'Washington DC, United States'],
};

export default function LocationPicker({ values, onChange }) {
  const [selection, setSelection] = useState('');
  const [custom, setCustom] = useState('');
  const [notice, setNotice] = useState('');
  const full = values.length >= 25;
  function add(value) {
    if (!value || full) return;
    if (values.some((item) => item.toLowerCase() === value.toLowerCase())) {
      setNotice('This location is already selected.');
      return;
    }
    onChange([...values, value]);
    setSelection('');
    setCustom('');
    setNotice('');
  }

  return <div className="location-picker">
    <label>Preferred locations
      <select value={selection} disabled={full} onChange={(event) => {
        const value = event.target.value;
        setNotice('');
        if (value && value !== 'custom') add(value);
        else setSelection(value);
      }} aria-describedby="location-help">
        <option value="">Choose a country or city</option>
        {Object.entries(places).map(([region, names]) => <optgroup key={region} label={region}>
          {names.map((name) => <option key={name} value={name}>{name}</option>)}
        </optgroup>)}
        <option value="custom">Other location…</option>
      </select>
    </label>
    {selection === 'custom' && <label>City, region or country
      <input maxLength={160} value={custom} onChange={(event) => { setCustom(event.target.value); setNotice(''); }}
        onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); add(custom.trim()); } }} />
    </label>}
    {selection === 'custom' && <button type="button" className="secondary" onClick={() => add(custom.trim())} disabled={!custom.trim() || full}>
      <Icon name="plus" /> Add location
    </button>}
    {(full || notice) && <p className="subtle" role="status">{full ? 'You can select up to 25 locations.' : notice}</p>}
    {!!values.length && <ul className="selection-chips" aria-label="Selected locations">
      {values.map((name, index) => <li key={index}>{name}
        <button type="button" className="quiet" aria-label={'Remove ' + name}
          onClick={() => { setNotice(''); onChange(values.filter((_, position) => position !== index)); }}><Icon name="close" /></button>
      </li>)}
    </ul>}
    <p className="subtle" id="location-help">Choose countries for broader results or cities for local roles. Set remote, hybrid or onsite below.</p>
  </div>;
}
