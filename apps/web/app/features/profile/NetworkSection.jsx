import { useState } from 'react';
import { label, request, useAction, useLiveResource } from '../../lib/client';
import { Badge, Feedback, SearchField } from '../../components/workspace-ui';
import ProfileCard from './ProfileCard';

export default function NetworkSection() {
  const [query, setQuery] = useState('');
  const [fullName, setFullName] = useState('');
  const [company, setCompany] = useState('');
  const [title, setTitle] = useState('');
  const [email, setEmail] = useState('');
  const [linkedinUrl, setLinkedinUrl] = useState('');
  const [relationship, setRelationship] = useState('referrer');
  const [status, setStatus] = useState('');
  const { busy, error, setError, act } = useAction();

  const network = useLiveResource('/api/network' + (query.trim() ? '?q=' + encodeURIComponent(query.trim()) : ''), {
    scopes: ['candidate_contacts', 'jobs'],
    fallbackInterval: 0,
  });

  function addContact(event) {
    event.preventDefault();
    act(async () => {
      setStatus('');
      await request('/api/network', 'POST', {
        full_name: fullName.trim(),
        company: company.trim(),
        title: title.trim(),
        email: email.trim(),
        linkedin_url: linkedinUrl.trim(),
        relationship,
      });
      setFullName('');
      setCompany('');
      setTitle('');
      setEmail('');
      setLinkedinUrl('');
      setStatus('Contact saved to your network.');
      await network.refresh();
    });
  }

  function importCsv(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fileInput = form.elements.csv;
    if (!fileInput?.files?.length) {
      setStatus('');
      setError('Select a LinkedIn Connections.csv file first.');
      return;
    }
    const body = new FormData();
    body.append('file', fileInput.files[0]);
    act(async () => {
      setStatus('');
      const res = await request('/api/network/import-csv', 'POST', body);
      form.reset();
      setStatus(`Imported ${res.imported} contacts (${res.skipped_duplicates} duplicates skipped).`);
      await network.refresh();
    });
  }

  function syncRoutes() {
    act(async () => {
      setStatus('');
      const res = await request('/api/network/sync-routes', 'POST');
      setStatus(
        `Linked ${res.linked_evidence} contacts to active company openings and refreshed ${res.routes_evaluated} routes.`
      );
      await network.refresh();
    });
  }

  const total = network.data?.total ?? 0;
  const contacts = network.data?.contacts ?? [];

  return (
    <section id="profile-network" className="profile-section-group" aria-label="Your network">
      <h2 className="section-eyebrow">Your network</h2>
      <ProfileCard
        title="Contacts & warm referral network"
        summary={`${total} ${total === 1 ? 'connection' : 'connections'} saved`}
      >
        <Feedback error={error || network.loadError} status={status} />
        <div className="toolbar">
          <SearchField label="Search contacts by name, company, or title" value={query} onChange={setQuery} />
          <button type="button" className="secondary" disabled={busy || !total} onClick={syncRoutes}>
            Match contacts to active jobs
          </button>
        </div>

        {!!contacts.length && (
          <ul className="record-list">
            {contacts.slice(0, 15).map((c) => (
              <li key={c.id} className="record-row">
                <div>
                  <strong>{c.full_name}</strong> <Badge value={c.relationship} />
                  {c.matching_jobs > 0 && (
                    <span className="mini-chip chip-positive"> {c.matching_jobs} matching jobs</span>
                  )}
                  <p className="subtle">
                    {[c.title, c.company, c.email || c.linkedin_url, label(c.source)].filter(Boolean).join(' · ')}
                  </p>
                </div>
                <button
                  type="button"
                  className="quiet"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      setStatus('');
                      await request(`/api/network/${c.id}`, 'DELETE');
                      setStatus('Contact removed from your network.');
                      await network.refresh();
                    })
                  }
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}

        <div className="two-col">
          <form onSubmit={importCsv} noValidate className="inline-panel">
            <strong>Import LinkedIn Connections CSV</strong>
            <p className="subtle">Upload Connections.csv exported from LinkedIn to power Referral-First routing.</p>
            <label>
              CSV file <input type="file" name="csv" accept=".csv" />
            </label>
            <button type="submit" className="secondary" disabled={busy}>
              Import CSV
            </button>
          </form>

          <form onSubmit={addContact} className="inline-panel">
            <strong>Add referrer or recruiter</strong>
            <div className="form-pair">
              <label>
                Full name
                <input required maxLength={160} value={fullName} onChange={(e) => setFullName(e.target.value)} />
              </label>
              <label>
                Company
                <input maxLength={160} value={company} onChange={(e) => setCompany(e.target.value)} placeholder="GitLab" />
              </label>
            </div>
            <div className="form-pair">
              <label>
                Role / Title
                <input maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} />
              </label>
              <label>
                Relationship
                <select value={relationship} onChange={(e) => setRelationship(e.target.value)}>
                  <option value="referrer">Referrer</option>
                  <option value="recruiter">Recruiter</option>
                  <option value="connection">Connection</option>
                </select>
              </label>
            </div>
            <div className="form-pair">
              <label>
                Email
                <input type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
              </label>
              <label>
                LinkedIn URL
                <input maxLength={500} value={linkedinUrl} onChange={(e) => setLinkedinUrl(e.target.value)} />
              </label>
            </div>
            <button type="submit" className="secondary" disabled={busy}>
              Add contact
            </button>
          </form>
        </div>
      </ProfileCard>
    </section>
  );
}
