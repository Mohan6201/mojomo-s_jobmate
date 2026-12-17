'use client';

import { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Copy, KeyRound, Lock, ShieldCheck, Trash2, Users } from 'lucide-react';
import { ActionButton, GlassCard, Pill } from '../../components/ui';
import { request, useAction, useLiveResource, useWorkspaceLive } from '../../lib/client';

export default function SecurityPanel() {
  const { live, transport } = useWorkspaceLive();
  const overview = useLiveResource('/api/security/overview', {
    scopes: ['api_tokens', 'owner_secrets', 'sessions', 'security_audit_logs', 'owner', 'org_auth_policy'],
    fallbackInterval: 15000,
  });
  const [tokenName, setTokenName] = useState('Chrome Companion');
  const [newToken, setNewToken] = useState('');
  const [status, setStatus] = useState('');
  const [policyMode, setPolicyMode] = useState('open_google');
  const [allowedDomain, setAllowedDomain] = useState('');
  const [allowedEmailsText, setAllowedEmailsText] = useState('');
  const { busy, error, act } = useAction();

  const data = overview.data;
  const orgPolicy = data?.org_policy;

  useEffect(() => {
    if (!orgPolicy) return;
    setPolicyMode(orgPolicy.mode || 'open_google');
    setAllowedDomain(orgPolicy.allowed_domain || '');
    setAllowedEmailsText((orgPolicy.allowed_emails || []).join('\n'));
  }, [orgPolicy?.mode, orgPolicy?.allowed_domain, JSON.stringify(orgPolicy?.allowed_emails || [])]);

  function savePolicy(e: React.FormEvent) {
    e.preventDefault();
    act(async () => {
      setStatus('');
      const allowedEmails = allowedEmailsText
        .split(/[\n,]+/)
        .map((item) => item.trim())
        .filter(Boolean);
      await request('/api/security/org-policy', 'PUT', {
        mode: policyMode,
        allowed_domain: allowedDomain.trim(),
        allowed_emails: allowedEmails,
      });
      setStatus('Organization Google access policy updated.');
      await overview.refresh();
    });
  }

  function createToken(e: React.FormEvent) {
    e.preventDefault();
    act(async () => {
      setStatus('');
      setNewToken('');
      const created = await request('/api/security/tokens', 'POST', {
        name: tokenName.trim(),
        scopes: ['jobs:ingest', 'profile:read', 'agents:run'],
        expires_days: 90,
      });
      setNewToken(created.token);
      setStatus('Scoped API token generated. Copy it now—it will not be shown again.');
      await overview.refresh();
    });
  }

  const insights = data?.insights;
  const checks = insights?.checks || [];
  const storedProviders = Object.entries(data?.vault?.stored_providers || {});
  const policyLabels: Record<string, string> = {
    open_google: 'Open Google Members',
    domain_only: 'Domain-Restricted SSO',
    invite_only: 'Invite-Only Allowlist',
    owner_only: 'Owner-Only Lock',
  };

  return (
    <GlassCard className="p-6" aria-label="Security and access vault">
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-base font-bold text-[var(--jm-text)]">Security Posture, Organization SSO &amp; Encryption Vault</h3>
            <p className="text-xs text-[var(--jm-muted)]">
              {data?.vault?.algorithm || 'Fernet-SHA256-AEAD'} encrypted secrets, organization Google SSO policy, tenant isolation, and live audit stream.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Pill tone={live ? 'emerald' : 'neutral'}>
            <Activity className="h-3 w-3" /> {live ? `Live (${transport})` : 'Polling 15s'}
          </Pill>
          <Pill tone={(insights?.posture_score ?? 100) >= 85 ? 'emerald' : 'amber'}>
            <Lock className="h-3 w-3" /> {insights ? `${insights.posture_score}/100 · ${insights.grade}` : 'Vault Active'}
          </Pill>
        </div>
      </div>

      {(error || overview.loadError) && (
        <p role="alert" className="mb-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error || overview.loadError}
        </p>
      )}
      {status && (
        <p role="status" className="mb-3 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {status}
        </p>
      )}

      {!!checks.length && (
        <div className="mb-5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <strong className="text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
              Real-Time Security Insights &amp; Compliance Checks
            </strong>
            <span className="text-xs text-[var(--jm-muted)]">
              Account: <code className="text-[var(--jm-text)]">{insights?.owner_guard?.email || '—'}</code> ({insights?.owner_guard?.role || 'member'}) · {insights?.owner_guard?.google_audience_mode}
            </span>
          </div>
          <div className="grid gap-2.5 md:grid-cols-2">
            {checks.map((chk: any) => (
              <div
                key={chk.id}
                className="flex items-start gap-2.5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] p-3 text-xs"
              >
                {chk.status === 'pass' ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                ) : (
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                )}
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <strong className="text-[var(--jm-text)]">{chk.label}</strong>
                    <Pill tone={chk.status === 'pass' ? 'emerald' : 'amber'}>{chk.status}</Pill>
                  </div>
                  <p className="mt-1 leading-relaxed text-[11px] text-[var(--jm-muted)]">{chk.summary}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {orgPolicy && (
        <div className="mb-5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h4 className="flex items-center gap-2 text-sm font-semibold text-[var(--jm-text)]">
              <Users className="h-4 w-4 text-emerald-400" /> Organization Google SSO Policy &amp; Members
            </h4>
            <div className="flex items-center gap-2">
              <Pill tone={orgPolicy.mode === 'owner_only' ? 'amber' : 'emerald'}>
                {policyLabels[orgPolicy.mode] || orgPolicy.mode}
              </Pill>
              <Pill tone={orgPolicy.is_admin ? 'lime' : 'neutral'}>
                {orgPolicy.is_admin ? 'Admin' : 'Member'}
              </Pill>
            </div>
          </div>

          {orgPolicy.is_admin ? (
            <div className="grid gap-4 lg:grid-cols-2">
              <form onSubmit={savePolicy} className="space-y-3 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] p-3 text-xs">
                <label className="block space-y-1">
                  <span className="font-semibold text-[var(--jm-text)]">Google Sign-In Provisioning Mode</span>
                  <select
                    value={policyMode}
                    onChange={(e) => setPolicyMode(e.target.value)}
                    className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
                  >
                    <option value="open_google">Open Google SSO — Any verified Google user gets a private workspace</option>
                    <option value="domain_only">Organization Domain — Restrict to @domain Google Workspace accounts</option>
                    <option value="invite_only">Invite-Only Allowlist — Restrict to approved email addresses</option>
                    <option value="owner_only">Owner-Only Lock — Single administrator access only</option>
                  </select>
                </label>

                {policyMode === 'domain_only' && (
                  <label className="block space-y-1">
                    <span className="font-semibold text-[var(--jm-text)]">Allowed Google Workspace Domain</span>
                    <input
                      required
                      value={allowedDomain}
                      onChange={(e) => setAllowedDomain(e.target.value)}
                      placeholder="company.com"
                      className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
                    />
                  </label>
                )}

                {policyMode === 'invite_only' && (
                  <label className="block space-y-1">
                    <span className="font-semibold text-[var(--jm-text)]">Approved Member Emails (comma or newline separated)</span>
                    <textarea
                      rows={3}
                      value={allowedEmailsText}
                      onChange={(e) => setAllowedEmailsText(e.target.value)}
                      placeholder={'member1@company.com\nmember2@gmail.com'}
                      className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 font-mono text-xs text-[var(--jm-text)]"
                    />
                  </label>
                )}

                <div className="flex items-center justify-between gap-2 pt-1">
                  <span className="text-[11px] text-[var(--jm-muted)]">
                    Every member gets isolated resumes, secrets, matches &amp; dry runs.
                  </span>
                  <ActionButton size="sm" type="submit" loading={busy}>
                    Save access policy
                  </ActionButton>
                </div>
              </form>

              <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] p-3 text-xs">
                <div className="mb-2 flex items-center justify-between">
                  <strong className="text-[var(--jm-text)]">Provisioned Members ({orgPolicy.members?.length ?? 0})</strong>
                  <span className="text-[11px] text-[var(--jm-muted)]">Tenant-isolated workspaces</span>
                </div>
                <ul className="max-h-44 space-y-1.5 overflow-y-auto">
                  {(orgPolicy.members || []).map((m: any) => (
                    <li
                      key={m.id}
                      className="flex items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate font-medium text-[var(--jm-text)]">{m.email}</span>
                          <Pill tone={m.role === 'admin' ? 'lime' : 'neutral'}>{m.role}</Pill>
                          {m.google_linked && <Pill tone="emerald">Google</Pill>}
                        </div>
                        <p className="mt-0.5 text-[10px] text-[var(--jm-muted)]">
                          Workspace #{m.id} · Joined {m.created_at ? new Date(m.created_at).toLocaleDateString() : 'Active'}
                        </p>
                      </div>
                      {m.id !== 1 && (
                        <button
                          type="button"
                          disabled={busy}
                          aria-label={`Remove member ${m.email}`}
                          onClick={() =>
                            act(async () => {
                              await request(`/api/security/members/${m.id}`, 'DELETE');
                              setStatus(`Removed workspace member ${m.email}.`);
                              await overview.refresh();
                            })
                          }
                          className="rounded-lg p-1.5 text-[var(--jm-muted)] hover:bg-rose-500/15 hover:text-rose-300"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : (
            <p className="text-xs text-[var(--jm-muted)]">
              Access policy <strong className="text-[var(--jm-text)]">{policyLabels[orgPolicy.mode] || orgPolicy.mode}</strong>
              {orgPolicy.allowed_domain ? ` (@${orgPolicy.allowed_domain})` : ''} is managed by your workspace administrator. Your resumes, vault secrets, and applications are strictly isolated to your workspace.
            </p>
          )}
        </div>
      )}

      {newToken && (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-lime-400/40 bg-lime-400/10 px-4 py-3">
          <code className="break-all font-mono text-xs text-lime-200">{newToken}</code>
          <ActionButton
            size="sm"
            variant="secondary"
            type="button"
            onClick={() => navigator.clipboard?.writeText(newToken)}
          >
            <Copy className="h-3.5 w-3.5" /> Copy token
          </ActionButton>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <div className="space-y-4">
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
            <div className="mb-3 flex items-center justify-between">
              <h4 className="flex items-center gap-2 text-sm font-semibold text-[var(--jm-text)]">
                <KeyRound className="h-4 w-4 text-lime-400" /> Scoped API Tokens
              </h4>
              <span className="text-xs text-[var(--jm-muted)]">{data?.tokens?.length ?? 0} active</span>
            </div>
            <form onSubmit={createToken} className="mb-3 flex flex-wrap gap-2">
              <input
                required
                maxLength={80}
                value={tokenName}
                onChange={(e) => setTokenName(e.target.value)}
                placeholder="Token label (e.g. Chrome Extension)"
                className="flex-1 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
              />
              <ActionButton size="sm" type="submit" loading={busy}>
                Mint token
              </ActionButton>
            </form>
            <ul className="space-y-2">
              {(data?.tokens || []).map((tok: any) => (
                <li
                  key={tok.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2 text-xs"
                >
                  <div>
                    <strong className="text-[var(--jm-text)]">{tok.name}</strong>{' '}
                    <code className="text-[var(--jm-muted)]">{tok.token_prefix}…</code>
                    <p className="text-[11px] text-[var(--jm-muted)]">
                      {(tok.scopes || []).join(', ')}
                      {tok.last_used_at ? ` · Used ${new Date(tok.last_used_at).toLocaleDateString()}` : ' · Never used'}
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    aria-label={`Revoke ${tok.name}`}
                    onClick={() =>
                      act(async () => {
                        await request(`/api/security/tokens/${tok.id}`, 'DELETE');
                        setStatus(`Revoked token "${tok.name}".`);
                        await overview.refresh();
                      })
                    }
                    className="rounded-lg p-1.5 text-[var(--jm-muted)] hover:bg-rose-500/15 hover:text-rose-300"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          </div>

          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
            <div className="mb-2 flex items-center justify-between">
              <h4 className="text-sm font-semibold text-[var(--jm-text)]">Encrypted Vault Inventory</h4>
              <span className="text-xs text-[var(--jm-muted)]">{storedProviders.length} stored</span>
            </div>
            <ul className="space-y-1.5 text-xs">
              {storedProviders.map(([provider, info]: [string, any]) => (
                <li
                  key={provider}
                  className="flex items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2"
                >
                  <div className="min-w-0">
                    <strong className="font-mono text-[var(--jm-text)]">{provider}</strong>
                    <p className="truncate text-[11px] text-[var(--jm-muted)]">{info?.masked_hint || 'Encrypted payload'}</p>
                  </div>
                  <Pill tone="emerald">AEAD</Pill>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h4 className="text-sm font-semibold text-[var(--jm-text)]">
              Active Browser Sessions ({data?.sessions?.length ?? 0})
            </h4>
            {(data?.sessions?.length ?? 0) > 1 && (
              <ActionButton
                size="sm"
                variant="danger"
                type="button"
                loading={busy}
                onClick={() =>
                  act(async () => {
                    const res = await request('/api/security/sessions/revoke-others', 'POST');
                    setStatus(`Signed out ${res.revoked} other browser session(s).`);
                    await overview.refresh();
                  })
                }
              >
                Revoke others
              </ActionButton>
            )}
          </div>
          <ul className="space-y-2">
            {(data?.sessions || []).map((s: any, idx: number) => (
              <li
                key={s.session_id || idx}
                className="flex items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2 text-xs"
              >
                <div>
                  <span className="font-mono text-[var(--jm-text)]">sess_{s.session_id}</span>{' '}
                  {s.is_current && <Pill tone="lime">Current</Pill>}{' '}
                  <Pill tone={s.auth_method === 'google' ? 'emerald' : 'neutral'}>{s.auth_method || 'password'}</Pill>
                  <p className="mt-0.5 text-[11px] text-[var(--jm-muted)]">
                    Expires {new Date(s.expires_at).toLocaleString()}
                  </p>
                </div>
                {!s.is_current && (
                  <button
                    type="button"
                    disabled={busy}
                    aria-label={`Revoke session ${s.session_id}`}
                    onClick={() =>
                      act(async () => {
                        await request(`/api/security/sessions/${s.session_id}`, 'DELETE');
                        setStatus(`Revoked session sess_${s.session_id}.`);
                        await overview.refresh();
                      })
                    }
                    className="rounded-lg p-1.5 text-[var(--jm-muted)] hover:bg-rose-500/15 hover:text-rose-300"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </li>
            ))}
          </ul>

          <div className="mb-2 mt-4 flex items-center justify-between">
            <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
              Live Security Audit Stream
            </h4>
            <span className="text-[11px] text-[var(--jm-muted)]">Latest {Math.min(15, (data?.audit_logs || []).length)} events</span>
          </div>
          <ul className="max-h-60 space-y-1.5 overflow-y-auto text-xs">
            {(data?.audit_logs || []).slice(0, 15).map((ev: any) => (
              <li
                key={ev.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-2"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <Pill tone={ev.status === 'ok' ? 'emerald' : 'rose'}>{ev.status || 'ok'}</Pill>
                    <span className="truncate font-mono text-[11px] text-[var(--jm-text)]">{ev.event_type}</span>
                  </div>
                  {ev.ip_hint && (
                    <p className="mt-0.5 truncate text-[10px] text-[var(--jm-muted)]">{ev.ip_hint}</p>
                  )}
                </div>
                <span className="shrink-0 text-[11px] text-[var(--jm-muted)]">
                  {new Date(ev.created_at).toLocaleTimeString()}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </GlassCard>
  );
}
