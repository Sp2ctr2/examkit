/* examkit engine worker: Python (Pyodide) + numpy + OpenCV running engine/webrt.py, KaTeX for math.
   Exams live in /work, kept in this browser's IndexedDB (web/store.js).
   Start-up in two parts: the engine itself (Python, the engine files, the saved exams) -> 'ready', so the
   app can show its exams; then numpy / OpenCV / Pillow / KaTeX, which only image and job requests need
   (those wait for them) -> 'full'.  Downloads come from Cache Storage after the first visit (web/cache.js).
   Messages from the page:   {type:'init', base, assets}        -> 'progress'..., 'ready' | 'failed', 'full'
                             {type:'api', method, path, headers, body} + a port -> the answer on the port
                             {type:'rendered', id, result|error}  (answer to our 'render' request)
                             {type:'inferred', id, out|error}     (answer to our 'infer' request)
   Messages to the page:     {type:'render', id, req}  (lay out exam.html and draw it: web/local.js)
                             {type:'infer', id, items} (run the OCR model: web/local.js)              */
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v0.29.0/full/pyodide.mjs';
import { createStore, preload } from './store.js?v=fa0115d4d1';
import { cachingFetch, cached, prefetch, has } from './cache.js?v=893cc3bc11';

const PYO = 'https://cdn.jsdelivr.net/pyodide/v0.29.0/full/';
const KATEX = 'https://cdn.jsdelivr.net/npm/katex@0.19.1/dist/katex.mjs';
const LATER = ['numpy', 'opencv-python', 'pyyaml', 'pillow'];
self.fetch = cachingFetch;                         // Pyodide's own downloads: cache first

let py = null, rt = null, base = '', assets = {}, readyResolve, readyReject;
const ready = new Promise((res, rej) => { readyResolve = res; readyReject = rej; });
const say = (text, pct) => postMessage({ type: 'progress', text, pct });
const asset = (f) => base + (assets[f] || f);

/* ---------------------------------------------------------------- persistence (IndexedDB: web/store.js) */
let store = null;
self.ekPersist = () => { if (store) store.persistSoon(); };
self.ekPersistNow = () => (store ? store.persistNow() : Promise.resolve());   // between the steps of a job

/* ---------------------------------------------------------------- the packages loaded after 'ready' */
let lockP = null, later = null, laterFiles = null, loaded = false;
function laterFileUrls(lock) {
  const P = lock.packages; const need = new Set();
  const add = (n) => { n = n.toLowerCase(); if (need.has(n) || !P[n]) return; need.add(n); (P[n].depends || []).forEach(add); };
  LATER.forEach(add);
  return [...need].map((n) => PYO + P[n].file_name);
}
function prefetchLater() {                         // downloads only (loadPackage below gets the same ones)
  if (!laterFiles) laterFiles = lockP.then((l) => Promise.all(laterFileUrls(l).map((u) => prefetch(u)))).then(() => {});
  return laterFiles;
}
function laterReady() {
  if (!later) {
    later = (async () => {
      // the engine's bytecode (engine/webbuild.py), if the site has it: its steps then skip compiling
      const pyc = assets['engine-pyc.zip'] ? cached(asset('engine-pyc.zip')).then((r) => (r.ok ? r.arrayBuffer() : null)).catch(() => null) : null;
      await prefetchLater();
      await py.loadPackage(LATER, { messageCallback: () => {} });
      self.katex = (await import(KATEX)).default;
      const b = await pyc; if (b) { try { py.unpackArchive(b, 'zip', { extractDir: '/kit' }); } catch (e) { /* the sources still work */ } }
      loaded = true;
    })();
    later.catch(() => { later = null; laterFiles = null; });      // a failed download is tried again next time
  }
  return later.catch((e) => { throw new Error('엔진 모듈을 내려받지 못했습니다 — 인터넷 연결을 확인한 뒤 다시 시도하세요 (' + (e && e.message || e) + ')'); });
}

/* ---------------------------------------------------------------- page renders */
let rid = 0; const waiting = new Map();
self.ekRender = (req) => new Promise((resolve, reject) => {
  const id = ++rid; waiting.set(id, { resolve, reject });
  const files = {}; const tr = [];
  for (const [k, v] of Object.entries(req.files || {})) { const c = new Uint8Array(v); files[k] = c; tr.push(c.buffer); }
  postMessage({ type: 'render', id, req: { ...req, files } }, tr);
});

/* ---------------------------------------------------------------- OCR model: run by the page's pool of
   model workers (web/ocrworker.js, several cores at once) */
let iid = 0; const iwait = new Map();
self.ekInfer = (arrays, widths, chans) => new Promise((ok, no) => {
  const A = Array.from(arrays), W = Array.from(widths), C = chans ? Array.from(chans) : [];
  const items = A.map((b, i) => ({ x: b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength), w: W[i], c: C[i] || 3 }));
  const id = ++iid; iwait.set(id, { ok, no });
  postMessage({ type: 'infer', id, items }, items.map((it) => it.x));
});

self.ekMem = () => (py ? py._module.HEAP8.byteLength : 0);   // the engine's memory (bytes; diagnostics)

self.ekEnsure = async (pkg) => { say('PDF 도구 준비 중', null); await laterReady(); await py.loadPackage(pkg); };

/* ---------------------------------------------------------------- start */
// a download as it arrives (the progress bar), read from a copy of the shared response
async function count(url, onBytes) {
  const r = await cached(url); if (!r.ok || !r.body) throw new Error(url.split('/').pop() + ': ' + r.status);
  const rd = r.body.getReader();
  for (;;) { const { done, value } = await rd.read(); if (done) return; onBytes(value.length); }
}

