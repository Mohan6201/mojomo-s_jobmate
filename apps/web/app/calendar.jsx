import { useState } from 'react';

export function calendarEvent(item, start, duration) {
  const begin = new Date(start);
  const end = new Date(begin.getTime() + duration * 60_000);
  if (!Number.isFinite(end.getTime()) || ![30, 45, 60].includes(duration)) return null;
  const icalDate = (date) => date.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
  const escape = (text) => text.replace(/\\/g, '\\\\').replace(/\r\n|\r|\n/g, '\\n').replace(/[,;]/g, '\\$&');
  const summary = escape('Interview: ' + item.title + ' · ' + item.company);
  const encoder = new TextEncoder();
  const fold = (line) => {
    const chunks = [];
    let part = '';
    let size = 0;
    for (const char of line) {
      const bytes = encoder.encode(char).length;
      if (size + bytes > 75) {
        chunks.push(part);
        part = ' ';
        size = 1;
      }
      part += char;
      size += bytes;
    }
    return [...chunks, part].join('\r\n');
  };
  return ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Jobmate//Interview//EN', 'BEGIN:VEVENT',
    'UID:' + crypto.randomUUID() + '@jobmate.local', 'DTSTAMP:' + icalDate(new Date()),
    'DTSTART:' + icalDate(begin), 'DTEND:' + icalDate(end), 'SUMMARY:' + summary,
    'END:VEVENT', 'END:VCALENDAR', ''].map(fold).join('\r\n');
}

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
  return <details className="calendar-panel">
    <summary>Add interview to calendar</summary>
    <form onSubmit={download}>
      <label>Interview date and time ({Intl.DateTimeFormat().resolvedOptions().timeZone})
        <input type="datetime-local" name="start" required />
      </label>
      <label>Duration <select name="duration" defaultValue="30">
        {[30, 45, 60].map((minutes) => <option key={minutes} value={minutes}>{minutes} minutes</option>)}
      </select></label>
      <div><button className="secondary">Download calendar event</button></div>
      {status && <p role="status">{status}</p>}
    </form>
  </details>;
}
