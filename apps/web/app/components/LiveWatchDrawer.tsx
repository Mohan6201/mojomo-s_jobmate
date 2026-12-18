'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Eye,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Terminal,
  X,
} from 'lucide-react';
import { ActionButton, GlassCard, Pill, useToast } from './ui';
import { request, useWorkspaceLive } from '../lib/client';

type FrameItem = {
  seq: number;
  stage: string;
  headline: string;
  field_label?: string;
  typed_value?: string;
  created_at?: string;
};

type DryRunField = {
  id: string;
  label: string;
  type: string;
  required?: boolean;
  options?: string[];
  source?: string | null;
  proposal?: string | null;
  attachment_ready?: boolean;
  attachment_filename?: string;
};

type LiveTrace = {
  id: string;
  job_id?: number;
  company: string;
  title: string;
  ats_type: string;
  destination: string;
  state: string;
  reason?: string;
  audit?: Array<{ event?: string; detail?: string; at?: string }>;
  progress_pct?: number;
  stage_label?: string;
  artifacts?: string[];
};

const SENSITIVE_HINTS = [
  'gender',
  'race',
  'ethnicity',
  'veteran',
  'disability',
  'hispanic',
  'latino',
  'pronoun',
  'orientation',
  'consent',
  'procurement',
  'government official',
  'relative',
  'family member',
  'conflict of interest',
];

function stateTone(state?: string): 'emerald' | 'amber' | 'rose' | 'sky' | 'neutral' {
  if (state === 'approved') return 'emerald';
  if (state === 'needs_approval') return 'amber';
  if (state === 'inspecting' || state === 'queued') return 'sky';
  if (state === 'failed' || state === 'rejected') return 'rose';
  return 'neutral';
}

