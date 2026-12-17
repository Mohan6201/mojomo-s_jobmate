'use client';

import { useEffect, useState } from 'react';
import { Check, Copy, History, RotateCcw, Sparkles, Wand2 } from 'lucide-react';
import { ActionButton, GlassCard, Pill } from '../../components/ui';
import { request, useAction, useWorkspaceLive } from '../../lib/client';
import { Feedback, PanelBar } from '../../components/workspace-ui';

const PARTS = [
  { key: 'headline', num: '01', title: 'Headline', subtitle: 'First line recruiters read in search results.' },
  { key: 'about', num: '02', title: 'About', subtitle: 'Concise positioning anchored in verified highlights.' },
  { key: 'experience', num: '03', title: 'Experience', subtitle: 'Impact-ordered résumé proof without invented claims.' },
  { key: 'skills', num: '04', title: 'Skills', subtitle: 'Top search keywords matching your target roles.' },
];

export default function LinkedInStudioPanel() {
  const [audit, setAudit] = useState(null);
  const [activePart, setActivePart] = useState('headline');
  const [targetRole, setTargetRole] = useState('');
  const [curHeadline, setCurHeadline] = useState('');
  const [curAbout, setCurAbout] = useState('');
  const [curExperience, setCurExperience] = useState('');
  const [curSkills, setCurSkills] = useState('');
  const [reviseNote, setReviseNote] = useState('');
  const [status, setStatus] = useState('');
  const [loadError, setLoadError] = useState('');
  const { busy, error, act } = useAction();
  const { subscribe } = useWorkspaceLive();

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await request('/api/linkedin-studio');
        if (!active) return;
        setAudit(res.audit);
        const def = res.defaults || {};
        setTargetRole((prev) => prev || res.audit?.target_role || def.target_role || '');
        setCurHeadline((prev) => prev || res.audit?.current_profile?.headline || def.current_headline || '');
        setCurAbout((prev) => prev || res.audit?.current_profile?.about || '');
        setCurExperience((prev) => prev || res.audit?.current_profile?.experience || def.current_experience || '');
        setCurSkills((prev) => prev || res.audit?.current_profile?.skills || def.current_skills || '');
        setLoadError('');
      } catch (err) {
        if (active) setLoadError(err.message);
      }
    }
    load();
    const unsub = subscribe(['linkedin_profile_audits', 'profile_revisions'], load);
    return () => {
      active = false;
      unsub();
    };
  }, [subscribe]);

  function generateFourParts(e) {
    e.preventDefault();
    act(async () => {
      setStatus('');
      const res = await request('/api/linkedin-studio/generate', 'POST', {
        target_role: targetRole.trim(),
        current_headline: curHeadline.trim(),
        current_about: curAbout.trim(),
        current_experience: curExperience.trim(),
        current_skills: curSkills.trim(),
      });
      setAudit(res.audit);
      setStatus(`Generated 4-part LinkedIn optimization (${res.model_used}). Review each section before applying.`);
    });
  }

  function reviseSection() {
    if (!audit || !reviseNote.trim()) return;
    act(async () => {
      setStatus('');
      const res = await request(`/api/linkedin-studio/${audit.id}/revise`, 'POST', {
        section: activePart,
        instruction: reviseNote.trim(),
      });
      setAudit(res.audit);
      setReviseNote('');
      setStatus(`Updated ${activePart} (${res.model_used}). Previous version saved to 30-day undo history.`);
    });
  }

  function toggleApprove(approved) {
    if (!audit) return;
    act(async () => {
      setStatus('');
      const res = await request(`/api/linkedin-studio/${audit.id}/approve`, 'POST', {
        section: activePart,
        approved,
      });
      setAudit(res.audit);
      setStatus(approved ? `Marked ${activePart} approved.` : `Unmarked ${activePart} approval.`);
    });
  }

  function revertSnapshot(idx) {
    if (!audit) return;
    act(async () => {
      setStatus('');
      const res = await request(`/api/linkedin-studio/${audit.id}/revert`, 'POST', {
        section: activePart,
        history_index: idx,
      });
      setAudit(res.audit);
      setStatus(`Reverted ${activePart} cleanly to selected snapshot.`);
    });
  }

  const sections = audit?.sections || {};
  const approvedCount = PARTS.filter((p) => sections[p.key]?.approved).length;
  const currentSec = sections[activePart] || null;

  return (
    <div className="space-y-4">
      <PanelBar
        title="LinkedIn 4-Part Profile Optimizer"
        description="Make recruiters find you first. Compare current vs résumé-grounded rewrites with Approve, Ask to change, and 30-day undo."
      >
        <Pill tone={approvedCount === 4 ? 'lime' : 'emerald'}>{approvedCount} / 4 parts approved</Pill>
      </PanelBar>

      <Feedback error={error || loadError} status={status} />

      <GlassCard className="p-5">
        <form className="space-y-3" onSubmit={generateFourParts}>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs font-medium text-[var(--jm-text)]">
              Target LinkedIn role positioning
              <input
                value={targetRole}
                onChange={(e) => setTargetRole(e.target.value)}
                placeholder="e.g. Senior DevOps & Site Reliability Engineer"
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
              />
            </label>
            <label className="text-xs font-medium text-[var(--jm-text)]">
              Current LinkedIn Headline
              <input
                value={curHeadline}
                onChange={(e) => setCurHeadline(e.target.value)}
                placeholder="Paste your current LinkedIn headline"
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
              />
            </label>
          </div>
          <details className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs">
            <summary className="cursor-pointer font-semibold text-[var(--jm-text)]">
              Optional: Paste current LinkedIn About, Experience &amp; Skills for exact side-by-side comparison
            </summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <label className="text-xs text-[var(--jm-muted)]">
                Current About
                <textarea
                  rows={3}
                  value={curAbout}
                  onChange={(e) => setCurAbout(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2 text-xs text-[var(--jm-text)]"
                />
              </label>
              <label className="text-xs text-[var(--jm-muted)]">
                Current Experience Bullets
                <textarea
                  rows={3}
                  value={curExperience}
                  onChange={(e) => setCurExperience(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2 text-xs text-[var(--jm-text)]"
                />
              </label>
            </div>
            <label className="mt-2 block text-xs text-[var(--jm-muted)]">
              Current Skills
              <input
                value={curSkills}
                onChange={(e) => setCurSkills(e.target.value)}
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2 text-xs text-[var(--jm-text)]"
              />
            </label>
          </details>
          <ActionButton type="submit" loading={busy}>
            <Sparkles className="h-4 w-4" /> {audit ? 'Regenerate 4-Part Optimization' : 'Optimize My LinkedIn (4 Parts)'}
          </ActionButton>
        </form>
      </GlassCard>

      {audit && (
        <div className="space-y-4">
          {/* 4-Step Sequential Bar */}
          <div className="grid gap-2 sm:grid-cols-4">
            {PARTS.map((p) => {
              const sec = sections[p.key];
              const isSelected = activePart === p.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => setActivePart(p.key)}
                  className={`flex flex-col items-start gap-1 rounded-xl border p-3 text-left transition ${
                    isSelected
                      ? 'border-emerald-500/70 bg-emerald-500/10'
                      : 'border-[var(--jm-border)] bg-[var(--jm-surface)] hover:bg-[var(--jm-elevated)]'
                  }`}
                >
                  <div className="flex w-full items-center justify-between">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-400">{p.num}</span>
                    {sec?.approved && <Pill tone="lime">Approved</Pill>}
                  </div>
                  <strong className="text-sm text-[var(--jm-text)]">{p.title}</strong>
                  <span className="text-[11px] text-[var(--jm-muted)]">{p.subtitle}</span>
                </button>
              );
            })}
          </div>

          {currentSec && (
            <GlassCard className="space-y-4 p-5">
              <div className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4">
                  <p className="mb-2 text-[11px] font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                    On LinkedIn Now
                  </p>
                  <pre className="whitespace-pre-wrap text-xs leading-relaxed text-[var(--jm-muted)]">
                    {currentSec.current || 'Not pasted — generating directly from your verified résumé truth.'}
                  </pre>
                </div>
                <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/5 p-4">
                  <div className="mb-2 flex items-center justify-between">
                    <p className="text-[11px] font-bold uppercase tracking-wider text-emerald-400">
                      Jobmate Version · From Your Résumé
                    </p>
                    <span className="text-[11px] text-[var(--jm-muted)]">
                      {(currentSec.proposed || '').length} chars
                    </span>
                  </div>
                  <pre className="whitespace-pre-wrap text-xs leading-relaxed text-[var(--jm-text)]">
                    {currentSec.proposed}
                  </pre>
                  {currentSec.rationale && (
                    <p className="mt-2 text-[11px] text-emerald-300/90">Why it works: {currentSec.rationale}</p>
                  )}
                </div>
              </div>

              {/* Action Controls: Approve, Copy, Ask to Change */}
              <div className="flex flex-wrap items-center gap-2 border-t border-[var(--jm-border)] pt-3">
                <ActionButton
                  size="sm"
                  type="button"
                  loading={busy}
                  onClick={() => toggleApprove(!currentSec.approved)}
                >
                  <Check className="h-3.5 w-3.5" /> {currentSec.approved ? 'Approved ✓' : 'Approve This Part'}
                </ActionButton>
                <ActionButton
                  size="sm"
                  variant="secondary"
                  type="button"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(currentSec.proposed || '');
                      setStatus(`Copied optimized ${activePart} to clipboard.`);
                    } catch {}
                  }}
                >
                  <Copy className="h-3.5 w-3.5" /> Copy Text
                </ActionButton>
                <div className="flex flex-1 gap-2 min-w-[240px]">
                  <input
                    value={reviseNote}
                    onChange={(e) => setReviseNote(e.target.value)}
                    placeholder="Ask to change (e.g. 'shorter', 'highlight Kubernetes & Terraform')…"
                    className="flex-1 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-1.5 text-xs text-[var(--jm-text)]"
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        reviseSection();
                      }
                    }}
                  />
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    type="button"
                    loading={busy}
                    disabled={!reviseNote.trim()}
                    onClick={reviseSection}
                  >
                    <Wand2 className="h-3.5 w-3.5" /> Ask to Change
                  </ActionButton>
                </div>
              </div>

              {/* 30-Day Version History / 2-Click Undo */}
              {!!currentSec.history?.length && (
                <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3">
                  <p className="mb-2 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                    <History className="h-3.5 w-3.5" /> Version Snapshots (30-Day Undo)
                  </p>
                  <div className="space-y-2">
                    {currentSec.history.slice(0, 5).map((snap, idx) => (
                      <div
                        key={idx}
                        className="flex items-center justify-between gap-3 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-3 py-2 text-xs"
                      >
                        <div className="min-w-0">
                          <p className="truncate font-medium text-[var(--jm-text)]">{snap.note || 'Previous snapshot'}</p>
                          <p className="truncate text-[11px] text-[var(--jm-muted)]">{snap.text}</p>
                        </div>
                        <ActionButton
                          size="sm"
                          variant="ghost"
                          type="button"
                          loading={busy}
                          onClick={() => revertSnapshot(idx)}
                        >
                          <RotateCcw className="h-3 w-3" /> Revert
                        </ActionButton>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </GlassCard>
          )}
        </div>
      )}
    </div>
  );
}
