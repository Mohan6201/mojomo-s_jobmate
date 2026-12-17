import PreviewControl from '../../components/preview-control';
import { ToggleSwitch } from '../../components/ui';
import ProfileCard from './ProfileCard';

export default function AutomationDefaultsSection({ prefs, setPrefs, onSavePreferences, busy, openPanel }) {
  if (!prefs) return null;

  const notifications = prefs.notifications || {
    job_digest: true,
    review_reminders: true,
    outreach_reminders: true,
  };

  function toggleNotification(key) {
    const next = {
      ...prefs,
      notifications: { ...notifications, [key]: !notifications[key] },
    };
    setPrefs(next);
  }

  return (
    <section id="profile-controls" className="profile-section-group" aria-label="Defaults and controls">
      <h2 className="section-eyebrow">Defaults &amp; controls</h2>

      <ProfileCard
        title="Application facts & consent"
        summary={`Notice: ${prefs.notice_days ?? 'unset'} days · Approval: ${prefs.approval_required ? 'Required' : 'Auto'} · Tone: ${prefs.outreach_tone}`}
      >
        <div className="stack-md">
          <div className="form-pair">
            <label>
              Notice period (days, 0 = immediate)
              <input
                type="number"
                min="0"
                max="365"
                value={prefs.notice_days ?? ''}
                onChange={(e) =>
                  setPrefs({
                    ...prefs,
                    notice_days: e.target.value === '' ? null : Number(e.target.value),
                  })
                }
              />
            </label>
            <label>
              Default outreach tone
              <select
                value={prefs.outreach_tone || 'formal'}
                onChange={(e) => setPrefs({ ...prefs, outreach_tone: e.target.value })}
              >
                <option value="warm">Warm</option>
                <option value="concise">Concise</option>
                <option value="formal">Professional</option>
                <option value="confident">Confident</option>
              </select>
            </label>
          </div>

          <label>
            How did you hear about this position?
            <textarea
              maxLength={600}
              value={prefs.discovery_answer || ''}
              onChange={(e) => setPrefs({ ...prefs, discovery_answer: e.target.value })}
            />
          </label>
          <label>
            What are your career goals?
            <textarea
              maxLength={600}
              value={prefs.career_goal_answer || ''}
              onChange={(e) => setPrefs({ ...prefs, career_goal_answer: e.target.value })}
            />
          </label>
          <div className="space-y-2">
            <ToggleSwitch
              checked={prefs.tailor_resume ?? true}
              onChange={(next) => setPrefs({ ...prefs, tailor_resume: next })}
              label="Prioritize matching skills in résumé previews"
              description="Highlight overlapping domain keywords ahead of unrelated résumé lines."
            />
            <ToggleSwitch
              checked={Boolean(prefs.reuse_answers)}
              onChange={(next) => setPrefs({ ...prefs, reuse_answers: next })}
              label="Reuse saved screening answers in dry-run proposals"
              description="Populate verified discovery, goal, and authorization defaults automatically."
            />
            <ToggleSwitch
              checked={Boolean(prefs.channels?.employer_ats?.enabled)}
              onChange={(next) =>
                setPrefs({
                  ...prefs,
                  channels: {
                    ...prefs.channels,
                    employer_ats: {
                      ...prefs.channels?.employer_ats,
                      enabled: next,
                    },
                  },
                })
              }
              label="Enable Employer ATS dry-run previews"
              description="Allow queuing direct Greenhouse, Lever, and Ashby application form previews."
            />
          </div>
          <div className="save-row">
            <button type="button" disabled={busy} onClick={() => onSavePreferences(prefs)}>
              Save application defaults
            </button>
          </div>
        </div>
      </ProfileCard>

      <ProfileCard title="Preview queue & notifications" summary="Queue pause control and workspace reminders">
        <div className="stack-md">
          <PreviewControl />
          <div className="space-y-2">
            <ToggleSwitch
              checked={notifications.job_digest}
              onChange={() => toggleNotification('job_digest')}
              label="Daily job match digest summaries"
              description="Automatically notify paired Telegram / WhatsApp channels on new high-fit matches."
            />
            <ToggleSwitch
              checked={notifications.review_reminders}
              onChange={() => toggleNotification('review_reminders')}
              label="Dry-run review reminders"
              description="Surface pending dry-run approvals in your workspace briefings."
            />
            <ToggleSwitch
              checked={notifications.outreach_reminders}
              onChange={() => toggleNotification('outreach_reminders')}
              label="Outreach follow-up reminders"
              description="Track unanswered referral and recruiter outreach drafts cleanly."
            />
          </div>
          <div className="toolbar">
            <button type="button" disabled={busy} onClick={() => onSavePreferences(prefs)}>
              Save notification preferences
            </button>
            <button type="button" className="secondary" onClick={() => openPanel('Settings')}>
              Manage job boards &amp; outreach
            </button>
          </div>
        </div>
      </ProfileCard>
    </section>
  );
}
