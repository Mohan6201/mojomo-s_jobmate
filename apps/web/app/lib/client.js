import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';

export async function request(path, method = 'GET', body, signal) {
  const response = await fetch(path, {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    ...(body instanceof FormData
      ? { body }
      : body === undefined
        ? {}
        : {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          }),
  });
  if (response.status === 401) {
    window.location.replace('/');
    throw new Error('Sign in again to continue.');
  }
  if (response.status === 204) return;
  const data = await response.json().catch(async () => {
    const text = await response.text().catch(() => '');
    return { detail: text || response.statusText || `Request failed (${response.status})` };
  });
  if (!response.ok) {
    const detailMsg = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg || JSON.stringify(item)).join('; ')
      : data.detail;
    throw new Error(typeof detailMsg === 'string' && detailMsg ? detailMsg : 'Check the fields and try again.');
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
  return target ? (
    <a href={target} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ) : null;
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
  return { busy, error, setError, act };
}

export const WorkspaceEventsContext = createContext({
  live: false,
  transport: 'offline',
  lastEvent: null,
  subscribe: (_scopes, _callback) => () => {},
});

export function useWorkspaceEventsProvider(enabled) {
  const [live, setLive] = useState(false);
  const [transport, setTransport] = useState('offline');
  const [lastEvent, setLastEvent] = useState(null);
  const listeners = useRef(new Set());

  const dispatchScope = useCallback((scope) => {
    setLastEvent({ scope, at: Date.now() });
    for (const listener of listeners.current) {
      listener(scope);
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    let disposed = false;
    let ws = null;
    let sse = null;
    let reconnectTimer = null;

    function connectSse() {
      if (disposed || typeof EventSource !== 'function') return;
      sse = new EventSource('/api/workspace/events');
      sse.addEventListener('refresh', (event) => {
        setLive(true);
        setTransport('sse');
        let scope = 'all';
        try {
          scope = JSON.parse(event.data || '{}').scope || 'all';
        } catch {}
        if (scope === 'connected') return;
        dispatchScope(scope);
      });
      sse.addEventListener('error', () => {
        setLive(false);
        setTransport('offline');
      });
      sse.addEventListener('signed-out', () => {
        sse?.close();
        window.location.replace('/');
      });
    }

    function connectWs() {
      if (disposed || typeof WebSocket !== 'function') {
        connectSse();
        return;
      }
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      try {
        ws = new WebSocket(`${proto}//${window.location.host}/ws/workspace`);
      } catch {
        connectSse();
        return;
      }
      let opened = false;
      ws.addEventListener('open', () => {
        opened = true;
        setLive(true);
        setTransport('websocket');
      });
      ws.addEventListener('message', (event) => {
        try {
          const msg = JSON.parse(event.data || '{}');
          if (msg.type === 'signed-out') {
            ws?.close();
            window.location.replace('/');
            return;
          }
          if (msg.type === 'refresh') {
            dispatchScope(msg.scope || 'all');
          }
        } catch {}
      });
      ws.addEventListener('close', (ev) => {
        setLive(false);
        setTransport('offline');
        if (disposed || ev.code === 1008) return;
        if (!opened) {
          connectSse();
        } else {
          reconnectTimer = setTimeout(connectWs, 3500);
        }
      });
      ws.addEventListener('error', () => {
        ws?.close();
      });
    }

    connectWs();

    return () => {
      disposed = true;
      setLive(false);
      setTransport('offline');
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (ws && ws.readyState < 2) ws.close();
      if (sse) sse.close();
    };
  }, [enabled, dispatchScope]);

  const subscribe = useCallback((scopes, callback) => {
    const allowed = scopes ? new Set(scopes) : null;
    const handler = (scope) => {
      if (!allowed || scope === 'all' || allowed.has(scope)) {
        callback(scope);
      }
    };
    listeners.current.add(handler);
    return () => listeners.current.delete(handler);
  }, []);

  return { live, transport, lastEvent, subscribe };
}

export function useWorkspaceLive() {
  return useContext(WorkspaceEventsContext);
}

export function useLiveResource(path, { key = null, scopes = null, fallbackInterval = 15000 } = {}) {
  const [result, setResult] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const { live, subscribe } = useWorkspaceLive();
  const scopeKey = scopes ? scopes.join(',') : '';
  const liveRef = useRef(live);
  liveRef.current = live;
  const activePath = useRef(null);
  const loadingRef = useRef(false);
  const pendingRef = useRef(false);

  const load = useCallback(
    async (signal) => {
      if (!path) return;
      if (loadingRef.current) {
        pendingRef.current = true;
        return;
      }
      loadingRef.current = true;
      setRefreshing(true);
      try {
        const data = await request(path, 'GET', undefined, signal);
        if (activePath.current === path) {
          setResult({ path, data });
          setLoadError('');
          setLastUpdated(Date.now());
        }
      } catch (failure) {
        if (failure.name !== 'AbortError' && activePath.current === path) {
          setLoadError(failure.message);
        }
      } finally {
        loadingRef.current = false;
        if (activePath.current === path) setRefreshing(false);
        if (pendingRef.current && activePath.current === path) {
          pendingRef.current = false;
          load();
        }
      }
    },
    [path]
  );

  useEffect(() => {
    activePath.current = path;
    setLoadError('');
    const controller = new AbortController();
    load(controller.signal);

    const parsedScopes = scopeKey ? scopeKey.split(',') : null;
    const unsubscribe = subscribe(parsedScopes, () => {
      if (!document.hidden) load();
    });
    const onVisible = () => {
      if (!document.hidden) load();
    };
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('focus', onVisible);
    window.addEventListener('online', onVisible);

    const timer =
      fallbackInterval > 0
        ? setInterval(() => {
            if (!document.hidden && !liveRef.current) load();
          }, fallbackInterval)
        : null;

    return () => {
      activePath.current = null;
      controller.abort();
      unsubscribe();
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('focus', onVisible);
      window.removeEventListener('online', onVisible);
      if (timer) clearInterval(timer);
    };
  }, [path, key, fallbackInterval, scopeKey, load, subscribe]);

  const data = result?.path === path ? result.data : null;
  return {
    items: key ? data?.[key] ?? null : data,
    data,
    loadError,
    refreshing,
    live,
    lastUpdated,
    refresh: () => load(),
  };
}
