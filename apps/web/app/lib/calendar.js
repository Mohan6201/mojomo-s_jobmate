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
  return [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//Jobmate//Interview//EN',
    'BEGIN:VEVENT',
    'UID:' + crypto.randomUUID() + '@jobmate.local',
    'DTSTAMP:' + icalDate(new Date()),
    'DTSTART:' + icalDate(begin),
    'DTEND:' + icalDate(end),
    'SUMMARY:' + summary,
    'END:VEVENT',
    'END:VCALENDAR',
    '',
  ]
    .map(fold)
    .join('\r\n');
}
