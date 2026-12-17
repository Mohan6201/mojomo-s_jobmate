import { useState } from 'react';
import { calendarEvent } from '../../lib/calendar';

export default function InterviewCalendar({ item }) {
  const [status, setStatus] = useState('');

  function download(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const content = calendarEvent(item, fields.get('start'), Number(fields.get('duration')));
    if (!content) {
      setStatus('Enter an interview date and time.');
      return;
    }
    const url = URL.createObjectURL(new Blob([content], { type: 'text/calendar;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'jobmate-interview.ics';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setStatus('Calendar file ready. Open it in your calendar app.');
  }

  return (
    <details className="calendar-panel">
      <summary>Add interview to calendar</summary>
      <form onSubmit={download}>
        <label>
          Interview date and time ({Intl.DateTimeFormat().resolvedOptions().timeZone})
          <input type="datetime-local" name="start" required />
        </label>
        <label>
          Duration
          <select name="duration" defaultValue="30">
            {[30, 45, 60].map((minutes) => (
              <option key={minutes} value={minutes}>
                {minutes} minutes
              </option>
            ))}
          </select>
        </label>
        <div>
          <button type="submit" className="secondary">
            Download calendar event
          </button>
        </div>
        {status && <p role="status">{status}</p>}
      </form>
    </details>
  );
}
