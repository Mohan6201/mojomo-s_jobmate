import { lazy, Suspense, useRef, useState } from 'react';
import PreviewControl from './preview-control';

const SettingsPanel = lazy(() => import('../features/settings/SettingsPanel'));

const tour = [
  ['Profile', 'Upload your résumé and approve the skills and experience Jobmate can use.'],
  ['Matches', 'Filter by target role, inspect match breakdowns, and attach verified referrals or portals.'],
  ['Dry runs', 'Inspect employer form fields, edit answers, and copy approved autofill packets.'],
  ['Applications', 'Track saved postings, employer receipts, interview calendars, and outreach drafts.'],
];

export default function QuickSettings({ openPanel, view }) {
  const dialog = useRef(null);
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(null);

  function navigate(page) {
    dialog.current?.close();
    openPanel(page);
  }

  return (
    <>
      <button
        type="button"
        className="secondary"
        aria-haspopup="dialog"
        onClick={() => {
          setStep(null);
          setOpen(true);
          dialog.current?.showModal();
        }}
      >
        Quick settings
      </button>
      <dialog
        ref={dialog}
        className="settings-drawer"
        aria-labelledby="drawer-title"
        onClose={() => setOpen(false)}
      >
        <header className="panel-bar">
          <h2 id="drawer-title">Quick settings</h2>
          <button type="button" aria-label="Close quick settings" onClick={() => dialog.current?.close()}>
            ×
          </button>
        </header>
        {open && (
          <>
            <div className="drawer-links">
              <button type="button" onClick={() => navigate('Profile')}>
                Manage résumé and profile
              </button>
              <button type="button" className="secondary" onClick={() => navigate('Settings')}>
                Full settings
              </button>
              <button type="button" className="quiet" onClick={() => setStep(step === null ? 0 : null)}>
                {step === null ? 'Workspace tour' : 'Hide tour'}
              </button>
            </div>

            {step !== null && (
              <section className="card tour-card" aria-live="polite">
                <p className="subtle">
                  Step {step + 1} of {tour.length}
                </p>
                <h3>{tour[step][0]}</h3>
                <p>{tour[step][1]}</p>
                <div className="toolbar">
                  <button type="button" onClick={() => navigate(tour[step][0])}>
                    Open {tour[step][0]}
                  </button>
                  {step > 0 && (
                    <button type="button" className="secondary" onClick={() => setStep(step - 1)}>
                      Previous
                    </button>
                  )}
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setStep(step + 1 < tour.length ? step + 1 : null)}
                  >
                    {step + 1 < tour.length ? 'Next' : 'Finish'}
                  </button>
                </div>
              </section>
            )}

            <PreviewControl />
            {view !== 'Settings' && (
              <Suspense fallback={<p role="status">Loading preferences…</p>}>
                <SettingsPanel compact />
              </Suspense>
            )}
          </>
        )}
      </dialog>
    </>
  );
}
