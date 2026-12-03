import { lazy, Suspense, useRef, useState } from 'react';
import PreviewControl from './preview-control';

const Settings = lazy(() => import('./panels').then(module => ({ default: module.Settings })));
const tour = [
  ['Profile', 'Upload your résumé and approve the skills and experience Jobmate can use.'],
  ['Matches', 'Filter by a saved target role and open a match breakdown to see the evidence.'],
  ['Dry runs', 'Inspect application previews and review the proposed answers.'],
  ['Applications', 'Track saved postings, employer receipts, and interview updates.'],
];

export default function QuickSettings({ openPanel, view }) {
  const dialog = useRef(null);
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(null);
  function navigate(page) { dialog.current.close(); openPanel(page); }
  return <>
    <button className="secondary" aria-haspopup="dialog" onClick={() => {
      setStep(null); setOpen(true); dialog.current.showModal();
    }}>Quick settings</button>
    <dialog ref={dialog} className="settings-drawer" aria-labelledby="drawer-title" onClose={() => setOpen(false)}>
      <header className="panel-bar"><h2 id="drawer-title">Quick settings</h2>
        <button type="button" aria-label="Close quick settings" onClick={() => dialog.current.close()}>×</button></header>
      {open && <>
        <PreviewControl />
        {view !== 'Settings' && <Suspense fallback={<p role="status">Loading preferences…</p>}><Settings compact /></Suspense>}
        <div className="drawer-links"><button onClick={() => navigate('Profile')}>Manage résumé and profile</button>
          <button className="secondary" onClick={() => navigate('Settings')}>Full settings</button>
          <button className="quiet" onClick={() => setStep(0)}>Workspace tour</button></div>
        {step !== null && <section className="card" aria-live="polite"><h3>{tour[step][0]}</h3>
          <p>{tour[step][1]}</p><button onClick={() => navigate(tour[step][0])}>Open {tour[step][0]}</button>
          <button className="secondary" onClick={() => setStep(step + 1 < tour.length ? step + 1 : null)}>
            {step + 1 < tour.length ? 'Next' : 'Finish'}</button></section>}
      </>}
    </dialog>
  </>;
}
