const hosts = {
  'boards.greenhouse.io': /^\/[\w-]+\/jobs\/\d+\/?$/,
  'job-boards.greenhouse.io': /^\/[\w-]+\/jobs\/\d+\/?$/,
  'jobs.lever.co': /^\/[\w-]+\/[0-9a-f-]{36}(?:\/apply)?\/?$/i,
  'jobs.eu.lever.co': /^\/[\w-]+\/[0-9a-f-]{36}(?:\/apply)?\/?$/i,
  'jobs.ashbyhq.com': /^\/[\w-]+\/[0-9a-f-]{36}(?:\/application)?\/?$/i,
};

export function postingUrl(href: string | undefined): URL | null {
  if (!href) return null;
  let url: URL;
  try {
    url = new URL(href);
  } catch {
    return null;
  }
  const path = Object.hasOwn(hosts, url.hostname) ? hosts[url.hostname as keyof typeof hosts] : null;
  if (url.protocol !== 'https:' || url.username || url.password || url.port || !path?.test(url.pathname)) {
    return null;
  }
  url.pathname = url.pathname.replace(/\/(?:apply|application)\/?$|\/$/, '');
  url.search = '';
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
