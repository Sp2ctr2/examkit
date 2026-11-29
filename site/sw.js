/* examkit service worker:
   - the UI's /api/... requests (fetches, <img>, download links) are answered by the engine running in this
     browser (web/worker.js), through the page that started it (web/local.js);
   - files that never change at their URL are answered from Cache Storage first (the same caches and rules
     as web/cache.js): CDN files with an exact version in the URL, and this site's own files with a content
     hash (?v=..., written by engine/webbuild.py).  A new deploy changes this file (the lists below), so the
     browser installs it again, and entries the new site no longer uses are deleted.                    */
const ASSETS = ["cache.js?v=893cc3bc11", "engine-pyc.zip?v=b35cc2cdb1", "engine.zip?v=824eb70389", "imgworker.js?v=b28b18b623", "local.js?v=a9b0162648", "model/gputest.json?v=785f61f716", "model/rec.onnx.gz?v=5a0cb3ef40", "model/rec.onnx?v=92f0b7785e", "ocrworker.js?v=5e746750e8", "painter.js?v=c5a8335b4a", "pretendard.woff2?v=9599f12fd4", "store.js?v=fa0115d4d1", "worker.js?v=ce34583d5b"];    // this site's current versioned files (engine/webbuild.py)
const CDN_KEEP = ["ajax/libs/codemirror 5.65.16", "npm/@fontsource/arimo 5.3.0", "npm/@fontsource/nanum-gothic 5.3.0", "npm/@fontsource/nanum-myeongjo 5.3.0", "npm/@fontsource/noto-sans-kr 5.3.1", "npm/@fontsource/noto-serif-kr 5.3.1", "npm/@fontsource/tinos 5.3.0", "npm/@noonnu/han-batang 0.1.0", "npm/@noonnu/hcr-dotum 0.1.0", "npm/katex 0.19.1", "npm/onnxruntime-web 1.22.0", "npm/pretendard 1.3.9", "pyodide 0.29.0"];     // 'package version' of the CDN files it uses: other versions of those are dropped
const CDN = /^https:\/\/(cdn\.jsdelivr\.net\/(npm\/(@[^/]+\/)?[^/@]+@\d+\.\d+\.\d+[^/]*\/|pyodide\/v\d+\.\d+\.\d+\/)|cdnjs\.cloudflare\.com\/ajax\/libs\/[^/]+\/\d+\.\d+\.\d+\/)/;
const OWN = /[?&]v=[0-9a-f]{6,}/;

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(Promise.all([self.clients.claim(), prune()])));
self.addEventListener('message', (e) => { if (e.data && e.data.type === 'claim') self.clients.claim(); });

// 'pyodide/v0.29.0/...' -> ['pyodide', '0.29.0'];  'npm/katex@0.19.1/...' -> ['npm/katex', '0.19.1']
function pkgOf(url) {
  let m = url.match(/^https:\/\/cdn\.jsdelivr\.net\/pyodide\/v([\d.]+)\//); if (m) return ['pyodide', m[1]];
  m = url.match(/^https:\/\/cdn\.jsdelivr\.net\/(npm\/(?:@[^/]+\/)?[^/@]+)@([^/]+)\//); if (m) return [m[1], m[2]];
  m = url.match(/^https:\/\/cdnjs\.cloudflare\.com\/(ajax\/libs\/[^/]+)\/([\d.]+)\//); return m ? [m[1], m[2]] : null;
}

async function prune() {
  if (!ASSETS.length) return;                      // not a built site (lists not filled in): keep everything
  try {
    const keep = new Set(ASSETS.map((a) => new URL(a, self.registration.scope).href));
    const own = await caches.open('ek-assets');
    for (const r of await own.keys()) if (!keep.has(r.url)) await own.delete(r);
    const want = new Map();
    for (const k of CDN_KEEP) { const [p, v] = k.split(' '); (want.get(p) || want.set(p, new Set()).get(p)).add(v); }
    const cdn = await caches.open('ek-cdn');
    for (const r of await cdn.keys()) {
      const pv = pkgOf(r.url);
      if (pv && want.has(pv[0]) && !want.get(pv[0]).has(pv[1])) await cdn.delete(r);
    }
  } catch (err) { /* storage unavailable: nothing to prune */ }
}

self.addEventListener('fetch', (e) => {
  const r = e.request; const u = new URL(r.url);
  if (u.origin === location.origin && /^\/(?:.*\/)?api\//.test(u.pathname)) { e.respondWith(relay(e, u)); return; }
  if (r.method !== 'GET' || r.headers.has('range')) return;
  if (u.origin === location.origin ? OWN.test(u.search) : CDN.test(r.url) && r.mode === 'cors') e.respondWith(cacheFirst(e, r));
});

async function cacheFirst(e, r) {
  const name = CDN.test(r.url) ? 'ek-cdn' : 'ek-assets';
  let c = null;
  try { c = await caches.open(name); const hit = await c.match(r.url); if (hit) return hit; } catch (err) { /* */ }
  const resp = await fetch(r);
  if (c && resp.ok && (resp.type === 'basic' || resp.type === 'cors')) e.waitUntil(c.put(r.url, resp.clone()).catch(() => {}));
  return resp;
}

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
