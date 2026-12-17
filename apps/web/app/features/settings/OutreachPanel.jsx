import { useState } from 'react';
import { Clock, Copy, Mail, Sparkles, UserPlus } from 'lucide-react';
import { ActionButton, GlassCard, Pill } from '../../components/ui';
import { label, request, useAction, useLiveResource } from '../../lib/client';
import { Badge, EmptyState, Feedback, PanelBar } from '../../components/workspace-ui';

const TONES = [
  ['warm', 'Warm'],
  ['concise', 'Concise'],
  ['formal', 'Professional'],
  ['confident', 'Confident'],
];

export default function OutreachPanel({ defaultTone = 'formal' }) {
  const { items, loadError, refresh } = useLiveResource('/api/outreach?limit=50', {
    key: 'drafts',
    scopes: ['outreach_drafts'],
    fallbackInterval: 20000,
  });
  const followUps = useLiveResource('/api/outreach/follow-ups', {
    scopes: ['tracked_applications', 'outreach_drafts'],
    fallbackInterval: 30000,
  });
  const [tone, setTone] = useState(defaultTone);
  const [company, setCompany] = useState('');
  const [roleTitle, setRoleTitle] = useState('');
  const [recipientName, setRecipientName] = useState('');
  const [channel, setChannel] = useState('email');
  const [liCompany, setLiCompany] = useState('');
  const [liRole, setLiRole] = useState('');
  const [liName, setLiName] = useState('');
  const [liPersona, setLiPersona] = useState('Technical Recruiter');
  const [liPurpose, setLiPurpose] = useState('recruiter_reply');
  const [liIncoming, setLiIncoming] = useState('');
  const [liResult, setLiResult] = useState(null);
  const [sendTarget, setSendTarget] = useState({});
  const [status, setStatus] = useState('');
  const [selectedTpl, setSelectedTpl] = useState('');
  const { busy, error, act } = useAction();
  const prebuiltQuery = `/api/outreach/prebuilt-templates?company=${encodeURIComponent(company.trim() || liCompany.trim())}&role_title=${encodeURIComponent(roleTitle.trim() || liRole.trim())}&recipient_name=${encodeURIComponent(recipientName.trim() || liName.trim())}`;
  const prebuilt = useLiveResource(prebuiltQuery, {
    scopes: ['profile_revisions', 'preferences'],
    fallbackInterval: 60000,
  });

  function createDraft(event) {
    event.preventDefault();
    act(async () => {
      setStatus('');
      await request('/api/outreach', 'POST', {
        company: company.trim(),
        role_title: roleTitle.trim(),
        recipient_name: recipientName.trim(),
        recipient_channel: channel,
        tone,
      });
      setCompany('');
      setRoleTitle('');
      setRecipientName('');
      setStatus('Outreach draft created using your approved profile.');
      await refresh();
    });
  }

  async function copyDraft(draft) {
    try {
      await navigator.clipboard.writeText(
        (draft.subject ? `Subject: ${draft.subject}\n\n` : '') + draft.body
      );
      setStatus(`Copied draft for ${draft.company}.`);
    } catch {
      setStatus('Select the draft text to copy it.');
    }
  }

  return (
    <section className="card settings-section-card" aria-label="Outreach drafts">
      <PanelBar
        title="Outreach drafts"
        description="Create and track recruiter or referral messages grounded in your approved profile."
      />
      <Feedback error={error || loadError} status={status} />

      <GlassCard className="mb-4 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <UserPlus className="h-4 w-4 text-emerald-400" />
            <strong className="text-sm text-[var(--jm-text)]">LinkedIn Recruiter Auto-Reply &amp; Connection Pack</strong>
          </div>
          {liResult?.model && <Pill tone="lime">Model: {liResult.model}</Pill>}
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <input
            value={liCompany}
            onChange={(e) => setLiCompany(e.target.value)}
            placeholder="Company (e.g. Cloudflare)"
            className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
          />
          <input
            value={liRole}
            onChange={(e) => setLiRole(e.target.value)}
            placeholder="Role (e.g. Senior DevOps Engineer)"
            className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
          />
          <input
            value={liName}
            onChange={(e) => setLiName(e.target.value)}
            placeholder="Recruiter / hiring manager name"
            className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
          />
          <div className="grid grid-cols-2 gap-2">
            <select
              value={liPersona}
              onChange={(e) => setLiPersona(e.target.value)}
              className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
            >
              <option>Technical Recruiter</option>
              <option>Hiring Manager</option>
              <option>Senior Engineer Peer</option>
              <option>Founder / Lead</option>
            </select>
            <select
              value={liPurpose}
              onChange={(e) => setLiPurpose(e.target.value)}
              className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
            >
              <option value="recruiter_reply">Recruiter Auto-Reply</option>
              <option value="connection_request">Grow Connections</option>
              <option value="referral_ask">Referral Ask</option>
              <option value="follow_up">72h Follow-Up</option>
            </select>
          </div>
        </div>
        <textarea
          rows={3}
          value={liIncoming}
          onChange={(e) => setLiIncoming(e.target.value)}
          placeholder="Optional: paste recruiter LinkedIn DM / InMail message to draft a tailored reply…"
          className="mt-2 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
        />
        <div className="mt-2 flex flex-wrap gap-2">
          <ActionButton
            size="sm"
            type="button"
            loading={busy}
            disabled={!liCompany.trim()}
            onClick={() =>
              act(async () => {
                setStatus('');
                const res = await request('/api/outreach/connection-pack', 'POST', {
                  company: liCompany.trim(),
                  role_title: liRole.trim(),
                  recipient_name: liName.trim(),
                  recipient_role: liPersona,
                  purpose: liPurpose,
                  incoming_message: liIncoming.trim(),
                  tone,
                  save_draft: true,
                });
                setLiResult(res);
                setStatus(`Generated LinkedIn pack & saved DM draft for ${liCompany.trim()}.`);
                await refresh();
              })
            }
          >
            <Sparkles className="h-3.5 w-3.5" /> Generate LinkedIn Pack
          </ActionButton>
        </div>

        {liResult && (
          <div className="mt-3 space-y-2 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs">
            <div className="flex items-center justify-between gap-2">
              <strong className="text-[var(--jm-text)]">Connection Invite Note</strong>
              <div className="flex items-center gap-2">
                <Pill tone="emerald">{liResult.connection_note_chars}/300 chars</Pill>
                <ActionButton
                  size="sm"
                  variant="secondary"
                  type="button"
                  onClick={() => navigator.clipboard?.writeText(liResult.connection_note)}
                >
                  <Copy className="h-3 w-3" /> Copy invite
                </ActionButton>
              </div>
            </div>
            <p className="text-[var(--jm-text)]">{liResult.connection_note}</p>
            <div className="border-t border-[var(--jm-border)] pt-2">
              <div className="mb-1 flex items-center justify-between">
                <strong className="text-[var(--jm-text)]">LinkedIn DM / Recruiter Reply</strong>
                <ActionButton
                  size="sm"
                  variant="secondary"
                  type="button"
                  onClick={() => navigator.clipboard?.writeText(liResult.dm_reply)}
                >
                  <Copy className="h-3 w-3" /> Copy reply
                </ActionButton>
              </div>
              <p className="whitespace-pre-wrap text-[var(--jm-muted)]">{liResult.dm_reply}</p>
            </div>
          </div>
        )}
      </GlassCard>

      {(!!followUps.data?.stale_applications?.length || !!followUps.data?.stale_outreach?.length) && (
        <GlassCard className="mb-4 p-4">
          <h4 className="mb-2 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-amber-400">
            <Clock className="h-3.5 w-3.5" /> 72-Hour Follow-Up Queue
          </h4>
          <div className="space-y-2 text-xs">
            {followUps.data.stale_applications.map((app) => (
              <div key={app.id} className="flex items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2">
                <span className="text-[var(--jm-text)]">{app.title} · {app.company} ({label(app.state)})</span>
                <ActionButton
                  size="sm"
                  variant="secondary"
                  type="button"
                  onClick={() => {
                    setLiCompany(app.company);
                    setLiRole(app.title);
                    setLiPurpose('follow_up');
                  }}
                >
                  Draft follow-up
                </ActionButton>
              </div>
            ))}
          </div>
        </GlassCard>
      )}

      <GlassCard className="mb-4 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Mail className="h-4 w-4 text-emerald-400" />
            <strong className="text-sm text-[var(--jm-text)]">Prebuilt Recruiter Reply &amp; Email Playbooks</strong>
          </div>
          <Pill tone="emerald">Auto-personalized from Profile</Pill>
        </div>
        <div className="grid gap-2.5 md:grid-cols-2 lg:grid-cols-3">
          {(prebuilt.data?.templates || []).map((tpl) => {
            const expanded = selectedTpl === tpl.id;
            return (
              <div
                key={tpl.id}
                className="flex flex-col justify-between rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs"
              >
                <div>
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <strong className="text-[var(--jm-text)]">{tpl.title}</strong>
                    <Pill tone="neutral">{tpl.category}</Pill>
                  </div>
                  <p className="text-[11px] text-[var(--jm-muted)]">{tpl.description}</p>
                  {expanded && (
                    <div className="mt-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] p-2.5 text-[11px]">
                      <div className="mb-1 font-semibold text-[var(--jm-text)]">{tpl.subject}</div>
                      <pre className="whitespace-pre-wrap font-sans text-[var(--jm-muted)]">{tpl.body}</pre>
                    </div>
                  )}
                </div>
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    type="button"
                    onClick={() => setSelectedTpl(expanded ? '' : tpl.id)}
                  >
                    {expanded ? 'Hide preview' : 'Preview'}
                  </ActionButton>
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    type="button"
                    onClick={async () => {
                      await navigator.clipboard?.writeText(`Subject: ${tpl.subject}\n\n${tpl.body}`);
                      setStatus(`Copied "${tpl.title}" email template.`);
                    }}
                  >
                    <Copy className="h-3 w-3" /> Copy
                  </ActionButton>
                  <ActionButton
                    size="sm"
                    type="button"
                    loading={busy}
                    onClick={() =>
                      act(async () => {
                        await request('/api/outreach', 'POST', {
                          company: company.trim() || liCompany.trim() || 'Target Company',
                          role_title: roleTitle.trim() || liRole.trim() || 'Target Role',
                          recipient_name: recipientName.trim() || liName.trim(),
                          recipient_channel: 'email',
                          tone,
                          subject: tpl.subject,
                          body: tpl.body,
                        });
                        setStatus(`Saved "${tpl.title}" to your outreach drafts.`);
                        await refresh();
                      })
                    }
                  >
                    Save Draft
                  </ActionButton>
                </div>
              </div>
            );
          })}
        </div>
      </GlassCard>

      <form onSubmit={createDraft}>
        <div className="form-pair">
          <label>
            Role
            <input
              required
              maxLength={220}
              value={roleTitle}
              onChange={(e) => setRoleTitle(e.target.value)}
              placeholder="e.g. Senior DevOps Engineer"
            />
          </label>
          <label>
            Company
            <input
              required
              maxLength={220}
              value={company}
              onChange={(e) => setCompany(e.target.value)}
              placeholder="e.g. GitLab"
            />
          </label>
        </div>
        <div className="form-pair">
          <label>
            Recipient name (optional)
            <input
              maxLength={160}
              value={recipientName}
              onChange={(e) => setRecipientName(e.target.value)}
              placeholder="e.g. Priya Nair"
            />
          </label>
          <label>
            Channel
            <select value={channel} onChange={(e) => setChannel(e.target.value)}>
              <option value="email">Email</option>
              <option value="linkedin">LinkedIn</option>
              <option value="other">Other</option>
            </select>
          </label>
        </div>
        <label>
          Writing style
          <select name="outreach_tone" value={tone} onChange={(e) => setTone(e.target.value)}>
            {TONES.map(([value, title]) => (
              <option key={value} value={value}>
                {title}
              </option>
            ))}
          </select>
        </label>
        <div>
          <button type="submit" className="secondary" disabled={busy}>
            Generate &amp; save draft
          </button>
        </div>
      </form>

      {items === null && !loadError && <p role="status">Loading outreach drafts…</p>}
      {items?.length === 0 && (
        <EmptyState icon="outreach" title="No outreach drafts yet">
          Generate a draft above or from an application’s detail page.
        </EmptyState>
      )}
      {!!items?.length && (
        <div className="cards">
          {items.map((draft) => (
            <article key={draft.id} className="inline-panel">
              <PanelBar
                title={`${draft.role_title} · ${draft.company}`}
                description={[
                  draft.recipient_name || 'No recipient named',
                  label(draft.recipient_channel),
                  label(draft.tone),
                ].join(' · ')}
              >
                <Badge value={draft.status} />
              </PanelBar>
              {draft.subject && <p className="subtle">Subject: {draft.subject}</p>}
              <blockquote className="draft-quote">{draft.body}</blockquote>
              <div className="toolbar">
                <button type="button" className="secondary" onClick={() => copyDraft(draft)}>
                  Copy draft
                </button>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      const res = await request(`/api/outreach/${draft.id}/polish`, 'POST');
                      setStatus(`Elevated draft using ${res.model}.`);
                      await refresh();
                    })
                  }
                >
                  Polish with AI
                </button>
                {draft.status !== 'sent' && draft.recipient_channel === 'email' && (
                  <>
                    <input
                      type="email"
                      value={sendTarget[draft.id] || ''}
                      onChange={(e) => setSendTarget({ ...sendTarget, [draft.id]: e.target.value })}
                      placeholder="Recruiter email to send via Gmail…"
                    />
                    <button
                      type="button"
                      className="secondary"
                      disabled={busy || !(sendTarget[draft.id] || '').trim()}
                      onClick={() =>
                        act(async () => {
                          setStatus('');
                          await request(`/api/outreach/${draft.id}/send`, 'POST', {
                            recipient_email: (sendTarget[draft.id] || '').trim(),
                          });
                          setStatus(`Sent outreach email to ${sendTarget[draft.id]} via Gmail.`);
                          await refresh();
                        })
                      }
                    >
                      Send via Gmail
                    </button>
                  </>
                )}
                {draft.status !== 'sent' && (
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() =>
                      act(async () => {
                        setStatus('');
                        await request(`/api/outreach/${draft.id}`, 'PATCH', { status: 'sent' });
                        setStatus(`Marked outreach to ${draft.company} as sent.`);
                        await refresh();
                      })
                    }
                  >
                    Mark sent
                  </button>
                )}
                <button
                  type="button"
                  className="quiet"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      setStatus('');
                      await request(`/api/outreach/${draft.id}`, 'DELETE');
                      setStatus('Outreach draft deleted.');
                      await refresh();
                    })
                  }
                >
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
