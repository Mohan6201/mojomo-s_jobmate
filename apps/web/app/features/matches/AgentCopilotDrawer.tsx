'use client';

import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookmarkPlus,
  Bot,
  CheckCircle2,
  FileText,
  MessageSquareText,
  Sparkles,
} from 'lucide-react';
import { ActionButton, GlassCard, Pill, SlideDrawer, ToggleSwitch } from '../../components/ui';
import { request, useAction } from '../../lib/client';

export default function AgentCopilotDrawer({ job, open, onClose }: { job: any; open: boolean; onClose: () => void }) {
  const [run, setRun] = useState<any>(null);
  const [notify, setNotify] = useState(false);
  const [notice, setNotice] = useState('');
  const { busy, error, act } = useAction();

  useEffect(() => {
    if (!open || !job?.id) return;
    setRun(null);
    setNotice('');
    let active = true;
    request(`/api/agents/runs?job_id=${job.id}&limit=1`)
      .then((res) => {
        if (active && res?.runs?.length) setRun(res.runs[0]);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [open, job?.id]);

  function runCopilot() {
    if (!job?.id) return;
    act(async () => {
      setNotice('');
      const created = await request(`/api/agents/jobs/${job.id}/run`, 'POST', { notify });
      setRun(created);
      setNotice(
        notify
          ? '4-agent LangGraph run completed and alert dispatch checked.'
          : '4-agent LangGraph run completed.'
      );
    });
  }

  function saveToLibrary() {
    if (!run?.tailored_kit || !job) return;
    const bullets = (run.tailored_kit.tailored_bullets || []).map((b: string) => `- ${b}`).join('\n');
    const content = `# ${job.title} — ${job.company}\n\n## Positioning\n${run.tailored_kit.pitch || ''}\n\n## Tailored Impact Bullets\n${bullets}`;
    act(async () => {
      await request('/api/documents', 'POST', {
        title: `${job.title} — ${job.company} (AI Copilot)`,
        kind: 'resume',
        target_role: job.title,
        company: job.company,
        content,
      });
      setNotice('Saved tailored kit to Profile → Saved résumés & cover letters.');
    });
  }

  return (
    <SlideDrawer
      open={open}
      onClose={onClose}
      title={job ? `${job.title}` : 'AI Multi-Agent Copilot'}
      subtitle={job ? `${job.company} · Fit ${job.score ?? 'N/A'}% · ${job.ats_type || 'ATS'}` : ''}
    >
      <div className="space-y-5">
        <GlassCard className="p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-lime-400/15 text-lime-400">
                <Bot className="h-5 w-5" />
              </div>
              <div>
                <p className="text-sm font-semibold text-[var(--jm-text)]">LangGraph 4-Agent Copilot</p>
                <p className="text-xs text-[var(--jm-muted)]">
                  Scout → Blocker Evaluator → ATS Tailor &amp; Interview Prep → Channel Dispatch
                </p>
              </div>
            </div>
            <ActionButton loading={busy} onClick={runCopilot}>
              <Sparkles className="h-4 w-4" />
              {run ? 'Re-run agents' : 'Run agents now'}
            </ActionButton>
          </div>
          <div className="mt-3">
            <ToggleSwitch
              checked={notify}
              onChange={setNotify}
              label="Push alert to Telegram / WhatsApp"
              description="Dispatch an instant summary notification when this copilot run completes."
            />
          </div>
          {error && <p className="mt-2 text-xs text-rose-400">{error}</p>}
          {notice && <p className="mt-2 text-xs text-emerald-400">{notice}</p>}
        </GlassCard>

        {!run && (
          <GlassCard className="overflow-hidden p-5 text-center">
            <div className="mx-auto mb-4 h-36 w-full max-w-sm overflow-hidden rounded-xl border border-[var(--jm-border)] bg-[#090b0f]">
              <img
                src="/workspace/images/copilot-constellation.jpg"
                alt="Multi-Agent LangGraph Topology"
                className="studio-art"
              />
            </div>
            <p className="text-sm font-semibold text-[var(--jm-text)]">
              No multi-agent trace for this role yet
            </p>
            <p className="mt-1 text-xs text-[var(--jm-muted)]">
              Click “Run agents now” to detect hidden blockers, draft truthful ATS bullets, and build interview questions.
            </p>
          </GlassCard>
        )}

        {run && (
          <>
            <GlassCard className="p-4">
              <h3 className="mb-3 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                Agent Execution Trace
              </h3>
              <ol className="space-y-2.5">
                {(run.steps || []).map((step: any, idx: number) => (
                  <li
                    key={idx}
                    className="flex items-start justify-between gap-3 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs"
                  >
                    <div>
                      <span className="font-semibold text-[var(--jm-text)]">{step.agent}</span>
                      <p className="mt-0.5 text-[var(--jm-muted)]">{step.detail}</p>
                    </div>
                    <Pill tone="emerald">{step.status || 'done'}</Pill>
                  </li>
                ))}
              </ol>
            </GlassCard>

            <GlassCard className="p-4">
              <h3 className="mb-3 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                <AlertTriangle className="h-4 w-4 text-amber-400" />
                Blocker &amp; Risk Radar ({(run.blockers || []).length})
              </h3>
              {!(run.blockers || []).length ? (
                <p className="text-xs text-emerald-400">No dealbreaker gates detected for this posting.</p>
              ) : (
                <ul className="space-y-2">
                  {(run.blockers || []).map((b: any, idx: number) => (
                    <li
                      key={idx}
                      className="flex items-start justify-between gap-3 rounded-xl border border-amber-500/25 bg-amber-500/10 px-3 py-2 text-xs"
                    >
                      <span className="text-[var(--jm-text)]">{b.reason}</span>
                      <Pill tone={b.severity === 'high' ? 'rose' : 'amber'}>{b.severity || 'medium'}</Pill>
                    </li>
                  ))}
                </ul>
              )}
            </GlassCard>

            <GlassCard className="p-4">
              <div className="mb-3 flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                  <FileText className="h-4 w-4 text-lime-400" />
                  Grounded Tailored Kit ({run.tailored_kit?.mode || 'deterministic'})
                </h3>
                <ActionButton size="sm" variant="secondary" loading={busy} onClick={saveToLibrary}>
                  <BookmarkPlus className="h-3.5 w-3.5" /> Save to library
                </ActionButton>
              </div>
              <p className="text-xs leading-relaxed text-[var(--jm-text)]">{run.tailored_kit?.pitch}</p>
              <ul className="mt-3 list-disc space-y-1.5 pl-4 text-xs text-[var(--jm-muted)]">
                {(run.tailored_kit?.tailored_bullets || []).map((b: string, i: number) => (
                  <li key={i}>{b}</li>
                ))}
              </ul>
            </GlassCard>

            <GlassCard className="p-4">
              <h3 className="mb-3 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                <MessageSquareText className="h-4 w-4 text-sky-400" />
                Interview Prep Coach
              </h3>
              <div className="space-y-3">
                {(run.interview_prep?.questions || []).map((q: any, i: number) => (
                  <div
                    key={i}
                    className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs"
                  >
                    <p className="font-semibold text-[var(--jm-text)]">Q{i + 1}: {q.question}</p>
                    <p className="mt-1 text-[var(--jm-muted)]">Tip: {q.tip}</p>
                  </div>
                ))}
              </div>
            </GlassCard>
          </>
        )}
      </div>
    </SlideDrawer>
  );
}
