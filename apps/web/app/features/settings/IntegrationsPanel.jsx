'use client';

import { useState } from 'react';
import { Bot, Mail, MessageCircle, RefreshCw, Send, Sparkles } from 'lucide-react';
import { ActionButton, GlassCard, Pill } from '../../components/ui';
import { request, useAction, useLiveResource } from '../../lib/client';

export default function IntegrationsPanel() {
  const { data, loadError, refresh } = useLiveResource('/api/integrations', {
    scopes: ['owner', 'job_boards', 'ingestion_status', 'application_dry_runs', 'outreach_drafts', 'owner_secrets', 'worker_telemetry'],
    fallbackInterval: 20000,
  });
  const deliveries = useLiveResource('/api/channels/deliveries', {
    scopes: ['notification_deliveries', 'job_alerts_inbox'],
    fallbackInterval: 25000,
  });
  const { busy, error, act } = useAction();
  const [status, setStatus] = useState('');

  // LLM form
  const [llmProvider, setLlmProvider] = useState('gemini');
  const [llmModel, setLlmModel] = useState('');
  const [llmKey, setLlmKey] = useState('');
  const [llmBaseUrl, setLlmBaseUrl] = useState('');
  const [llmLocalMsg, setLlmLocalMsg] = useState('');
  const [llmLocalErr, setLlmLocalErr] = useState('');

  // Telegram form
  const [tgToken, setTgToken] = useState('');

  // WhatsApp form
  const [waMode, setWaMode] = useState('meta_cloud');
  const [waTo, setWaTo] = useState('');
  const [waPhoneId, setWaPhoneId] = useState('');
  const [waAccess, setWaAccess] = useState('');
  const [waSid, setWaSid] = useState('');
  const [waTwilioToken, setWaTwilioToken] = useState('');
  const [waFrom, setWaFrom] = useState('');

  // Gmail OAuth & App Password form
  const [gmEmail, setGmEmail] = useState('');
  const [gmPw, setGmPw] = useState('');
  const [gmClientId, setGmClientId] = useState('');
  const [gmClientSecret, setGmClientSecret] = useState('');
  const [showOAuthSetup, setShowOAuthSetup] = useState(false);

  // Adzuna India, SerpApi Google Jobs & Referral Channel Importer
  const [adzunaId, setAdzunaId] = useState('');
  const [adzunaKey, setAdzunaKey] = useState('');
  const [serpKey, setSerpKey] = useState('');
  const [refText, setRefText] = useState('');
  const [refSource, setRefSource] = useState('whatsapp_referral');

  return (
    <GlassCard className="p-6" aria-label="Integrations and AI connectors">
      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-base font-bold text-[var(--jm-text)]">AI Agents, Channels &amp; Live Integrations</h3>
          <p className="text-xs text-[var(--jm-muted)]">
            Connect your LLM engine, Telegram bot, WhatsApp Cloud/Twilio alerts, Gmail alert watcher, and Chrome Companion.
          </p>
        </div>
        {data && (
          <div className="flex flex-wrap gap-2">
            <Pill tone="emerald">{data.ingestion.active_jobs} live jobs</Pill>
            <Pill tone={data.llm?.configured ? 'lime' : 'neutral'}>
              {data.llm?.configured ? `LLM: ${data.llm.provider}/${data.llm.model}` : 'LLM: Deterministic fallback'}
            </Pill>
          </div>
        )}
      </div>

      {(error || loadError) && (
        <p role="alert" className="mb-4 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error || loadError}
        </p>
      )}
      {status && (
        <p role="status" className="mb-4 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {status}
        </p>
      )}

      {!data && !loadError && <p className="text-xs text-[var(--jm-muted)]">Checking integration status…</p>}

      {data && (
        <div className="grid gap-4 lg:grid-cols-2">
          {/* 1. AI Multi-Agent LLM Engine */}
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-lime-400" />
                <strong className="text-sm text-[var(--jm-text)]">AI Multi-Agent Engine (LLM Vault)</strong>
              </div>
              <Pill tone={data.llm?.configured ? 'lime' : 'amber'}>
                {data.llm?.configured ? `${data.llm.provider} connected` : 'Fallback mode'}
              </Pill>
            </div>
            <p className="mb-3 text-xs text-[var(--jm-muted)]">
              {data.llm?.configured
                ? `Active: ${data.llm.masked_hint || `${data.llm.provider}/${data.llm.model}`}`
                : 'Runs deterministically by default. Add Gemini, Groq, OpenAI, Anthropic, or Ollama for deeper AI reasoning.'}
            </p>
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={llmProvider}
                  onChange={(e) => setLlmProvider(e.target.value)}
                  className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                >
                  <option value="gemini">Google Gemini (Gemini 4 Hydrogen)</option>
                  <option value="groq">Groq (Llama 3.3)</option>
                  <option value="openai">OpenAI</option>
                  <option value="openrouter">OpenRouter</option>
                  <option value="anthropic">Anthropic Claude</option>
                  <option value="ollama">Local Ollama</option>
                  <option value="openai_compatible">OpenAI-Compatible</option>
                </select>
                <input
                  value={llmModel}
                  onChange={(e) => setLlmModel(e.target.value)}
                  placeholder={`Default: ${data.llm?.default_models?.[llmProvider] || (llmProvider === 'gemini' ? 'gemini-4-hydrogen' : 'provider default')}`}
                  className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                />
              </div>
              {llmProvider !== 'ollama' ? (
                <input
                  type="password"
                  value={llmKey}
                  onChange={(e) => setLlmKey(e.target.value)}
                  placeholder="Paste API key (encrypted with Fernet)"
                  className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                />
              ) : (
                <input
                  value={llmBaseUrl}
                  onChange={(e) => setLlmBaseUrl(e.target.value)}
                  placeholder="http://host.docker.internal:11434/v1"
                  className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                />
              )}
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  size="sm"
                  type="button"
                  loading={busy}
                  disabled={llmProvider !== 'ollama' && !llmKey.trim()}
                  onClick={() =>
                    act(async () => {
                      setLlmLocalErr('');
                      setLlmLocalMsg('');
                      try {
                        const res = await request('/api/channels/llm', 'PUT', {
                          provider: llmProvider,
                          model: llmModel.trim(),
                          api_key: llmKey.trim(),
                          base_url: llmBaseUrl.trim(),
                        });
                        setLlmKey('');
                        const okText = `Verified & encrypted ${res.verified_with}.`;
                        setStatus(okText);
                        setLlmLocalMsg(okText);
                        await refresh();
                      } catch (err) {
                        setLlmLocalErr(err.message || 'Could not save API key.');
                        throw err;
                      }
                    })
                  }
                >
                  {busy ? 'Verifying & saving…' : 'Verify & Save Key'}
                </ActionButton>
                <ActionButton
                  size="sm"
                  variant="secondary"
                  type="button"
                  loading={busy}
                  disabled={llmProvider !== 'ollama' && !llmKey.trim()}
                  onClick={() =>
                    act(async () => {
                      setLlmLocalErr('');
                      setLlmLocalMsg('');
                      try {
                        const res = await request('/api/channels/llm', 'PUT', {
                          provider: llmProvider,
                          model: llmModel.trim(),
                          api_key: llmKey.trim(),
                          base_url: llmBaseUrl.trim(),
                          skip_verify: true,
                        });
                        setLlmKey('');
                        const okText = `Encrypted & saved ${res.verified_with}.`;
                        setStatus(okText);
                        setLlmLocalMsg(okText);
                        await refresh();
                      } catch (err) {
                        setLlmLocalErr(err.message || 'Could not save API key.');
                        throw err;
                      }
                    })
                  }
                >
                  Save Key Directly
                </ActionButton>
                {data.llm?.configured && (
                  <>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          setLlmLocalErr('');
                          setLlmLocalMsg('');
                          try {
                            const res = await request('/api/channels/llm/test', 'POST', {});
                            const okText = `Live check passed via ${res.model_used}.`;
                            setStatus(okText);
                            setLlmLocalMsg(okText);
                          } catch (err) {
                            setLlmLocalErr(err.message || 'Live check failed.');
                            throw err;
                          }
                        })
                      }
                    >
                      Test Connection
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="ghost"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          await request('/api/channels/llm', 'DELETE');
                          setLlmLocalErr('');
                          setLlmLocalMsg('Removed LLM key from vault.');
                          setStatus('Removed LLM key from vault.');
                          await refresh();
                        })
                      }
                    >
                      Disconnect
                    </ActionButton>
                  </>
                )}
              </div>
              {llmLocalErr && (
                <p role="alert" className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-300">
                  {llmLocalErr}
                </p>
              )}
              {llmLocalMsg && (
                <p role="status" className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1.5 text-xs text-emerald-300">
                  {llmLocalMsg}
                </p>
              )}
            </div>
          </div>

          {/* 2. Telegram Bot */}
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Send className="h-4 w-4 text-sky-400" />
                <strong className="text-sm text-[var(--jm-text)]">Telegram Instant Radar</strong>
              </div>
              <Pill tone={data.telegram?.paired ? 'emerald' : data.telegram?.configured ? 'amber' : 'neutral'}>
                {data.telegram?.paired
                  ? `@${data.telegram.bot_username} paired`
                  : data.telegram?.configured
                    ? 'Awaiting /start pair'
                    : 'Not connected'}
              </Pill>
            </div>
            {data.telegram?.configured && !data.telegram?.paired && (
              <p className="mb-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-xs text-amber-200">
                Send <code>/start {data.telegram.pair_code}</code> to @{data.telegram.bot_username}, then click Detect Pair.
              </p>
            )}
            <div className="space-y-2">
              <input
                type="password"
                value={tgToken}
                onChange={(e) => setTgToken(e.target.value)}
                placeholder={data.telegram?.configured ? 'Update @BotFather token…' : 'Paste @BotFather bot token'}
                className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
              />
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  size="sm"
                  type="button"
                  loading={busy}
                  disabled={!tgToken.trim()}
                  onClick={() =>
                    act(async () => {
                      const res = await request('/api/channels/telegram', 'PUT', {
                        bot_token: tgToken.trim(),
                      });
                      setTgToken('');
                      setStatus(`Telegram bot @${res.bot_username} saved.`);
                      await refresh();
                    })
                  }
                >
                  Save Bot Token
                </ActionButton>
                {data.telegram?.configured && (
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    type="button"
                    loading={busy}
                    onClick={() =>
                      act(async () => {
                        await request('/api/channels/telegram/sync-pair', 'POST');
                        setStatus('Telegram chat paired successfully.');
                        await refresh();
                      })
                    }
                  >
                    Detect /start Pair
                  </ActionButton>
                )}
                {data.telegram?.paired && (
                  <>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          await request('/api/channels/telegram/test', 'POST', {});
                          setStatus('Sent live test alert to Telegram.');
                          await deliveries.refresh();
                        })
                      }
                    >
                      Send Test Alert
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          const res = await request('/api/channels/telegram/sync-actions', 'POST');
                          setStatus(
                            `Synced Telegram: ${res.processed} handled (${res.saved} saved, ${res.copilot_queued} Copilot, ${res.referrals_ingested ?? 0} referrals).`
                          );
                          await refresh();
                        })
                      }
                    >
                      Sync Actions &amp; Forwards
                    </ActionButton>
                  </>
                )}
                {data.telegram?.configured && (
                  <ActionButton
                    size="sm"
                    variant="ghost"
                    type="button"
                    loading={busy}
                    onClick={() =>
                      act(async () => {
                        await request('/api/channels/telegram', 'DELETE');
                        setStatus('Telegram bot disconnected.');
                        await refresh();
                      })
                    }
                  >
                    Disconnect
                  </ActionButton>
                )}
              </div>
            </div>
          </div>

          {/* 3. Gmail Alert Watcher & Outreach Sender */}
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 text-rose-400" />
                <strong className="text-sm text-[var(--jm-text)]">Gmail Alerts &amp; Google SSO</strong>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <Pill tone={data.google_oauth?.linked ? 'emerald' : data.google_oauth?.configured ? 'sky' : 'neutral'}>
                  {data.google_oauth?.linked
                    ? 'SSO Linked'
                    : data.google_oauth?.configured
                      ? 'SSO Ready'
                      : 'SSO Off'}
                </Pill>
                <Pill tone={data.gmail?.configured ? 'emerald' : 'neutral'}>
                  {data.gmail?.configured
                    ? `${data.gmail.email} (${data.gmail.mode})`
                    : 'Not connected'}
                </Pill>
              </div>
            </div>
            <p className="mb-3 text-xs text-[var(--jm-muted)]">
              Ingested {data.gmail?.alerts_ingested ?? 0} LinkedIn/Naukri alert postings. Connect with one-click Google OAuth in your browser (no password stored).
            </p>
            <div className="space-y-3">
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  size="sm"
                  type="button"
                  loading={busy}
                  onClick={() => {
                    if (data.gmail?.oauth_ready) {
                      act(async () => {
                        const res = await request('/api/channels/gmail/oauth/start', 'POST');
                        window.location.assign(res.url);
                      });
                    } else {
                      setShowOAuthSetup((prev) => !prev);
                    }
                  }}
                >
                  Connect Gmail in Browser (OAuth)
                </ActionButton>
                <ActionButton
                  size="sm"
                  variant="secondary"
                  type="button"
                  loading={busy}
                  onClick={() => {
                    if (data.google_oauth?.configured) {
                      act(async () => {
                        const res = await request('/api/auth/google/start', 'POST');
                        window.location.assign(res.url);
                      });
                    } else if (data.google_oauth?.role === 'admin') {
                      setShowOAuthSetup(true);
                    }
                  }}
                >
                  {data.google_oauth?.linked ? 'Re-verify Google SSO' : 'Link Google Sign-In (SSO)'}
                </ActionButton>
                {data.google_oauth?.role === 'admin' ? (
                  <ActionButton
                    size="sm"
                    variant="ghost"
                    type="button"
                    onClick={() => setShowOAuthSetup((prev) => !prev)}
                  >
                    {showOAuthSetup ? 'Hide OAuth setup' : data.gmail?.oauth_ready ? 'Update OAuth Client' : 'Configure OAuth Client'}
                  </ActionButton>
                ) : (
                  <Pill tone="neutral">Shared OAuth Client · Admin Managed</Pill>
                )}
              </div>

              {showOAuthSetup && data.google_oauth?.role === 'admin' && (
                <div className="space-y-2 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] p-3 text-xs">
                  <p className="text-[var(--jm-muted)]">
                    Configure your Web OAuth Client in{' '}
                    <a href="https://console.cloud.google.com/auth/clients" target="_blank" rel="noreferrer" className="text-emerald-400 underline">
                      Google Auth Clients
                    </a>{' '}
                    with origin <code className="rounded bg-[var(--jm-elevated)] px-1 py-0.5 text-[11px] text-[var(--jm-text)]">http://127.0.0.1:18080</code> and both Redirect URIs (publish Consent Screen to Production with <code className="rounded bg-[var(--jm-elevated)] px-1 py-0.5 text-[11px] text-[var(--jm-text)]">openid email</code> so new members sign in without Test Users):
                  </p>
                  <div className="space-y-1 text-[11px] text-[var(--jm-text)]">
                    <div>
                      SSO:{' '}
                      <code className="rounded bg-[var(--jm-elevated)] px-1.5 py-0.5">
                        http://127.0.0.1:18080/api/auth/google/callback
                      </code>
                    </div>
                    <div>
                      Gmail:{' '}
                      <code className="rounded bg-[var(--jm-elevated)] px-1.5 py-0.5">
                        {data.gmail?.oauth_redirect_uri || 'http://127.0.0.1:18080/api/channels/gmail/oauth/callback'}
                      </code>
                    </div>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <input
                      value={gmClientId}
                      onChange={(e) => setGmClientId(e.target.value)}
                      placeholder="Google OAuth Client ID (…apps.googleusercontent.com)"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                    <input
                      type="password"
                      value={gmClientSecret}
                      onChange={(e) => setGmClientSecret(e.target.value)}
                      placeholder="Google OAuth Client Secret"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                  </div>
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    type="button"
                    loading={busy}
                    disabled={!gmClientId.trim() || !gmClientSecret.trim()}
                    onClick={() =>
                      act(async () => {
                        await request('/api/channels/gmail/oauth/client', 'PUT', {
                          client_id: gmClientId.trim(),
                          client_secret: gmClientSecret.trim(),
                        });
                        setGmClientId('');
                        setGmClientSecret('');
                        setShowOAuthSetup(false);
                        setStatus('Google OAuth client saved encrypted — both Gmail OAuth and Google SSO are now enabled.');
                        await refresh();
                      })
                    }
                  >
                    Save &amp; Enable Browser OAuth
                  </ActionButton>
                </div>
              )}

              <details className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2 text-xs">
                <summary className="cursor-pointer font-medium text-[var(--jm-muted)]">
                  Alternative: Connect manually with a 16-char Gmail App Password
                </summary>
                <div className="mt-2 space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="email"
                      value={gmEmail}
                      onChange={(e) => setGmEmail(e.target.value)}
                      placeholder="your.email@gmail.com"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                    <input
                      type="password"
                      value={gmPw}
                      onChange={(e) => setGmPw(e.target.value)}
                      placeholder="16-char Google App Password"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                  </div>
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    type="button"
                    loading={busy}
                    disabled={!gmEmail.trim() || !gmPw.trim()}
                    onClick={() =>
                      act(async () => {
                        const res = await request('/api/channels/gmail/app-password', 'PUT', {
                          email: gmEmail.trim(),
                          app_password: gmPw.trim(),
                        });
                        setGmPw('');
                        setStatus(`Connected Gmail SMTP/IMAP for ${res.email}.`);
                        await refresh();
                      })
                    }
                  >
                    Save App Password
                  </ActionButton>
                </div>
              </details>

              <div className="flex flex-wrap gap-2">
                {data.gmail?.configured && (
                  <>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          const res = await request('/api/channels/gmail/sync-alerts', 'POST');
                          setStatus(`Processed ${res.messages_processed} alert emails, ingested ${res.jobs_ingested} jobs.`);
                          await refresh();
                          await deliveries.refresh();
                        })
                      }
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> Sync Alerts
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          const res = await request('/api/channels/gmail/sync-inbox', 'POST');
                          const otps = (res.items || []).filter((i) => i.otp_code).map((i) => i.otp_code);
                          setStatus(
                            otps.length
                              ? `Inbox synced (${res.count} items). Verification OTP(s): ${otps.join(', ')}`
                              : `Inbox synced (${res.count} recruiter/application items checked).`
                          );
                          await deliveries.refresh();
                        })
                      }
                    >
                      Sync Inbox &amp; OTPs
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          await request('/api/channels/gmail/test', 'POST', {});
                          setStatus('Sent live test email via Gmail.');
                          await deliveries.refresh();
                        })
                      }
                    >
                      Test Email
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="ghost"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          await request('/api/channels/gmail', 'DELETE');
                          setStatus('Disconnected Gmail connector.');
                          await refresh();
                        })
                      }
                    >
                      Disconnect
                    </ActionButton>
                  </>
                )}
              </div>
            </div>
          </div>

          {/* 4. WhatsApp Alerts */}
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <MessageCircle className="h-4 w-4 text-emerald-400" />
                <strong className="text-sm text-[var(--jm-text)]">WhatsApp Instant Alerts</strong>
              </div>
              <Pill tone={data.whatsapp?.configured ? 'emerald' : 'neutral'}>
                {data.whatsapp?.configured ? `${data.whatsapp.mode} · ${data.whatsapp.to_hint}` : 'Not connected'}
              </Pill>
            </div>
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={waMode}
                  onChange={(e) => setWaMode(e.target.value)}
                  className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                >
                  <option value="meta_cloud">Meta Cloud API</option>
                  <option value="twilio">Twilio WhatsApp</option>
                </select>
                <input
                  value={waTo}
                  onChange={(e) => setWaTo(e.target.value)}
                  placeholder="Recipient E.164 (+9198...)"
                  className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                />
              </div>
              {waMode === 'meta_cloud' ? (
                <div className="grid grid-cols-2 gap-2">
                  <input
                    value={waPhoneId}
                    onChange={(e) => setWaPhoneId(e.target.value)}
                    placeholder="Phone Number ID"
                    className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                  />
                  <input
                    type="password"
                    value={waAccess}
                    onChange={(e) => setWaAccess(e.target.value)}
                    placeholder="Meta Access Token"
                    className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                  />
                </div>
              ) : (
                <div className="grid grid-cols-3 gap-2">
                  <input
                    value={waSid}
                    onChange={(e) => setWaSid(e.target.value)}
                    placeholder="Account SID"
                    className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2 py-1.5 text-xs text-[var(--jm-text)]"
                  />
                  <input
                    type="password"
                    value={waTwilioToken}
                    onChange={(e) => setWaTwilioToken(e.target.value)}
                    placeholder="Auth Token"
                    className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2 py-1.5 text-xs text-[var(--jm-text)]"
                  />
                  <input
                    value={waFrom}
                    onChange={(e) => setWaFrom(e.target.value)}
                    placeholder="From (+1415...)"
                    className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2 py-1.5 text-xs text-[var(--jm-text)]"
                  />
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  size="sm"
                  type="button"
                  loading={busy}
                  disabled={!waTo.trim()}
                  onClick={() =>
                    act(async () => {
                      await request('/api/channels/whatsapp', 'PUT', {
                        mode: waMode,
                        to_number: waTo.trim(),
                        phone_number_id: waPhoneId.trim(),
                        access_token: waAccess.trim(),
                        twilio_sid: waSid.trim(),
                        twilio_token: waTwilioToken.trim(),
                        from_number: waFrom.trim(),
                      });
                      setWaAccess('');
                      setWaTwilioToken('');
                      setStatus('Saved encrypted WhatsApp credentials.');
                      await refresh();
                    })
                  }
                >
                  Save WhatsApp
                </ActionButton>
                {data.whatsapp?.configured && (
                  <>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          await request('/api/channels/whatsapp/test', 'POST', {});
                          setStatus('Sent live WhatsApp test alert.');
                          await deliveries.refresh();
                        })
                      }
                    >
                      Send Test Alert
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="ghost"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          await request('/api/channels/whatsapp', 'DELETE');
                          setStatus('Disconnected WhatsApp.');
                          await refresh();
                        })
                      }
                    >
                      Disconnect
                    </ActionButton>
                  </>
                )}
              </div>
            </div>
          </div>

          {/* 5. WhatsApp & Telegram Referral Channel Importer */}
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-emerald-400" />
                <strong className="text-sm text-[var(--jm-text)]">WhatsApp / Telegram Referral Importer</strong>
              </div>
              <Pill tone="emerald">Referral-First</Pill>
            </div>
            <p className="mb-2 text-xs text-[var(--jm-muted)]">
              Paste group posts or upload a WhatsApp Chat Export (<code>.txt</code>). Extracts jobs, Hybrid/Chennai mode, referrer email/@handle &amp; drafts outreach.
            </p>
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={refSource}
                  onChange={(e) => setRefSource(e.target.value)}
                  className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                >
                  <option value="whatsapp_referral">WhatsApp Referral Group</option>
                  <option value="telegram_referral">Telegram Referral Channel</option>
                  <option value="channel_paste">Other Group / Community Post</option>
                </select>
                <label className="cursor-pointer rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs font-medium text-[var(--jm-text)] hover:border-emerald-500">
                  Upload Chat .txt
                  <input
                    type="file"
                    accept=".txt,text/plain"
                    className="sr-only"
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (!file) return;
                      const reader = new FileReader();
                      reader.onload = () => setRefText(String(reader.result || '').slice(0, 24000));
                      reader.readAsText(file);
                    }}
                  />
                </label>
              </div>
              <textarea
                rows={4}
                value={refText}
                onChange={(e) => setRefText(e.target.value)}
                placeholder="Paste forwarded WhatsApp/Telegram job messages (e.g. 'Hiring DevOps Engineer at Freshworks, Chennai Hybrid, share CV to karthik@freshworks.com')…"
                className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
              />
              <ActionButton
                size="sm"
                type="button"
                loading={busy}
                disabled={refText.trim().length < 15}
                onClick={() =>
                  act(async () => {
                    const res = await request('/api/channels/referral-ingest', 'POST', {
                      raw_text: refText.trim(),
                      source_channel: refSource,
                    });
                    setRefText('');
                    setStatus(
                      `Ingested ${res.ingested} referral role(s), saved ${res.referrers_saved} referrer(s), drafted ${res.drafts_created} outreach message(s).`
                    );
                    await refresh();
                  })
                }
              >
                Extract &amp; Score Referral Jobs
              </ActionButton>
            </div>
          </div>

          {/* 6. Adzuna India Live Chennai Feed */}
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <RefreshCw className="h-4 w-4 text-lime-400" />
                <strong className="text-sm text-[var(--jm-text)]">Adzuna India Live Chennai Feed</strong>
              </div>
              <Pill tone={data.adzuna_in?.configured ? 'emerald' : 'neutral'}>
                {data.adzuna_in?.configured ? `${data.adzuna_in.last_count ?? 0} synced` : 'Optional API'}
              </Pill>
            </div>
            <p className="mb-2 text-xs text-[var(--jm-muted)]">
              Connect a free key from <code>developer.adzuna.com</code> (<code>country=in</code>) to stream live Chennai, Bengaluru-Hybrid &amp; India Remote roles.
            </p>
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-2">
                <input
                  value={adzunaId}
                  onChange={(e) => setAdzunaId(e.target.value)}
                  placeholder={data.adzuna_in?.app_id_hint || 'Adzuna App ID'}
                  className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                />
                <input
                  type="password"
                  value={adzunaKey}
                  onChange={(e) => setAdzunaKey(e.target.value)}
                  placeholder="Adzuna App Key"
                  className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                />
              </div>
              <div className="flex flex-wrap gap-2">
                <ActionButton
                  size="sm"
                  type="button"
                  loading={busy}
                  disabled={!adzunaId.trim() || !adzunaKey.trim()}
                  onClick={() =>
                    act(async () => {
                      await request('/api/channels/adzuna', 'PUT', {
                        app_id: adzunaId.trim(),
                        app_key: adzunaKey.trim(),
                      });
                      setAdzunaId('');
                      setAdzunaKey('');
                      setStatus('Verified and saved Adzuna India API key.');
                      await refresh();
                    })
                  }
                >
                  Verify &amp; Save Adzuna
                </ActionButton>
                {data.adzuna_in?.configured && (
                  <>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          const res = await request('/api/channels/adzuna/sync', 'POST');
                          setStatus(`Synced ${res.synced_count} fresh Chennai/India roles from Adzuna.`);
                          await refresh();
                        })
                      }
                    >
                      Sync Chennai Jobs
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="ghost"
                      type="button"
                      loading={busy}
                      onClick={() =>
                        act(async () => {
                          await request('/api/channels/adzuna', 'DELETE');
                          setStatus('Disconnected Adzuna India.');
                          await refresh();
                        })
                      }
                    >
                      Disconnect
                    </ActionButton>
                  </>
                )}
              </div>
            </div>
          </div>

          {/* 7. SerpApi Google Jobs (Chennai + BLR Aggregate) */}
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4 md:col-span-2">
            <div className="mb-2 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-sky-400" />
                <strong className="text-sm text-[var(--jm-text)]">SerpApi Google Jobs (LinkedIn + Naukri + Direct Chennai)</strong>
              </div>
              <Pill tone={data.serpapi_jobs?.configured ? 'emerald' : 'neutral'}>
                {data.serpapi_jobs?.configured ? `${data.serpapi_jobs.last_count ?? 0} synced` : '250 free/mo'}
              </Pill>
            </div>
            <p className="mb-2 text-xs text-[var(--jm-muted)]">
              Indexes live Chennai &amp; Bengaluru-Hybrid postings aggregated by Google Jobs across LinkedIn, Naukri, Instahyre, and corporate portals (<code>serpapi.com</code>).
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="password"
                value={serpKey}
                onChange={(e) => setSerpKey(e.target.value)}
                placeholder={data.serpapi_jobs?.key_hint ? `Saved (${data.serpapi_jobs.key_hint}) — paste to rotate` : 'Paste SerpApi API key'}
                className="min-w-[240px] flex-1 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
              />
              <ActionButton
                size="sm"
                type="button"
                loading={busy}
                disabled={serpKey.trim().length < 12}
                onClick={() =>
                  act(async () => {
                    await request('/api/channels/serpapi', 'PUT', { api_key: serpKey.trim() });
                    setSerpKey('');
                    setStatus('Verified and saved encrypted SerpApi Google Jobs key.');
                    await refresh();
                  })
                }
              >
                Verify &amp; Save SerpApi
              </ActionButton>
              {data.serpapi_jobs?.configured && (
                <>
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    type="button"
                    loading={busy}
                    onClick={() =>
                      act(async () => {
                        const res = await request('/api/channels/serpapi/sync', 'POST');
                        setStatus(`Synced ${res.synced_count} live Google Jobs results for Chennai/Bengaluru.`);
                        await refresh();
                      })
                    }
                  >
                    Sync Google Jobs Now
                  </ActionButton>
                  <ActionButton
                    size="sm"
                    variant="ghost"
                    type="button"
                    loading={busy}
                    onClick={() =>
                      act(async () => {
                        await request('/api/channels/serpapi', 'DELETE');
                        setStatus('Disconnected SerpApi Google Jobs.');
                        await refresh();
                      })
                    }
                  >
                    Disconnect
                  </ActionButton>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Worker + Extension Summary Row */}
      {data && (
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs">
            <div className="flex items-center justify-between font-semibold text-[var(--jm-text)]">
              <span>ATS Board Ingestion</span>
              <Pill tone={data.ingestion.failing_boards > 0 ? 'rose' : data.ingestion.rate_limited_boards > 0 ? 'amber' : 'emerald'}>
                {data.ingestion.enabled_boards}/{data.ingestion.board_count} boards
                {data.ingestion.rate_limited_boards > 0 && data.ingestion.failing_boards === 0
                  ? ` · ${data.ingestion.rate_limited_boards} cooldown`
                  : ''}
              </Pill>
            </div>
            <p className="mt-1 text-[var(--jm-muted)]">
              {data.ingestion.active_jobs} active jobs ·{' '}
              {data.ingestion.last_sync_at ? new Date(data.ingestion.last_sync_at).toLocaleString() : 'Awaiting first sync'}
            </p>
          </div>

          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs">
            <div className="flex items-center justify-between font-semibold text-[var(--jm-text)]">
              <span>Dry-Run Worker</span>
              <Pill tone={data.dry_run.paused ? 'amber' : 'emerald'}>
                {data.dry_run.paused ? 'Paused' : 'Queue Open'}
              </Pill>
            </div>
            <p className="mt-1 text-[var(--jm-muted)]">
              {data.dry_run.needs_approval} awaiting review · {data.dry_run.approved} approved
            </p>
          </div>

          <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs">
            <div className="flex items-center justify-between font-semibold text-[var(--jm-text)]">
              <span>{data.extension.name}</span>
              <Pill tone="lime">v{data.extension.version}</Pill>
            </div>
            <p className="mt-1 truncate text-[var(--jm-muted)]">
              LinkedIn, Naukri, Workday, Greenhouse, Lever, Ashby
            </p>
          </div>
        </div>
      )}

      {!!deliveries.data?.deliveries?.length && (
        <div className="mt-4 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
          <h4 className="mb-2 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
            <Bot className="h-3.5 w-3.5" /> Recent Outbound Notifications
          </h4>
          <ul className="space-y-1.5 text-xs">
            {deliveries.data.deliveries.slice(0, 6).map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-2 text-[var(--jm-muted)]">
                <span className="truncate text-[var(--jm-text)]">
                  [{d.channel}] {d.subject}
                </span>
                <Pill tone={d.status === 'sent' ? 'emerald' : 'rose'}>{d.status}</Pill>
              </li>
            ))}
          </ul>
        </div>
      )}
    </GlassCard>
  );
}
