'use client';

import { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Download,
  Eye,
  FileCheck2,
  FileText,
  Gauge,
  Plus,
  Save,
  Sparkles,
  Trash2,
  Upload,
  Wand2,
} from 'lucide-react';
import { ActionButton, GlassCard, Pill } from '../../components/ui';
import { request, useAction } from '../../lib/client';
import { Feedback, PanelBar } from '../../components/workspace-ui';

const FALLBACK_TEMPLATES = [
  {
    id: 'classic_jake',
    rendercv_theme: 'sb2nov',
    name: "Jake's / sb2nov Engineering",
    tag: 'RenderCV · 99% ATS',
    description: 'MIT/Big-Tech sb2nov Typst layout with crisp rules & right-aligned dates.',
  },
  {
    id: 'executive_devops',
    rendercv_theme: 'engineeringclassic',
    name: 'Engineering Classic Lead',
    tag: 'RenderCV · Senior/SRE',
    description: 'Executive engineering hierarchy built with RenderCV Typst.',
  },
  {
    id: 'modern_emerald',
    rendercv_theme: 'moderncv',
    name: 'ModernCV Clean Slate',
    tag: 'RenderCV · Clean',
    description: 'Balanced ModernCV typographic layout with clean accent section bars.',
  },
  {
    id: 'india_tech_dense',
    rendercv_theme: 'engineeringresumes',
    name: 'EngineeringResumes Stack-First',
    tag: 'RenderCV · India/Global',
    description: 'Leads with categorized stack right above experience.',
  },
  {
    id: 'compact_one_page',
    rendercv_theme: 'harvard',
    name: 'Harvard Compact 1-Pager',
    tag: 'RenderCV · 1-Page Dense',
    description: 'Tight Harvard Typst margins built to fit rich profiles on one page.',
  },
];

