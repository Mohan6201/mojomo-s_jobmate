const confirmationPhrases = new Set([
  'Application received',
  'Application submitted',
  'Your application has been received',
  'Your application has been submitted',
  'We received your application',
  'Thank you for applying',
  'Thanks for applying',
]);

export function readPostingHandoff(fragment) {
  const prefix = '#save-posting?';
  if (!fragment.startsWith(prefix) || fragment.length > 9500) return null;
  const params = new URLSearchParams(fragment.slice(prefix.length));
  let url;
  try {
    url = new URL(params.get('url'));
  } catch {
    return null;
  }
  if (
    url.protocol !== 'https:' ||
    url.username ||
    url.password ||
    url.port ||
    url.search ||
    url.hash ||
    !url.hostname.includes('.') ||
    url.href.length > 2048
  ) {
    return null;
  }
  const confirmation = params.get('confirmation');
  return {
    posting_url: url.href,
    title: (params.get('title') ?? '').trim().slice(0, 220),
    excerpt: confirmationPhrases.has(confirmation) ? confirmation : '',
  };
}
