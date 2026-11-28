/* examkit engine worker: Python (Pyodide) + numpy + OpenCV running engine/webrt.py, KaTeX for math and
   onnxruntime-web for the OCR model.  Exams live in /work, kept in this browser's IndexedDB.
   Messages from the page:   {type:'init', base}            -> 'progress'..., 'ready' | 'failed'
                             {type:'api', method, path, headers, body} + a port -> the answer on the port
                             {type:'rendered', id, result|error}  (answer to our 'render' request)
   Messages to the page:     {type:'render', id, req}  (lay out exam.html and draw it: web/local.js)   */
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v0.29.0/full/pyodide.mjs';
import katex from 'https://cdn.jsdelivr.net/npm/katex@0.19.1/dist/katex.mjs';
import { createStore } from './store.js';

let py = null, rt = null, base = '', readyResolve, readyReject;
const ready = new Promise((res, rej) => { readyResolve = res; readyReject = rej; });
const say = (text, pct) => postMessage({ type: 'progress', text, pct });
self.katex = katex;

/* ---------------------------------------------------------------- persistence (IndexedDB: web/store.js) */
let store = null;
self.ekPersist = () => { if (store) store.persistSoon(); };
self.ekPersistNow = () => (store ? store.persistNow() : Promise.resolve());   // between the steps of a job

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
self.ekInfer = (arrays, widths) => new Promise((ok, no) => {
  const A = Array.from(arrays), W = Array.from(widths);
  const items = A.map((b, i) => ({ x: b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength), w: W[i] }));
  const id = ++iid; iwait.set(id, { ok, no });
  postMessage({ type: 'infer', id, items }, items.map((it) => it.x));
});

self.ekEnsure = async (pkg) => { say('PDF 도구 준비 중', null); await py.loadPackage(pkg); };

/* ---------------------------------------------------------------- start */
async function init(b) {
  base = b;
  say('엔진 내려받는 중 (처음 한 번만, 약 30 MB)', 5);
  py = await loadPyodide({ indexURL: 'https://cdn.jsdelivr.net/pyodide/v0.29.0/full/' });
  say('수치·영상 처리 모듈 준비 중', 35);
  await py.loadPackage(['numpy', 'opencv-python', 'pyyaml', 'pillow'], { messageCallback: () => {} });
  say('examkit 엔진 준비 중', 75);
  const zip = await (await fetch(base + 'engine.zip')).arrayBuffer();
  py.unpackArchive(zip, 'zip', { extractDir: '/kit' });
  say('저장된 시험 불러오는 중', 88);
  store = createStore(py.FS, '/work');
  await store.load();
  const mobile = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Mac/.test(navigator.userAgent));
  if (mobile) py.runPython("import os; os.environ['EK_MEMO_MB'] = '40'");      // less cached on phones (memory)
  py.runPython("import sys; sys.path.insert(0, '/kit/engine'); import webrt; webrt.init()");
  rt = py.pyimport('webrt');
  store.setBusy(() => { const b = rt.busy(); if (b && b.toJs) { const a = b.toJs(); b.destroy(); return a; } return Array.from(b || []); });
  say('준비 완료', 100);
  readyResolve();
  postMessage({ type: 'ready' });
}

const jsonResp = (status, o) => ({ status, headers: { 'Content-Type': 'application/json; charset=utf-8' }, body: new TextEncoder().encode(JSON.stringify(o)).buffer });
async function api(m, port) {
  let resp;
  try {
    await ready;
    const path = m.path.split('?')[0];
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
    const r = rt.handle(m.method, m.path, py.toPy(m.headers || {}), m.body ? new Uint8Array(m.body) : null);
    const o = r.toJs ? r.toJs({ dict_converter: Object.fromEntries }) : r;
    if (r.destroy) r.destroy();
    const body = new Uint8Array(o.body).slice();
    resp = { status: o.status, headers: Object.fromEntries(o.headers instanceof Map ? o.headers : Object.entries(o.headers)), body: body.buffer };
  } catch (e) {
    resp = { status: 500, headers: { 'Content-Type': 'application/json' }, body: new TextEncoder().encode(JSON.stringify({ error: String(e && e.message || e) })).buffer };
  }
  port.postMessage(resp, [resp.body]);
}

onmessage = (e) => {
  const m = e.data;
  if (m.type === 'init') init(m.base).catch((err) => { postMessage({ type: 'failed', error: String(err && err.message || err) }); readyReject(err); });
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