export default function LiveWatchDrawer({
  runId,
  onClose,
  openPanel,
  onResolved,
}: {
  runId: string | null;
  onClose: () => void;
  openPanel?: (view: string, filter?: Record<string, unknown>) => void;
  onResolved?: () => void;
}) {
  const { push: pushToast } = useToast();
  const { subscribe } = useWorkspaceLive();
  const [trace, setTrace] = useState<LiveTrace | null>(null);
  const [runDetail, setRunDetail] = useState<{
    job_id?: number;
    fields?: DryRunField[];
    answers?: Record<string, string>;
    progress?: { progress_pct?: number; stage_label?: string };
  } | null>(null);
  const [frames, setFrames] = useState<FrameItem[]>([]);
  const [activeSeq, setActiveSeq] = useState<number>(1);
  const [playing, setPlaying] = useState<boolean>(false);
  const [fastSpeed, setFastSpeed] = useState<boolean>(false);
  const [streamTick, setStreamTick] = useState<number>(0);
  const [imgError, setImgError] = useState<boolean>(false);
  const [busyAction, setBusyAction] = useState<boolean>(false);
  const [draftAnswers, setDraftAnswers] = useState<Record<string, string>>({});
  const [packet, setPacket] = useState<{
    destination: string;
    instructions?: string;
    answers?: Array<{ label: string; value: string; type?: string }>;
  } | null>(null);
  const [receiptRef, setReceiptRef] = useState<string>('');
  const [receiptNote, setReceiptNote] = useState<string>('Submitted via ATS portal with verified Jobmate profile answers.');
  const lastStateRef = useRef<string>('');

  const loadSnapshot = useCallback(async () => {
    if (!runId) return;
    try {
      const [tRes, fRes, dRes] = await Promise.all([
        request(`/api/dry-runs/${runId}/live-trace`),
        request(`/api/dry-runs/${runId}/frames`).catch(() => ({ frames: [] })),
        request(`/api/dry-runs/${runId}`).catch(() => null),
      ]);
      setTrace(tRes);
      if (dRes) setRunDetail(dRes);
      const list: FrameItem[] = fRes?.frames || [];
      setFrames(list);
      setImgError(false);

      const wasStreaming = lastStateRef.current === 'queued' || lastStateRef.current === 'inspecting';
      const nowStreaming = tRes?.state === 'queued' || tRes?.state === 'inspecting';
      lastStateRef.current = tRes?.state || '';

      if (list.length > 0) {
        if (nowStreaming) {
          setActiveSeq(list[list.length - 1].seq);
        } else if (wasStreaming) {
          setActiveSeq(list[0].seq);
          setPlaying(list.length > 1);
        } else {
          setActiveSeq((prev) => (list.some((f) => f.seq === prev) ? prev : list[list.length - 1].seq));
        }
      }
    } catch {
      // Transient polling errors are ignored while worker streams frames
    }
  }, [runId]);

  useEffect(() => {
    if (!runId) return;
    setTrace(null);
    setRunDetail(null);
    setFrames([]);
    setPacket(null);
    setPlaying(false);
    setImgError(false);
    setDraftAnswers({});
    lastStateRef.current = '';
    loadSnapshot();
  }, [runId, loadSnapshot]);

  useEffect(() => {
    if (!runId) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [runId, onClose]);

  const isStreaming = trace?.state === 'queued' || trace?.state === 'inspecting';

  useEffect(() => {
    if (!runId) return;
    const interval = setInterval(
      () => {
        setStreamTick((n) => n + 1);
        if (isStreaming || frames.length === 0) loadSnapshot();
      },
      isStreaming ? 750 : 4000
    );
    return () => clearInterval(interval);
  }, [runId, isStreaming, frames.length, loadSnapshot]);

  useEffect(() => {
    if (!runId) return;
    const sub = subscribe as (scopes: string[], cb: () => void) => () => void;
    return sub(['application_dry_runs', 'worker_telemetry'], () => {
      loadSnapshot();
    });
  }, [runId, subscribe, loadSnapshot]);

  useEffect(() => {
    if (!playing || frames.length <= 1 || isStreaming) return;
    const id = setInterval(
      () => {
        setActiveSeq((prev) => {
          const idx = frames.findIndex((f) => f.seq === prev);
          if (idx === -1 || idx + 1 >= frames.length) {
            return frames[0].seq;
          }
          return frames[idx + 1].seq;
        });
      },
      fastSpeed ? 700 : 1400
    );
    return () => clearInterval(id);
  }, [playing, frames, fastSpeed, isStreaming]);

  const currentFrame = useMemo(() => {
    if (!frames.length) return null;
    return frames.find((f) => f.seq === activeSeq) || frames[frames.length - 1];
  }, [frames, activeSeq]);

  const missingFields = useMemo(() => {
    const fields = runDetail?.fields || [];
    const answers = runDetail?.answers || {};
    return fields.filter((f) => {
      if (f.type === 'file' || f.type === 'password' || f.type === 'hidden') return false;
      const val = (answers[f.id] || '').trim();
      if (f.source === 'handoff_required' || (f.source === 'ai_copilot' && f.required)) return true;
      return Boolean(f.required && !val);
    });
  }, [runDetail]);

  const handleResolveInline = async (field: DryRunField) => {
    const value = (draftAnswers[field.id] || '').trim();
    if (!value) return;
    setBusyAction(true);
    try {
      const res = await request('/api/dry-runs/blockers/resolve', 'POST', {
        question_label: field.label,
        answer: value,
      });
      pushToast(
        res.approved > 0
          ? `Saved & unblocked ${res.approved} application(s)!`
          : `Saved answer for "${field.label.slice(0, 42)}"`,
        { tone: 'success' }
      );
      await loadSnapshot();
      onResolved?.();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to save blocker answer', { tone: 'error' });
    } finally {
      setBusyAction(false);
    }
  };

  const handlePrepareAutofill = async () => {
    if (!runId) return;
    setBusyAction(true);
    try {
      const res = await request(`/api/dry-runs/${runId}/fill`, 'POST');
      setPacket(res);
      pushToast('Autofill packet ready. Review and submit safely in your browser.', { tone: 'success' });
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Could not build autofill packet', { tone: 'error' });
    } finally {
      setBusyAction(false);
    }
  };

  const handleRecordSubmission = async () => {
    const jobId = runDetail?.job_id;
    const ref = receiptRef.trim() || `SUBMITTED-${trace?.ats_type?.toUpperCase() || 'ATS'}-${String(jobId || '').slice(-4)}`;
    if (!jobId) return;
    setBusyAction(true);
    try {
      await request('/api/applications', 'POST', {
        job_id: jobId,
        receipt: {
          reference: ref.slice(0, 120),
          source: 'confirmation_page',
          excerpt: (receiptNote.trim() || 'Application submitted and confirmed on employer ATS page.').slice(0, 500),
        },
      });
      pushToast('Submission recorded (100% Applied) and follow-up Outreach drafted.', { tone: 'success' });
      await loadSnapshot();
      onResolved?.();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Could not record submission', { tone: 'error' });
    } finally {
      setBusyAction(false);
    }
  };

  const handleRerunWatch = async () => {
    const jobId = runDetail?.job_id;
    if (!jobId) return;
    setBusyAction(true);
    setPlaying(false);
    try {
      await request('/api/dry-runs/watch-run', 'POST', { job_id: jobId, force: true });
      pushToast('Re-queued live Chromium agent scan…', { tone: 'info' });
      await loadSnapshot();
      onResolved?.();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Could not re-run scan', { tone: 'error' });
    } finally {
      setBusyAction(false);
    }
  };

  if (!runId) return null;

  const imgSrc = isStreaming
    ? `/api/dry-runs/${runId}/live-frame?t=${streamTick}`
    : currentFrame
      ? `/api/dry-runs/${runId}/frames/${currentFrame.seq}?t=${frames.length}`
      : `/api/dry-runs/${runId}/live-frame?t=${streamTick}`;

  const currentIdx = frames.findIndex((f) => f.seq === activeSeq);
  const progressPct = trace?.progress_pct ?? runDetail?.progress?.progress_pct ?? (isStreaming ? 35 : 70);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 backdrop-blur-sm sm:p-5 jm-animate-backdrop">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />
      <section
        role="dialog"
        aria-modal="true"
        aria-label="Live Agent Watch Window"
        className="jm-animate-modal relative z-10 flex max-h-[92dvh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-[var(--jm-border-strong)] bg-[var(--jm-surface)] shadow-2xl"
      >
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--jm-border)] bg-[var(--jm-elevated)] px-5 py-3.5">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Eye className="h-4 w-4 text-[var(--jm-accent)]" />
              <h2 className="truncate text-base font-bold text-[var(--jm-text)]">
                {trace ? `${trace.company} — ${trace.title}` : 'Opening Live Watch Window…'}
              </h2>
              {trace?.state && (
                <Pill tone={stateTone(trace.state)}>
                  {isStreaming && <Loader2 className="h-3 w-3 animate-spin" />}
                  {trace.stage_label || trace.state.replace('_', ' ')} · {progressPct}%
                </Pill>
              )}
              {trace?.ats_type && <Pill tone="neutral">{trace.ats_type}</Pill>}
            </div>
            {trace?.reason && (
              <p className="mt-0.5 truncate text-xs text-[var(--jm-muted)]">{trace.reason}</p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {runDetail?.job_id && !isStreaming && trace?.state !== 'approved' && (
              <ActionButton size="sm" variant="secondary" loading={busyAction} onClick={handleRerunWatch}>
                <RefreshCw className="h-3.5 w-3.5" /> Re-Watch Live
              </ActionButton>
            )}
            {openPanel && (
              <ActionButton
                size="sm"
                variant="secondary"
                onClick={() => {
                  onClose();
                  openPanel('Dry runs', { runId });
                }}
              >
                Full Review
              </ActionButton>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close Watch Window"
              className="rounded-lg border border-[var(--jm-border)] p-1.5 text-[var(--jm-muted)] hover:bg-[var(--jm-surface)] hover:text-[var(--jm-text)]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </header>

        <div className="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
          {/* Left: Interactive Chromium Viewport & Filmstrip Player */}
          <div className="flex flex-col gap-3 border-b border-[var(--jm-border)] bg-[var(--jm-canvas)] p-4 lg:border-b-0 lg:border-r">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <span className={isStreaming ? 'watch-live-dot streaming' : 'watch-live-dot'} aria-hidden="true" />
                <span className="truncate font-semibold text-[var(--jm-text)]">
                  {currentFrame
                    ? currentFrame.headline || currentFrame.stage
                    : isStreaming
                      ? 'Streaming live headless Chromium session…'
                      : 'Latest Playwright inspection snapshot'}
                </span>
              </div>
              {currentFrame?.field_label && (
                <Pill tone="lime">
                  {currentFrame.field_label}
                  {currentFrame.typed_value ? ` → ${currentFrame.typed_value.slice(0, 32)}` : ''}
                </Pill>
              )}
            </div>

            <div className="relative overflow-hidden rounded-xl border border-[var(--jm-border-strong)] bg-black/40 aspect-[16/10] flex items-center justify-center">
              {!imgError ? (
                <img
                  src={imgSrc}
                  alt="Live headless Chromium ATS form stream"
                  className="h-full w-full object-contain"
                  onError={() => setImgError(true)}
                />
              ) : (
                <div className="flex flex-col items-center gap-2 px-6 text-center text-xs text-[var(--jm-muted)]">
                  <Loader2 className="h-5 w-5 animate-spin text-[var(--jm-accent)]" />
                  <span>
                    {isStreaming
                      ? 'Launching Chromium & navigating to ATS application form…'
                      : 'No captured frame image yet. Click Re-Watch Live above to record a fresh multi-step replay.'}
                  </span>
                </div>
              )}
            </div>

            {/* Filmstrip Player Controls */}
            {frames.length > 0 && (
              <div className="flex flex-col gap-2.5 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <ActionButton
                      size="sm"
                      variant={playing ? 'secondary' : 'primary'}
                      disabled={isStreaming || frames.length <= 1}
                      onClick={() => setPlaying((p) => !p)}
                    >
                      {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                      {playing ? 'Pause Replay' : 'Play Replay'}
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      disabled={frames.length <= 1}
                      onClick={() => {
                        setPlaying(false);
                        const idx = currentIdx <= 0 ? frames.length - 1 : currentIdx - 1;
                        setActiveSeq(frames[idx].seq);
                      }}
                      aria-label="Previous step"
                    >
                      <ChevronLeft className="h-3.5 w-3.5" />
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="secondary"
                      disabled={frames.length <= 1}
                      onClick={() => {
                        setPlaying(false);
                        const idx = currentIdx + 1 >= frames.length ? 0 : currentIdx + 1;
                        setActiveSeq(frames[idx].seq);
                      }}
                      aria-label="Next step"
                    >
                      <ChevronRight className="h-3.5 w-3.5" />
                    </ActionButton>
                    <ActionButton
                      size="sm"
                      variant="ghost"
                      onClick={() => setFastSpeed((s) => !s)}
                    >
                      {fastSpeed ? '2x Speed' : '1x Speed'}
                    </ActionButton>
                  </div>
                  <span className="text-xs font-medium tabular-nums text-[var(--jm-muted)]">
                    Step {Math.max(1, currentIdx + 1)} / {frames.length}
                  </span>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {frames.map((frame, i) => {
                    const active = frame.seq === activeSeq;
                    return (
                      <button
                        key={frame.seq}
                        type="button"
                        onClick={() => {
                          setPlaying(false);
                          setActiveSeq(frame.seq);
                          setImgError(false);
                        }}
                        className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition-colors ${
                          active
                            ? 'border-[var(--jm-accent)] bg-[var(--jm-accent)] text-[var(--jm-accent-ink)]'
                            : 'border-[var(--jm-border)] bg-[var(--jm-surface)] text-[var(--jm-muted)] hover:border-[var(--jm-border-strong)] hover:text-[var(--jm-text)]'
                        }`}
                      >
                        {i + 1}. {frame.field_label ? frame.field_label.slice(0, 22) : frame.stage.replace('_', ' ')}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Right: Inline Unblocker, Autofill Packet & Live Activity Stream */}
          <div className="flex flex-col gap-4 overflow-y-auto p-4">
            <GlassCard className="p-3.5">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                  Progress & Destination
                </span>
                {trace?.destination && (
                  <a
                    href={trace.destination}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--jm-accent)] hover:underline"
                  >
                    Open ATS <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
              <progress className="jm-progress" max={100} value={progressPct} />
              <p className="mt-2 text-xs text-[var(--jm-muted)]">
                Read-only Chromium guard active — external submission requires your confirmation click.
              </p>
            </GlassCard>

            {trace?.state === 'needs_approval' && missingFields.length > 0 && (
              <GlassCard className="border-amber-500/35 bg-amber-500/5 p-3.5">
                <div className="mb-2 flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-amber-400" />
                  <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--jm-text)]">
                    Unblock Directly Here ({missingFields.length} needed)
                  </h3>
                </div>
                <p className="mb-3 text-xs text-[var(--jm-muted)]">
                  Answering once saves to your reusable Question Bank and automatically rechecks other paused jobs.
                </p>
                <div className="space-y-3">
                  {missingFields.slice(0, 6).map((field) => {
                    const isSensitive =
                      field.source === 'handoff_required' ||
                      SENSITIVE_HINTS.some((h) => field.label.toLowerCase().includes(h));
                    const val = draftAnswers[field.id] || '';
                    return (
                      <div key={field.id} className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] p-2.5">
                        <label className="mb-1.5 block text-xs font-semibold text-[var(--jm-text)]">
                          {field.label}
                          {isSensitive && (
                            <span className="ml-1.5 text-[10px] font-medium text-amber-400">(Manual Verification)</span>
                          )}
                        </label>
                        {field.options && field.options.length > 0 ? (
                          <select
                            value={val}
                            onChange={(e) => setDraftAnswers((prev) => ({ ...prev, [field.id]: e.target.value }))}
                            className="w-full rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                          >
                            <option value="">Choose answer…</option>
                            {field.options.map((opt) => (
                              <option key={opt} value={opt}>
                                {opt}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <input
                            type="text"
                            value={val}
                            onChange={(e) => setDraftAnswers((prev) => ({ ...prev, [field.id]: e.target.value }))}
                            placeholder="Type verified answer…"
                            className="w-full rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                          />
                        )}
                        <div className="mt-2 flex justify-end">
                          <ActionButton
                            size="sm"
                            loading={busyAction}
                            disabled={!val.trim()}
                            onClick={() => handleResolveInline(field)}
                          >
                            Save &amp; Unblock Matching Apps
                          </ActionButton>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </GlassCard>
            )}

            {trace?.state === 'approved' && (
              <GlassCard className="border-emerald-500/35 bg-emerald-500/5 p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-emerald-400" />
                    <span className="text-xs font-bold text-[var(--jm-text)]">Ready to Autofill &amp; Submit</span>
                  </div>
                  <ActionButton size="sm" loading={busyAction} onClick={handlePrepareAutofill}>
                    <CheckCircle2 className="h-3.5 w-3.5" /> Prepare Packet
                  </ActionButton>
                </div>
                {packet && (
                  <div className="mt-3 space-y-2 border-t border-[var(--jm-border)] pt-2.5 text-xs">
                    {packet.instructions && <p className="text-[var(--jm-muted)]">{packet.instructions}</p>}
                    <div className="max-h-40 space-y-1 overflow-y-auto">
                      {(packet.answers || []).map((a, idx) => (
                        <div key={idx} className="flex items-center justify-between gap-2 rounded bg-[var(--jm-surface)] px-2 py-1">
                          <span className="truncate font-medium text-[var(--jm-muted)]">{a.label}</span>
                          <span className="truncate font-semibold text-[var(--jm-text)]">{a.value}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {runDetail?.job_id && (
                  <div className="mt-3 space-y-2 border-t border-[var(--jm-border)] pt-2.5 text-xs">
                    <p className="font-semibold text-[var(--jm-text)]">
                      Finished submitting on the employer tab (or via Chrome Companion)?
                    </p>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <input
                        type="text"
                        value={receiptRef}
                        onChange={(e) => setReceiptRef(e.target.value)}
                        placeholder="Confirmation ID or page note…"
                        className="rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                      />
                      <ActionButton size="sm" loading={busyAction} onClick={handleRecordSubmission}>
                        Mark Applied (100%)
                      </ActionButton>
                    </div>
                  </div>
                )}
              </GlassCard>
            )}

            <GlassCard className="flex-1 p-3.5">
              <div className="mb-2 flex items-center gap-2">
                <Terminal className="h-3.5 w-3.5 text-[var(--jm-accent)]" />
                <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                  Live Chromium Telemetry ({trace?.audit?.length || 0} events)
                </h3>
              </div>
              <div className="max-h-60 space-y-1.5 overflow-y-auto text-xs">
                {(trace?.audit || [])
                  .slice()
                  .reverse()
                  .map((ev, i) => (
                    <div
                      key={i}
                      className="flex items-start justify-between gap-2 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5"
                    >
                      <div className="min-w-0">
                        <span className="font-semibold text-[var(--jm-text)]">{ev.event || 'step'}</span>
                        {ev.detail && <p className="truncate text-[11px] text-[var(--jm-muted)]">{ev.detail}</p>}
                      </div>
                      {ev.at && (
                        <span className="shrink-0 font-mono text-[10px] text-[var(--jm-muted)]">
                          {new Date(ev.at).toLocaleTimeString()}
                        </span>
                      )}
                    </div>
                  ))}
                {(!trace?.audit || trace.audit.length === 0) && (
                  <p className="text-[var(--jm-muted)]">Waiting for worker lease…</p>
                )}
              </div>
            </GlassCard>
          </div>
        </div>
      </section>
    </div>
  );
}
