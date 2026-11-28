/* examkit service worker: the UI's /api/... requests (fetches, <img>, download links) are answered by the
   engine running in this browser (web/worker.js), through the page that started it (web/local.js). */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('message', (e) => { if (e.data && e.data.type === 'claim') self.clients.claim(); });

self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (u.origin !== location.origin || !/^\/(?:.*\/)?api\//.test(u.pathname)) return;
  e.respondWith(relay(e, u));
});

async function relay(e, u) {
  let c = e.clientId ? await self.clients.get(e.clientId) : null;
  if (!c) {                                         // a download link opens a navigation: any page of the app will do
    const all = await self.clients.matchAll({ type: 'window' });
    c = all.find((x) => x.focused) || all[0];
  }
  if (!c) return new Response(JSON.stringify({ error: '앱 페이지가 열려 있지 않습니다' }), { status: 503, headers: { 'Content-Type': 'application/json' } });
  const r = e.request;
  const body = r.method === 'GET' || r.method === 'HEAD' ? null : await r.arrayBuffer();
  const headers = {}; r.headers.forEach((v, k) => { headers[k] = v; });
  const ch = new MessageChannel();
  const answer = new Promise((res) => { ch.port1.onmessage = (ev) => res(ev.data); });
  const path = u.pathname.replace(/^.*?\/api\//, '/api/') + u.search;
  c.postMessage({ type: 'ek-api', method: r.method, path, headers, body }, [ch.port2, ...(body ? [body] : [])]);
  const a = await answer;
  return new Response(r.method === 'HEAD' ? null : a.body, { status: a.status, headers: a.headers });
}