export default function ResumeStudioPanel() {
  const [templates, setTemplates] = useState(FALLBACK_TEMPLATES);
  const [templateId, setTemplateId] = useState('classic_jake');
  const [draft, setDraft] = useState(null);
  const [uploadedResume, setUploadedResume] = useState(null);
  const [savedResumes, setSavedResumes] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [selectedJobId, setSelectedJobId] = useState('');
  const [targetJd, setTargetJd] = useState('');
  const [rawPaste, setRawPaste] = useState('');
  const [rightTab, setRightTab] = useState('preview');
  const [analysis, setAnalysis] = useState(null);
  const [previewData, setPreviewData] = useState(null);
  const [tailorResult, setTailorResult] = useState(null);
  const [saveTitle, setSaveTitle] = useState('ATS Master Resume - DevOps & SRE');
  const [newSkill, setNewSkill] = useState('');
  const [status, setStatus] = useState('');
  const [loadError, setLoadError] = useState('');
  const { busy, error, act } = useAction();

  async function refreshPreview(nextTemplateId, nextDraft) {
    if (!nextDraft) return;
    try {
      const rendered = await request('/api/resume-studio/render-preview', 'POST', {
        template_id: nextTemplateId,
        draft: nextDraft,
      });
      setPreviewData(rendered);
    } catch {
      // ignore transient compile preview failure
    }
  }

  useEffect(() => {
    let active = true;
    request('/api/resume-studio/state')
      .then(async (data) => {
        if (!active) return;
        setDraft(data.draft);
        setUploadedResume(data.uploaded_resume || null);
        if (data.templates?.length) setTemplates(data.templates);
        setSavedResumes(data.saved_resumes || []);
        setJobs(data.jobs || []);
        try {
          const [scored, rendered] = await Promise.all([
            request('/api/resume-studio/analyze', 'POST', { draft: data.draft }),
            request('/api/resume-studio/render-preview', 'POST', {
              template_id: 'classic_jake',
              draft: data.draft,
            }),
          ]);
          if (active) {
            setAnalysis(scored);
            setPreviewData(rendered);
          }
        } catch {
          // initial auto-score/render can stay silent if incomplete
        }
      })
      .catch((err) => {
        if (active) setLoadError(err.message);
      });
    return () => {
      active = false;
    };
  }, []);

  function updateField(key, val) {
    setDraft((prev) => ({ ...(prev || {}), [key]: val }));
  }

  function addSkill(skillVal) {
    const clean = (skillVal || newSkill).trim();
    if (!clean || !draft) return;
    if ((draft.skills || []).some((s) => s.toLowerCase() === clean.toLowerCase())) return;
    updateField('skills', [...(draft.skills || []), clean]);
    if (!skillVal) setNewSkill('');
  }

  function updateBullet(roleIdx, bIdx, val) {
    setDraft((prev) => {
      const next = [...(prev.work_history || [])];
      const entry = { ...next[roleIdx] };
      const bullets = [...(entry.highlights || entry.bullets || [])];
      bullets[bIdx] = val;
      entry.highlights = bullets;
      next[roleIdx] = entry;
      return { ...prev, work_history: next };
    });
  }

  function addBullet(roleIdx) {
    setDraft((prev) => {
      const next = [...(prev.work_history || [])];
      const entry = { ...next[roleIdx] };
      entry.highlights = [
        ...(entry.highlights || entry.bullets || []),
        'Automated deployment or reliability improvement achieving [add: X%] impact.',
      ];
      next[roleIdx] = entry;
      return { ...prev, work_history: next };
    });
  }

  function applyRewrite(original, improved) {
    if (!draft) return;
    setDraft((prev) => {
      const next = (prev.work_history || []).map((exp) => {
        const bullets = exp.highlights || exp.bullets || [];
        const updated = bullets.map((b) => (b.trim() === original.trim() ? improved : b));
        return { ...exp, highlights: updated };
      });
      return { ...prev, work_history: next };
    });
    setStatus('Applied stronger bullet into your draft. Click Refresh Preview or Score ATS Readiness to inspect.');
  }

  function runAnalyze() {
    if (!draft) return;
    act(async () => {
      setStatus('');
      const res = await request('/api/resume-studio/analyze', 'POST', {
        draft,
        raw_text: rawPaste,
        job_id: selectedJobId ? Number(selectedJobId) : null,
        target_jd: targetJd,
      });
      setAnalysis(res);
      setRightTab('score');
      setStatus(`ATS Readiness scored ${res.total_score}/100 across ${res.market_jobs_sampled} benchmark JD(s).`);
    });
  }

  function runTailor() {
    if (!draft) return;
    if (!selectedJobId && !targetJd.trim()) {
      setStatus('Select a matched job or paste a JD first so Role Tailor can prioritize your verified facts.');
      return;
    }
    act(async () => {
      setStatus('');
      const res = await request('/api/resume-studio/tailor', 'POST', {
        draft,
        job_id: selectedJobId ? Number(selectedJobId) : null,
        target_jd: targetJd,
      });
      setDraft(res.tailored_draft);
      setTailorResult(res);
      setAnalysis(res.analysis);
      await refreshPreview(templateId, res.tailored_draft);
      setRightTab('preview');
      setStatus(
        `Role-tailored verified skills & bullets (${res.before_score} -> ${res.after_score}/100 ATS score).`
      );
    });
  }

  function renderRealPreview(nextTpl = templateId) {
    if (!draft) return;
    act(async () => {
      setStatus('');
      const rendered = await request('/api/resume-studio/render-preview', 'POST', {
        template_id: nextTpl,
        draft,
      });
      setPreviewData(rendered);
      setRightTab('preview');
      setStatus(`Rendered ${rendered.page_count} Typst page(s) using ${nextTpl}.`);
    });
  }

  function handleOriginalUpload(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    act(async () => {
      setStatus('');
      const form = new FormData();
      form.append('file', file);
      const uploaded = await request('/api/resumes', 'POST', form);
      setUploadedResume({
        id: uploaded.id,
        filename: uploaded.filename,
        content_type: uploaded.content_type,
        has_file: true,
        char_count: uploaded.char_count,
      });
      setStatus(
        `Saved original file "${uploaded.filename}" (${uploaded.char_count} chars extracted). Direct ATS applications now attach this exact PDF by default.`
      );
    });
    event.target.value = '';
  }

  function saveVersion() {
    if (!draft || !saveTitle.trim()) return;
    act(async () => {
      setStatus('');
      const saved = await request('/api/resume-studio/save', 'POST', {
        title: saveTitle.trim(),
        template_id: templateId,
        target_role: draft.headline || '',
        job_id: selectedJobId ? Number(selectedJobId) : null,
        draft,
      });
      setSavedResumes((prev) => [saved, ...prev.filter((d) => d.id !== saved.id)]);
      setStatus(`Saved "${saved.title}" (${templateId}).`);
    });
  }

  function downloadPdf() {
    if (!draft) return;
    act(async () => {
      setStatus('');
      const response = await fetch('/api/resume-studio/export-pdf', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          template_id: templateId,
          job_id: selectedJobId ? Number(selectedJobId) : null,
          draft,
        }),
      });
      if (!response.ok) throw new Error('Could not export PDF');
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Resume_${templateId}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
      setStatus(`Downloaded RenderCV Typst PDF (${templates.find((t) => t.id === templateId)?.name}).`);
    });
  }

  function loadSaved(doc) {
    try {
      const parsed = JSON.parse(doc.content);
      if (parsed?.draft) {
        setDraft(parsed.draft);
        const nextTpl = parsed.template_id || templateId;
        if (parsed.template_id) setTemplateId(parsed.template_id);
        refreshPreview(nextTpl, parsed.draft);
      }
      setSaveTitle(doc.title);
      setStatus(`Loaded saved version "${doc.title}".`);
    } catch {
      setRawPaste(doc.content);
      setStatus(`Loaded "${doc.title}" into Raw Text Scorer.`);
    }
  }

  return (
    <div className="space-y-4">
      <PanelBar
        title="ATS Résumé Designer & Role Tailor"
        description="RenderCV + Typst publication templates, role-based tailoring strictly from your verified facts, and direct original-PDF attachment for applications."
      >
        <ActionButton size="sm" variant="secondary" type="button" loading={busy} onClick={runAnalyze}>
          <Gauge className="h-3.5 w-3.5" /> Score ATS
        </ActionButton>
        <ActionButton size="sm" variant="secondary" type="button" loading={busy} onClick={runTailor}>
          <Wand2 className="h-3.5 w-3.5" /> Tailor to Role
        </ActionButton>
        <ActionButton size="sm" variant="secondary" type="button" loading={busy} onClick={saveVersion}>
          <Save className="h-3.5 w-3.5" /> Save Version
        </ActionButton>
        <ActionButton size="sm" type="button" loading={busy} onClick={downloadPdf}>
          <Download className="h-3.5 w-3.5" /> Download RenderCV PDF
        </ActionButton>
      </PanelBar>

      <Feedback error={error || loadError} status={status} />

      {/* Original Uploaded Résumé Vault Strip */}
      <GlassCard className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400">
              <FileCheck2 className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <strong className="text-sm text-[var(--jm-text)]">Uploaded Original Résumé (Used for Direct ATS Applying)</strong>
                <Pill tone={uploadedResume?.has_file ? 'emerald' : 'amber'}>
                  {uploadedResume?.has_file ? 'Original Binary Stored' : 'Metadata Only — Re-upload PDF Once'}
                </Pill>
              </div>
              <p className="mt-0.5 text-xs text-[var(--jm-muted)]">
                {uploadedResume?.filename
                  ? `Active file: ${uploadedResume.filename}${uploadedResume.has_file ? ' · Chrome Companion & Direct ATS runs auto-attach this exact PDF by default.' : ' · Upload your PDF again below so Direct ATS forms can auto-attach the binary file.'}`
                  : 'Upload your original formatted PDF/DOCX résumé so Direct ATS forms attach your exact file without needing to rebuild from scratch.'}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {uploadedResume?.has_file && (
              <a
                href="/api/resumes/current/file"
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-[var(--jm-border-strong)] bg-[var(--jm-elevated)] px-3 text-xs font-semibold text-[var(--jm-text)] hover:border-emerald-400"
              >
                <Download className="h-3.5 w-3.5" /> Download Original
              </a>
            )}
            <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-emerald-400/30 bg-[var(--jm-accent)] px-3 text-xs font-semibold text-[var(--jm-accent-ink)] hover:brightness-110">
              <Upload className="h-3.5 w-3.5" />
              <span>{uploadedResume?.has_file ? 'Replace Original PDF' : 'Upload Original PDF'}</span>
              <input
                type="file"
                accept=".pdf,.docx,.txt"
                className="sr-only"
                onChange={handleOriginalUpload}
              />
            </label>
          </div>
        </div>
      </GlassCard>

      {/* Open-Source RenderCV Typst Templates */}
      <GlassCard className="p-4">
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <strong className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--jm-muted)]">
            <FileText className="h-3.5 w-3.5 text-emerald-400" /> Open-Source RenderCV + Typst Templates ({templates.length})
          </strong>
          {analysis && (
            <Pill tone={analysis.total_score >= 78 ? 'emerald' : analysis.total_score >= 58 ? 'amber' : 'rose'}>
              ATS Readiness: {analysis.total_score} / 100
            </Pill>
          )}
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
          {templates.map((tpl) => {
            const active = tpl.id === templateId;
            return (
              <button
                key={tpl.id}
                type="button"
                onClick={() => {
                  setTemplateId(tpl.id);
                  if (draft) refreshPreview(tpl.id, draft);
                }}
                className={`flex h-full flex-col items-start justify-start gap-1.5 rounded-xl border p-3 text-left font-normal transition ${
                  active
                    ? 'border-emerald-500 bg-emerald-500/10'
                    : 'border-[var(--jm-border)] bg-[var(--jm-elevated)] hover:border-emerald-500/50'
                }`}
              >
                <span className="block text-xs font-bold leading-snug text-[var(--jm-text)]">{tpl.name}</span>
                <Pill tone={active ? 'emerald' : 'neutral'}>{tpl.tag}</Pill>
                <p className="text-[11px] leading-snug text-[var(--jm-muted)]">{tpl.description}</p>
              </button>
            );
          })}
        </div>
      </GlassCard>

      {!draft && !loadError && <p role="status">Loading Résumé Studio…</p>}

      {draft && (
        <div className="grid gap-4 lg:grid-cols-12">
          {/* LEFT: Structured Sections & Role Tailoring */}
          <div className="space-y-4 lg:col-span-5">
            <GlassCard className="space-y-3 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong className="text-sm text-[var(--jm-text)]">1. Target Role &amp; JD Alignment</strong>
                {savedResumes.length > 0 && (
                  <select
                    aria-label="Load saved resume"
                    defaultValue=""
                    onChange={(e) => {
                      const found = savedResumes.find((d) => d.id === e.target.value);
                      if (found) loadSaved(found);
                    }}
                    className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1 text-xs text-[var(--jm-text)]"
                  >
                    <option value="">Load saved ({savedResumes.length})…</option>
                    {savedResumes.map((doc) => (
                      <option key={doc.id} value={doc.id}>
                        {doc.title}
                      </option>
                    ))}
                  </select>
                )}
              </div>

              <div className="grid gap-2 sm:grid-cols-2">
                <label className="text-xs text-[var(--jm-muted)]">
                  Target Matched Job
                  <select
                    value={selectedJobId}
                    onChange={(e) => setSelectedJobId(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                  >
                    <option value="">Live Market Aggregate (Top 35 roles)</option>
                    {jobs.map((j) => (
                      <option key={j.job_id} value={j.job_id}>
                        {j.company} — {j.title} ({j.score ?? '?'}%)
                      </option>
                    ))}
                  </select>
                </label>
                <label className="text-xs text-[var(--jm-muted)]">
                  Version Name
                  <input
                    value={saveTitle}
                    onChange={(e) => setSaveTitle(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                  />
                </label>
              </div>

              <textarea
                rows={3}
                value={targetJd}
                onChange={(e) => setTargetJd(e.target.value)}
                placeholder="Paste any job description here to score exact keyword overlap or run 1-click Role Tailor…"
                className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
              />

              {tailorResult && (
                <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-2.5 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-emerald-300">
                      Tailored for target role: ATS score {tailorResult.before_score} → {tailorResult.after_score}/100
                    </span>
                    {tailorResult.job_match_score != null && (
                      <Pill tone="sky">Job Match: {tailorResult.job_match_score}%</Pill>
                    )}
                  </div>
                  {!!tailorResult.missing_skills?.length && (
                    <p className="mt-1 text-[11px] text-[var(--jm-muted)]">
                      Unverified JD skills excluded to keep résumé honest: {tailorResult.missing_skills.slice(0, 6).join(', ')}
                    </p>
                  )}
                </div>
              )}
            </GlassCard>

            <GlassCard className="space-y-3 p-4">
              <details open>
                <summary className="cursor-pointer text-sm font-bold text-[var(--jm-text)]">
                  2. Contact Header &amp; Summary
                </summary>
                <div className="mt-3 space-y-2.5">
                  <div className="grid gap-2 sm:grid-cols-2">
                    <input
                      value={draft.full_name}
                      onChange={(e) => updateField('full_name', e.target.value)}
                      placeholder="Full Name"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                    <input
                      value={draft.headline}
                      onChange={(e) => updateField('headline', e.target.value)}
                      placeholder="Headline (e.g. AWS DevOps & SRE)"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                    <input
                      value={draft.email}
                      onChange={(e) => updateField('email', e.target.value)}
                      placeholder="Email"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                    <input
                      value={draft.phone}
                      onChange={(e) => updateField('phone', e.target.value)}
                      placeholder="Phone (+91 ...)"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                    <input
                      value={draft.location}
                      onChange={(e) => updateField('location', e.target.value)}
                      placeholder="Chennai, India"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                    <input
                      value={draft.linkedin_url}
                      onChange={(e) => updateField('linkedin_url', e.target.value)}
                      placeholder="LinkedIn URL"
                      className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                  </div>
                  <textarea
                    rows={3}
                    value={draft.summary}
                    onChange={(e) => updateField('summary', e.target.value)}
                    placeholder="2-line crisp executive summary: verified years + cloud/container/CI-CD impact…"
                    className="w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                  />
                </div>
              </details>
            </GlassCard>

            <GlassCard className="space-y-3 p-4">
              <details open>
                <summary className="cursor-pointer text-sm font-bold text-[var(--jm-text)]">
                  3. Verified Technical Stack ({(draft.skills || []).length})
                </summary>
                <div className="mt-3 space-y-2.5">
                  <div className="flex items-center gap-2">
                    <input
                      value={newSkill}
                      onChange={(e) => setNewSkill(e.target.value)}
                      placeholder="Add verified skill…"
                      className="flex-1 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-2.5 py-1 text-xs text-[var(--jm-text)]"
                    />
                    <ActionButton size="sm" variant="secondary" type="button" onClick={() => addSkill()}>
                      <Plus className="h-3.5 w-3.5" /> Add
                    </ActionButton>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {(draft.skills || []).map((s) => (
                      <button
                        key={s}
                        type="button"
                        onClick={() => updateField('skills', (draft.skills || []).filter((k) => k !== s))}
                        className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300 hover:border-rose-400"
                        title="Click to remove"
                      >
                        {s} ×
                      </button>
                    ))}
                  </div>
                </div>
              </details>
            </GlassCard>

            <GlassCard className="space-y-3 p-4">
              <details open>
                <summary className="cursor-pointer text-sm font-bold text-[var(--jm-text)]">
                  4. Experience Bullets &amp; Raw Text Scorer
                </summary>
                <div className="mt-3 space-y-3">
                  {(draft.work_history || []).map((exp, rIdx) => (
                    <div
                      key={rIdx}
                      className="space-y-2 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-[var(--jm-text)]">
                        <span>
                          {exp.title || 'Role'} {exp.company ? `@ ${exp.company}` : ''}{' '}
                          {exp.period ? `(${exp.period})` : ''}
                        </span>
                        <button
                          type="button"
                          onClick={() => addBullet(rIdx)}
                          className="text-[11px] font-semibold text-emerald-400 hover:underline"
                        >
                          + Bullet
                        </button>
                      </div>
                      {(exp.highlights || exp.bullets || []).map((b, bIdx) => (
                        <div key={bIdx} className="flex items-start gap-1.5">
                          <textarea
                            rows={2}
                            value={b}
                            onChange={(e) => updateBullet(rIdx, bIdx, e.target.value)}
                            className="flex-1 rounded-lg border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2 py-1 text-xs text-[var(--jm-text)]"
                          />
                          <button
                            type="button"
                            aria-label="Remove bullet"
                            onClick={() => {
                              setDraft((prev) => {
                                const next = [...(prev.work_history || [])];
                                const entry = { ...next[rIdx] };
                                entry.highlights = (entry.highlights || entry.bullets || []).filter((_, j) => j !== bIdx);
                                next[rIdx] = entry;
                                return { ...prev, work_history: next };
                              });
                            }}
                            className="rounded-lg p-1 text-[var(--jm-muted)] hover:text-rose-400"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  ))}

                  <details className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs">
                    <summary className="cursor-pointer font-semibold text-[var(--jm-text)]">
                      Paste external résumé text to score directly
                    </summary>
                    <textarea
                      rows={4}
                      value={rawPaste}
                      onChange={(e) => setRawPaste(e.target.value)}
                      placeholder="Paste plain text from any PDF/DOCX résumé to score it directly…"
                      className="mt-2 w-full rounded-xl border border-[var(--jm-border)] bg-[var(--jm-surface)] px-2.5 py-1.5 text-xs text-[var(--jm-text)]"
                    />
                  </details>
                </div>
              </details>
            </GlassCard>
          </div>

          {/* RIGHT: Pixel-Exact Typst Page Preview OR Honest ATS Score Breakdown */}
          <div className="space-y-4 lg:col-span-7">
            <GlassCard className="p-4">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-[var(--jm-border)] pb-3">
                <div className="flex flex-wrap gap-2">
                  <ActionButton
                    size="sm"
                    variant={rightTab === 'preview' ? 'primary' : 'secondary'}
                    type="button"
                    onClick={() => setRightTab('preview')}
                  >
                    <Eye className="h-3.5 w-3.5" /> Real Typst Pages ({previewData?.page_count ?? 1})
                  </ActionButton>
                  <ActionButton
                    size="sm"
                    variant={rightTab === 'score' ? 'primary' : 'secondary'}
                    type="button"
                    onClick={() => setRightTab('score')}
                  >
                    <Gauge className="h-3.5 w-3.5" /> ATS Readiness ({analysis?.total_score ?? '—'}/100)
                  </ActionButton>
                  <ActionButton
                    size="sm"
                    variant="secondary"
                    type="button"
                    loading={busy}
                    onClick={() => renderRealPreview(templateId)}
                  >
                    Refresh Typst Render
                  </ActionButton>
                </div>
                {analysis && (
                  <span className="text-[11px] text-[var(--jm-muted)]">
                    {analysis.word_count} words · {analysis.quantified_bullets}/{analysis.bullet_count} quantified bullets
                  </span>
                )}
              </div>

              {rightTab === 'preview' && (
                <div className="space-y-3">
                  {previewData?.pages?.length ? (
                    <div className="space-y-4">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--jm-muted)]">
                        <span>
                          Compiled via <strong className="text-[var(--jm-text)]">RenderCV + Typst</strong> (
                          {templates.find((t) => t.id === templateId)?.name}) ·{' '}
                          {Math.round((previewData.pdf_bytes || 0) / 1024)} KB PDF
                        </span>
                        <Pill tone="emerald">Pixel-exact output match</Pill>
                      </div>
                      {previewData.pages.map((pageUrl, idx) => (
                        <div
                          key={idx}
                          className="overflow-hidden rounded-xl border border-[var(--jm-border-strong)] bg-white shadow-md"
                        >
                          <img
                            src={pageUrl}
                            alt={`Compiled résumé page ${idx + 1}`}
                            className="block h-auto w-full"
                          />
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-6 text-center text-xs text-[var(--jm-muted)]">
                      Click <strong>Refresh Typst Render</strong> above to compile live RenderCV pages.
                    </div>
                  )}
                </div>
              )}

              {rightTab === 'score' && analysis && (
                <div className="space-y-4">
                  <div className="grid gap-3 sm:grid-cols-12">
                    <div className="flex flex-col items-center justify-center rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-4 sm:col-span-4">
                      <span className="text-[11px] font-bold uppercase tracking-wider text-[var(--jm-muted)]">
                        ATS Score
                      </span>
                      <span className="mt-1 text-4xl font-extrabold text-emerald-400">{analysis.total_score}</span>
                      <span className="text-xs text-[var(--jm-muted)]">out of 100</span>
                    </div>
                    <div className="space-y-2 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3.5 sm:col-span-8">
                      {analysis.pillars.map((p) => (
                        <div key={p.key} className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-medium text-[var(--jm-text)]">{p.label}</span>
                          <span className="font-mono font-semibold text-emerald-400">
                            {p.score} / {p.max}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {[
                      ['email', 'Email OK'],
                      ['phone', 'Phone OK'],
                      ['linkedin', 'LinkedIn OK'],
                      ['word_band_ok', 'Word Count Ideal'],
                      ['no_first_person', 'No "I/My/We"'],
                    ].map(([k, lbl]) => (
                      <Pill key={k} tone={analysis.checks?.[k] ? 'emerald' : 'amber'}>
                        <CheckCircle2 className="mr-1 inline h-3 w-3" /> {lbl}
                      </Pill>
                    ))}
                  </div>

                  <div className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3.5">
                    <strong className="text-xs uppercase tracking-wider text-[var(--jm-muted)]">
                      Live JD Keywords ({analysis.market_jobs_sampled} Real Job(s) Sampled)
                    </strong>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {analysis.matched_keywords.map((k) => (
                        <Pill key={k.keyword} tone="emerald">
                          ✓ {k.keyword} ({k.market_pct}%)
                        </Pill>
                      ))}
                      {analysis.missing_keywords.map((k) => (
                        <button
                          key={k.keyword}
                          type="button"
                          onClick={() => addSkill(k.keyword)}
                          className="rounded-full border border-amber-500/40 bg-amber-500/10 px-2.5 py-0.5 text-[11px] font-medium text-amber-300 hover:border-emerald-400"
                          title="Click only if you have hands-on experience to add this keyword"
                        >
                          + {k.keyword} ({k.market_pct}%)
                        </button>
                      ))}
                    </div>
                  </div>

                  {!!analysis.suggestions?.length && (
                    <div className="space-y-2">
                      <strong className="text-xs uppercase tracking-wider text-[var(--jm-muted)]">
                        Actionable ATS Suggestions
                      </strong>
                      {analysis.suggestions.map((s, idx) => (
                        <div
                          key={idx}
                          className="rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs"
                        >
                          <div className="flex items-center gap-2 font-semibold text-[var(--jm-text)]">
                            <Pill tone={s.priority === 'High' ? 'rose' : s.priority === 'Medium' ? 'amber' : 'sky'}>
                              {s.priority}
                            </Pill>
                            <span>{s.title}</span>
                          </div>
                          <p className="mt-1 text-[var(--jm-muted)]">{s.detail}</p>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="space-y-2.5">
                    <strong className="flex items-center gap-1.5 text-xs uppercase tracking-wider text-[var(--jm-muted)]">
                      <Sparkles className="h-3.5 w-3.5 text-emerald-400" /> Grounded Rewrites &amp; Benchmark Examples
                    </strong>
                    {analysis.bullet_rewrites?.map((rw, idx) => (
                      <div
                        key={idx}
                        className="space-y-1.5 rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <Pill tone="lime">{rw.focus}</Pill>
                          <ActionButton
                            size="sm"
                            variant="secondary"
                            type="button"
                            onClick={() => applyRewrite(rw.original, rw.improved)}
                          >
                            Apply to Draft
                          </ActionButton>
                        </div>
                        <p className="text-[var(--jm-muted)]">
                          <strong>Current:</strong> {rw.original}
                        </p>
                        <p className="text-[var(--jm-text)]">
                          <strong>Stronger ATS Rewrite:</strong> {rw.improved}
                        </p>
                      </div>
                    ))}
                    {analysis.realtime_examples?.map((ex, idx) => (
                      <div
                        key={idx}
                        className="space-y-1 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] p-3 text-xs"
                      >
                        <div className="font-bold text-[var(--jm-text)]">{ex.category}</div>
                        <p className="text-rose-300">
                          <strong>Weak:</strong> {ex.weak}
                        </p>
                        <p className="text-emerald-300">
                          <strong>Benchmark Standard:</strong> {ex.strong}
                        </p>
                        <p className="text-[11px] text-[var(--jm-muted)]">{ex.why}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </GlassCard>
          </div>
        </div>
      )}
    </div>
  );
}
