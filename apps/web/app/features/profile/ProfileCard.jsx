import { useState } from 'react';

export default function ProfileCard({ title, summary, defaultOpen = false, children }) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <section className="card accordion-card" data-open={open}>
      <button
        type="button"
        className="accordion-trigger"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <div className="accordion-head-text">
          <h3>{title}</h3>
          {summary && <p className="subtle">{summary}</p>}
        </div>
        <span className="accordion-chevron" aria-hidden="true">
          {open ? 'Hide' : 'Edit'}
        </span>
      </button>
      {open && <div className="accordion-body">{children}</div>}
    </section>
  );
}
