export function confirmationExcerpt(destination: string): string | null {
  const current = location.origin + location.pathname.replace(/\/(?:apply|application)\/?$|\/$/, '');
  if (current !== destination) return null;

  // Only forward a fixed acknowledgment phrase. Page text may contain applicant details.
  const phrases = [
    'Application received',
    'Application submitted',
    'Your application has been received',
    'Your application has been submitted',
    'We received your application',
    'Thank you for applying',
    'Thanks for applying',
  ];
  for (const element of document.querySelectorAll<HTMLElement>('h1, h2, [role="status"], [role="alert"]')) {
    if (element.closest('[hidden], [inert], [aria-hidden="true"]') || !element.getClientRects().length ||
        getComputedStyle(element).visibility !== 'visible') continue;
    const text = element.innerText.trim().replace(/\s+/g, ' ').replace(/[.!]+$/, '').toLowerCase();
    const phrase = phrases.find((candidate) => candidate.toLowerCase() === text);
    if (phrase) return phrase;
  }
  return null;
}
