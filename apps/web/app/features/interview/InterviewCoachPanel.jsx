'use client';

import { useEffect, useRef, useState } from 'react';
import { Award, Clock, Mic, MicOff, Sparkles, Trash2, Zap } from 'lucide-react';
import { ActionButton, GlassCard, Pill } from '../../components/ui';
import { request, useAction, useLiveResource } from '../../lib/client';
import { EmptyState, Feedback, PanelBar } from '../../components/workspace-ui';

export default function InterviewCoachPanel() {
  const [jobId, setJobId] = useState('');
  const [company, setCompany] = useState('');
  const [roleTitle, setRoleTitle] = useState('');
  const [jdText, setJdText] = useState('');
  const [activeSessionId, setActiveSessionId] = useState(null);
  const [qIndex, setQIndex] = useState(0);
  const [coachTab, setCoachTab] = useState('practice');
  const [answerDraft, setAnswerDraft] = useState('');
  const [secondsLeft, setSecondsLeft] = useState(60);
  const [timerRunning, setTimerRunning] = useState(false);
  const [recording, setRecording] = useState(false);
  const [status, setStatus] = useState('');
  const recRef = useRef(null);
  const { busy, error, act } = useAction();

  const sessionsRes = useLiveResource('/api/interview-coach/sessions', {
    key: 'interview-sessions',
    scopes: ['interview_coach_sessions'],
    fallbackInterval: 30000,
  });
  const matchesRes = useLiveResource('/api/matches?limit=25&preferred=true', {
    key: 'coach-jobs',
    scopes: ['job_matches', 'jobs'],
    fallbackInterval: 0,
  });

  const sessions = sessionsRes.data?.sessions || [];
  const activeSession = sessions.find((s) => s.id === activeSessionId) || sessions[0] || null;
  const questions = activeSession?.questions || [];
  const currentQuestion = questions[qIndex] || questions[0] || null;
  const jobs = matchesRes.data?.matches || [];

  useEffect(() => {
    try {
      const preselected = window.sessionStorage.getItem('jm_coach_job_id');
      if (preselected) {
        setJobId(preselected);
        window.sessionStorage.removeItem('jm_coach_job_id');
      }
    } catch {
      // ignore storage restriction
    }
  }, []);

  useEffect(() => {
    if (!timerRunning) return;
    const timer = setInterval(() => {
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          setTimerRunning(false);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [timerRunning]);

  useEffect(() => {
    setAnswerDraft(currentQuestion?.user_answer || '');
    setSecondsLeft(60);
    setTimerRunning(false);
  }, [currentQuestion?.id, activeSession?.id]);

  function generateKit(e) {
    e.preventDefault();
    act(async () => {
      setStatus('');
      const created = await request('/api/interview-coach/sessions', 'POST', {
        job_id: jobId ? Number(jobId) : null,
        company: company.trim(),
        role_title: roleTitle.trim(),
        jd_text: jdText.trim(),
      });
      await sessionsRes.refresh();
      setActiveSessionId(created.id);
      setQIndex(0);
      setCoachTab('practice');
      setStatus(`Prepared 5 tailored questions for ${created.company} (${created.model_used}).`);
    });
  }

  function evaluateAnswer() {
    if (!activeSession || !currentQuestion || !answerDraft.trim()) return;
    if (recording && recRef.current) {
      recRef.current.stop();
      setRecording(false);
    }
    setTimerRunning(false);
    act(async () => {
      setStatus('');
      const res = await request(`/api/interview-coach/sessions/${activeSession.id}/evaluate`, 'POST', {
        question_id: currentQuestion.id,
        answer_text: answerDraft.trim(),
      });
      await sessionsRes.refresh();
      setStatus(`Scored answer via ${res.model_used}. Compare Keep/Fix coaching and the stronger rewrite below.`);
    });
  }

  function toggleSpeech() {
    const SpeechRec = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition);
    if (!SpeechRec) {
      setStatus('Live voice dictation is unavailable in this browser — type your answer cleanly below.');
      return;
    }
    if (recording && recRef.current) {
      recRef.current.stop();
      setRecording(false);
      setTimerRunning(false);
      return;
    }
    try {
      const rec = new SpeechRec();
      rec.continuous = true;
      rec.interimResults = true;
      rec.lang = 'en-US';
      rec.onresult = (event) => {
        const transcript = Array.from(event.results)
          .map((r) => r[0].transcript)
          .join(' ')
          .trim();
        setAnswerDraft(transcript);
      };
      rec.onerror = () => {
        setRecording(false);
      };
      rec.onend = () => {
        setRecording(false);
      };
      rec.start();
      recRef.current = rec;
      setRecording(true);
      setSecondsLeft(60);
      setTimerRunning(true);
    } catch {
      setStatus('Microphone start blocked — check browser mic permission or type your answer.');
    }
  }

  return (
    <div className="space-y-4">
      <PanelBar
        title="AI Interview Coach Studio"
        description="Practice the 5 questions this opening is most likely to ask. Get a 0–10 score, Keep/Fix coaching, and stronger résumé-backed phrasing."
      >
        {activeSession && (
          <div className="segmented" role="group" aria-label="Coach mode">
            <button type="button" aria-pressed={coachTab === 'practice'} onClick={() => setCoachTab('practice')}>
              1-Min Practice
            </button>
            <button type="button" aria-pressed={coachTab === 'flashcards'} onClick={() => setCoachTab('flashcards')}>
              Quick Cards (3 min)
            </button>
          </div>
        )}
      </PanelBar>

      <Feedback error={error || sessionsRes.loadError} status={status} />

      <GlassCard className="p-5">
        <form className="space-y-3" onSubmit={generateKit}>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-xs font-medium text-[var(--jm-text)]">
              Pick a matched job
              <select
                value={jobId}
                onChange={(e) => {
                  const id = e.target.value;
                  setJobId(id);
                  const found = jobs.find((j) => String(j.job_id) === id);
                  if (found) {
                    setCompany(found.company);
                    setRoleTitle(found.title);
                  }
                }}
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
              >
                <option value="">Custom job / paste JD…</option>
                {jobs.map((j) => (
                  <option key={j.job_id} value={j.job_id}>
                    {j.company} — {j.title} ({j.score}%)
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs font-medium text-[var(--jm-text)]">
              Company
              <input
                value={company}
                onChange={(e) => setCompany(e.target.value)}
                placeholder="e.g. GitLab, Cloudflare"
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
              />
            </label>
            <label className="text-xs font-medium text-[var(--jm-text)]">
              Role Title
              <input
                value={roleTitle}
                onChange={(e) => setRoleTitle(e.target.value)}
                placeholder="e.g. Site Reliability Engineer"
                className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
              />
            </label>
          </div>
          <textarea
            rows={2}
            value={jdText}
            onChange={(e) => setJdText(e.target.value)}
            placeholder="Optional: paste key JD requirements so the 5 questions mirror the interviewer rubric…"
            className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs text-[var(--jm-text)]"
          />
          <ActionButton type="submit" loading={busy} disabled={!jobId && (!company.trim() || !roleTitle.trim())}>
            <Sparkles className="h-4 w-4" /> Generate 5-Question Interview Kit
          </ActionButton>
        </form>
      </GlassCard>

      {sessions.length === 0 && sessionsRes.data && (
        <EmptyState icon="coach" title="No interview practice kits yet">
          Pick any matched job above or enter a target role to launch your 5-question coaching session.
        </EmptyState>
      )}

      {activeSession && (
        <div className="space-y-4">
          {/* Session Tabs */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-2">
              {sessions.slice(0, 5).map((sess) => (
                <button
                  key={sess.id}
                  type="button"
                  className="pill-toggle"
                  aria-pressed={activeSession.id === sess.id}
                  onClick={() => {
                    setActiveSessionId(sess.id);
                    setQIndex(0);
                  }}
                >
                  {sess.company} · {sess.role_title.slice(0, 28)}
                  {sess.overall_score != null ? ` (${sess.overall_score}/10)` : ''}
                </button>
              ))}
            </div>
            <ActionButton
              size="sm"
              variant="ghost"
              type="button"
              loading={busy}
              onClick={() =>
                act(async () => {
                  await request(`/api/interview-coach/sessions/${activeSession.id}`, 'DELETE');
                  setActiveSessionId(null);
                  await sessionsRes.refresh();
                })
              }
            >
              <Trash2 className="h-3.5 w-3.5" /> Delete Kit
            </ActionButton>
          </div>

          {coachTab === 'flashcards' ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {(activeSession.flashcards || []).map((card, i) => (
                <GlassCard key={i} className="space-y-2 p-4">
                  <div className="flex items-center justify-between">
                    <Pill tone="lime">Card {i + 1}</Pill>
                    <Zap className="h-4 w-4 text-emerald-400" />
                  </div>
                  <h3 className="text-sm font-bold text-[var(--jm-text)]">{card.title}</h3>
                  <p className="text-xs text-[var(--jm-muted)]">{card.prompt}</p>
                  <p className="rounded-lg border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-2.5 text-xs text-[var(--jm-text)]">
                    {card.anchor}
                  </p>
                </GlassCard>
              ))}
            </div>
          ) : (
            currentQuestion && (
              <div className="space-y-4">
                {/* 5-Question Stepper */}
                <div className="flex flex-wrap gap-2">
                  {questions.map((q, idx) => (
                    <button
                      key={q.id}
                      type="button"
                      onClick={() => setQIndex(idx)}
                      className={`flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-semibold ${
                        idx === qIndex
                          ? 'border-emerald-500/70 bg-emerald-500/15 text-emerald-300'
                          : 'border-[var(--jm-border)] bg-[var(--jm-surface)] text-[var(--jm-muted)]'
                      }`}
                    >
                      <span>Q{idx + 1}</span>
                      {q.score != null && <Pill tone={q.score >= 7.5 ? 'lime' : 'amber'}>{q.score}/10</Pill>}
                    </button>
                  ))}
                </div>

                <GlassCard className="space-y-4 p-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1">
                      <Pill tone="emerald">{currentQuestion.category}</Pill>
                      <h3 className="text-base font-bold text-[var(--jm-text)]">{currentQuestion.question}</h3>
                      <p className="text-xs text-[var(--jm-muted)]">Coaching tip: {currentQuestion.tip}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Pill tone={secondsLeft <= 10 ? 'amber' : 'neutral'}>
                        <Clock className="h-3 w-3" /> {secondsLeft}s
                      </Pill>
                      <ActionButton
                        size="sm"
                        variant="secondary"
                        type="button"
                        onClick={() => {
                          if (!timerRunning) {
                            setSecondsLeft(60);
                            setTimerRunning(true);
                          } else {
                            setTimerRunning(false);
                          }
                        }}
                      >
                        {timerRunning ? 'Pause 1m Timer' : 'Start 1m Timer'}
                      </ActionButton>
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-medium text-[var(--jm-muted)]">
                        Speak out loud or type your answer (transcript stays local in your workspace)
                      </span>
                      <ActionButton size="sm" variant={recording ? 'danger' : 'secondary'} type="button" onClick={toggleSpeech}>
                        {recording ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
                        {recording ? 'Stop Voice' : 'Speak Answer (Mic)'}
                      </ActionButton>
                    </div>
                    <textarea
                      rows={5}
                      value={answerDraft}
                      onChange={(e) => setAnswerDraft(e.target.value)}
                      placeholder="Explain your Situation, Action, Technical Decision, and measurable Result…"
                      className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3 py-2 text-xs leading-relaxed text-[var(--jm-text)]"
                    />
                    <div className="flex flex-wrap gap-2">
                      <ActionButton type="button" loading={busy} disabled={answerDraft.trim().length < 5} onClick={evaluateAnswer}>
                        <Award className="h-4 w-4" /> Score &amp; Coach Answer
                      </ActionButton>
                    </div>
                  </div>

                  {currentQuestion.score != null && (
                    <div className="space-y-3 border-t border-[var(--jm-border)] pt-4">
                      <div className="flex flex-wrap items-center gap-3">
                        <Pill tone={currentQuestion.score >= 7.5 ? 'lime' : 'amber'}>
                          Score: {currentQuestion.score} / 10
                        </Pill>
                        {currentQuestion.follow_up && (
                          <span className="text-xs text-[var(--jm-muted)]">
                            Likely follow-up: <strong className="text-[var(--jm-text)]">{currentQuestion.follow_up}</strong>
                          </span>
                        )}
                      </div>

                      <div className="grid gap-3 sm:grid-cols-2">
                        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs">
                          <strong className="text-emerald-300">KEEP</strong>
                          <p className="mt-1 text-[var(--jm-text)]">{currentQuestion.keep}</p>
                        </div>
                        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs">
                          <strong className="text-amber-300">FIX</strong>
                          <p className="mt-1 text-[var(--jm-text)]">{currentQuestion.fix}</p>
                        </div>
                      </div>

                      <div className="rounded-xl border border-[var(--jm-border-strong)] bg-[var(--jm-elevated)] p-4 text-xs">
                        <strong className="text-emerald-400">Stronger Answer · From Your Résumé</strong>
                        <p className="mt-1.5 whitespace-pre-wrap leading-relaxed text-[var(--jm-text)]">
                          {currentQuestion.stronger_answer}
                        </p>
                        {!!currentQuestion.missing_metrics?.length && (
                          <p className="mt-2 text-[11px] text-amber-300">
                            Gaps to fill in before your call: {currentQuestion.missing_metrics.join(' · ')}
                          </p>
                        )}
                      </div>
                    </div>
                  )}
                </GlassCard>
              </div>
            )
          )}
        </div>
      )}
    </div>
  );
}
