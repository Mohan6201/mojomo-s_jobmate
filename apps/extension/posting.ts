const exactHosts: Record<string, RegExp> = {
  'boards.greenhouse.io': /^\/[\w-]+\/jobs\/\d+\/?$/,
  'job-boards.greenhouse.io': /^\/[\w-]+\/jobs\/\d+\/?$/,
  'jobs.lever.co': /^\/[\w-]+\/[0-9a-f-]{36}(?:\/apply)?\/?$/i,
  'jobs.eu.lever.co': /^\/[\w-]+\/[0-9a-f-]{36}(?:\/apply)?\/?$/i,
  'jobs.ashbyhq.com': /^\/[\w-]+\/[0-9a-f-]{36}(?:\/application)?\/?$/i,
  'www.linkedin.com': /^\/jobs\/view\/\d+\/?$/,
  'linkedin.com': /^\/jobs\/view\/\d+\/?$/,
  'www.naukri.com': /^\/job-listings-[^/]+/i,
  'naukri.com': /^\/job-listings-[^/]+/i,
  'jobs.smartrecruiters.com': /^\/[^/]+\/[^/]+/,
};

export function postingUrl(href: string | undefined): URL | null {
  if (!href) return null;
  let url: URL;
  try {
    url = new URL(href);
  } catch {
    return null;
  }
  if (url.protocol !== 'https:' || url.username || url.password || url.port) {
    return null;
  }
  const exact = Object.hasOwn(exactHosts, url.hostname) ? exactHosts[url.hostname] : null;
  const workday = url.hostname.endsWith('.myworkdayjobs.com') && /\/job\//i.test(url.pathname);
  const recruitee = url.hostname.endsWith('.recruitee.com') && /^\/o\/[^/]+/i.test(url.pathname);
  const workable = url.hostname === 'apply.workable.com' && /^\/(?:[^/]+\/)?j\/[^/]+/i.test(url.pathname);
  const pinpoint = url.hostname.endsWith('.pinpointhq.com') && /\/postings\//i.test(url.pathname);
  const rippling = url.hostname === 'ats.rippling.com' && /\/jobs\//i.test(url.pathname);
  const ghEmbedded = url.searchParams.get('gh_jid');
  const hasGhJid = Boolean(ghEmbedded && /^\d+$/.test(ghEmbedded));
  if (!exact?.test(url.pathname) && !workday && !recruitee && !workable && !pinpoint && !rippling && !hasGhJid) {
    return null;
  }
  url.pathname = url.pathname.replace(/\/(?:apply|application)\/?$|\/$/, '');
  url.search = hasGhJid ? `gh_jid=${ghEmbedded}` : '';
  url.hash = '';
  return url.href.length <= 2048 ? url : null;
}

export function reviewUrl(posting: URL, title: string, confirmation?: string): string {
  const workspace = new URL('http://127.0.0.1:18080/workspace/');
  const params = new URLSearchParams({ url: posting.href, title: title.trim().slice(0, 220) });
  if (confirmation) params.set('confirmation', confirmation);
  workspace.hash = 'save-posting?' + params;
  return workspace.href;
}
