/* examkit: cache-first fetches of files that never change at their URL, kept in Cache Storage (shared by
   the page, the workers and the service worker, web/sw.js, which uses the same names and rules):
     - CDN files with an exact version in their URL (Pyodide and its packages, onnxruntime-web, KaTeX ...);
     - this site's own files with a content hash in the URL (?v=..., written by engine/webbuild.py).
   Requests for one URL share one download (also one that starts while it runs), which streams to every
   caller.  Without Cache Storage (private windows, blocked storage) all of it still works, uncached.  */
export const CDN = /^https:\/\/(cdn\.jsdelivr\.net\/(npm\/(@[^/]+\/)?[^/@]+@\d+\.\d+\.\d+[^/]*\/|pyodide\/v\d+\.\d+\.\d+\/)|cdnjs\.cloudflare\.com\/ajax\/libs\/[^/]+\/\d+\.\d+\.\d+\/)/;
export const cacheName = (u) => (CDN.test(u) ? 'ek-cdn' : 'ek-assets');
export const cacheable = (u) => CDN.test(u) || (u.startsWith(self.location.origin + '/') && /[?&]v=[0-9a-f]{6,}/.test(u));

const net = self.fetch.bind(self);
const flight = new Map();             // url -> Promise<Response>, until its download is complete
const stored = new Map();             // url -> Promise that settles when the download is complete

async function open(name) { try { return await caches.open(name); } catch (e) { return null; } }

async function load(url, opt) {
  const c = await open(cacheName(url));
  if (c) { try { const hit = await c.match(url); if (hit) { stored.set(url, Promise.resolve()); return hit; } } catch (e) { /* */ } }
  const r = await net(url, { mode: 'cors', credentials: 'omit', ...(opt && opt.priority ? { priority: opt.priority } : {}) });
  const copy = r.clone();
  stored.set(url, r.ok && c ? c.put(url, copy).catch(() => {}) : copy.arrayBuffer().then(() => {}, () => {}));
  return r;                             // never read itself: late callers clone it from the start
}

function start(url, opt) {
  let p = flight.get(url);
  if (!p) {
    p = load(url, opt);
    flight.set(url, p);
    p.then(() => stored.get(url), () => {}).then(() => flight.delete(url));
  }
  return p;
}

// a Response for url, from Cache Storage or the network (then kept); every caller gets its own copy
export const cached = (url, opt) => start(url, opt).then((r) => r.clone());
// download url into the cache (nothing is kept in memory); resolves when done
export const prefetch = (url, opt) => start(url, opt).then(() => stored.get(url), () => {});

const abs = (u) => new URL(u, self.location.href).href;

// fetch() that answers cacheable GET requests from the cache; install with self.fetch = cachingFetch
export function cachingFetch(input, init) {
  const req = typeof input === 'string' || input instanceof URL ? null : input;
  const url = abs(req ? req.url : String(input));
  const get = (!init || !init.method || init.method === 'GET') && (!req || req.method === 'GET');
  return get && cacheable(url) ? cached(url) : net(input, init);
}

// is url in the cache already?
export async function has(url) {
  const c = await open(cacheName(abs(url)));
  try { return !!(c && await c.match(abs(url))); } catch (e) { return false; }
}
