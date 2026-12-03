import { useState } from "react";

export async function request(path, method = 'GET', body, signal) {
  const response = await fetch(path, {
    method, credentials: 'same-origin', cache: 'no-store', signal,
    ...(body instanceof FormData ? { body } : body === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }),
  });
  if (response.status === 401) {
    window.location.replace('/');
    throw new Error('Sign in again to continue.');
  }
  if (response.status === 204) return;
  const data = await response.json();
  if (!response.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the fields and try again.');
  }
  return data;
}

export function label(value) {
  return String(value ?? '').replaceAll('_', ' ').toLowerCase();
}

export function ExternalLink({ url, children }) {
  let target;
  try {
    const parsed = new URL(url);
    if (parsed.protocol === 'https:' && !parsed.username && !parsed.password) target = parsed.href;
  } catch {}
  return target && <a href={target} target="_blank" rel="noopener noreferrer">{children}</a>;
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function act(action) {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, act };
}
