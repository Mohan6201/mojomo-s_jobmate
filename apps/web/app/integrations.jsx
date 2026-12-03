import { PanelBar } from './workspace-ui';

export default function Integrations() {
  return <section className="card integration-panel">
    <PanelBar title="Integrations" />
    <dl>
      <div><dt>Chrome Companion</dt><dd>Save postings, review autofill, and capture receipts on supported employer forms.</dd></div>
      <div><dt>Calendar</dt><dd>Download an interview event from an application’s details.</dd></div>
    </dl>
  </section>;
}