async function init(b, A) {
  base = b; assets = A || {};
  const first = !(await has(PYO + 'pyodide.asm.wasm'));
  const msg = first ? '엔진 내려받는 중 (처음 한 번만)' : '엔진 준비 중';
  say(msg, 4);
  // everything the engine needs, at once (Pyodide asks for the same files later: one download each)
  lockP = cached(PYO + 'pyodide-lock.json').then((r) => r.json());
  let got = 0; const EST = 11.2e6;                     // pyodide.asm.wasm + python_stdlib.zip, unpacked
  const tick = (n) => { got += n; say(msg, 4 + Math.min(56, 56 * got / EST)); };
  const core = [PYO + 'pyodide.asm.wasm', PYO + 'python_stdlib.zip'].map((u) => (first ? count(u, tick) : prefetch(u)));
  const zipP = cached(asset('engine.zip')).then((r) => { if (!r.ok) throw new Error('engine.zip ' + r.status); return r.arrayBuffer(); });
  const saved = preload(); saved.catch(() => {});          // the saved exams, read meanwhile
  // then the rest, while Python starts (after the engine's own downloads, not competing with them)
  Promise.all(core).then(() => prefetchLater()).catch(() => {});
  const T = {}; const t0 = performance.now(); const lap = (k) => { T[k] = Math.round(performance.now() - t0); };
  py = await loadPyodide({ indexURL: PYO }); lap('python');
  const rest = laterReady(); rest.catch(() => {});      // installs while the engine starts (its downloads are on)
  say('examkit 엔진 준비 중', 70);
  py.unpackArchive(await zipP, 'zip', { extractDir: '/kit' }); lap('engine');
  say('저장된 시험 불러오는 중', 85);
  store = createStore(py.FS, '/work');
  await store.load(saved); lap('exams');
  if (/iPhone|iPad|iPod|Android/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Mac/.test(navigator.userAgent)))
    py.runPython("import os; os.environ['EK_MEMO_MB'] = '40'; os.environ['EK_OCR_PAGES'] = '1'; os.environ['EK_HEAP_MB'] = '600'");   // phones: less cached, one page read at a time, a fresh engine past 600 MB
  py.runPython("import sys; sys.path.insert(0, '/kit/engine'); import webrt; webrt.init()");
  rt = py.pyimport('webrt'); lap('init');
  store.setBusy(() => { const b = rt.busy(); if (b && b.toJs) { const a = b.toJs(); b.destroy(); return a; } return Array.from(b || []); });
  say('준비 완료', 100);
  readyResolve();
  postMessage({ type: 'ready', timing: T });
  rest.then(() => { lap('full'); postMessage({ type: 'full', timing: T }); }, (e) => postMessage({ type: 'full', error: String(e && e.message || e) }));
}

/* requests that need numpy / OpenCV / Pillow (images, jobs, page sources) wait for them; a request that
   turns out to need them anyway (an import error) is answered again once they are there               */
const LATE = /^\/api\/exams\/[^/]+\/(run|img|sources)(\/|$)/;
const jsonResp = (status, o) => ({ status, headers: { 'Content-Type': 'application/json; charset=utf-8' }, body: new TextEncoder().encode(JSON.stringify(o)).buffer });
function handle(m) {
  const r = rt.handle(m.method, m.path, py.toPy(m.headers || {}), m.body ? new Uint8Array(m.body) : null);
  const o = r.toJs ? r.toJs({ dict_converter: Object.fromEntries }) : r;
  if (r.destroy) r.destroy();
  const body = new Uint8Array(o.body).slice();
  return { status: o.status, headers: Object.fromEntries(o.headers instanceof Map ? o.headers : Object.entries(o.headers)), body: body.buffer };
}
async function api(m, port) {
  let resp;
  try {
    await ready;
    const path = m.path.split('?')[0];
    if (!loaded && LATE.test(path)) await laterReady();
    const ex = path.match(/^\/api\/exams\/([^/]+)/);
    if (ex) await store.ensureExam(decodeURIComponent(ex[1]));      // its photos and scans, from IndexedDB
    if (path === '/api/backup' && m.method === 'GET') {
      const blob = await store.backup(); const d = new Date();
      const fn = `examkit-백업-${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}.zip`;
      port.postMessage({ status: 200, headers: { 'Content-Type': 'application/zip', 'Content-Disposition': "attachment; filename*=UTF-8''" + encodeURIComponent(fn) }, body: blob });
      return;
    }
    if (path === '/api/restore' && m.method === 'POST') {
      resp = jsonResp(200, { ok: true, added: await store.restore(m.body) });
      port.postMessage(resp, [resp.body]); return;
    }
    const pre = loaded;
    resp = handle(m);
    if (!pre && resp.status >= 400 && /No module named|ModuleNotFoundError/.test(new TextDecoder().decode(resp.body))) {
      await laterReady(); resp = handle(m);
    }
  } catch (e) {
    resp = jsonResp(500, { error: String(e && e.message || e) });
  }
  port.postMessage(resp, [resp.body]);
}

onmessage = (e) => {
  const m = e.data;
  if (m.type === 'init') init(m.base, m.assets).catch((err) => { postMessage({ type: 'failed', error: String(err && err.message || err) }); readyReject(err); });
  else if (m.type === 'api') api(m, e.ports[0]);
  else if (m.type === 'inferred') {
    const w = iwait.get(m.id); iwait.delete(m.id);
    if (w) (m.error ? w.no(new Error(m.error)) : w.ok(m.out));
  }
  else if (m.type === 'rendered') {
    const w = waiting.get(m.id); waiting.delete(m.id);
    if (w) (m.error ? w.reject(new Error(m.error)) : w.resolve(m.result));
  }
};
